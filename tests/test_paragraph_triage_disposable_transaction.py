"""Disposable SQLite rehearsal, not a deployed auth, RLS or retention contract."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from docx import Document

from application.litigation.frozen_paragraph_trace import project_frozen_paragraph_trace
from application.litigation.paragraph_triage_policy import (
    ParagraphReviewScope,
    ParagraphReviewState,
    ParagraphTriage,
    ParagraphTriageDecision,
    ParagraphWritePlan,
    assess_paragraph_review,
    plan_paragraph_write,
)
from infrastructure.parsers.docx_paragraph_review_anchor import resolve_paragraph_review_anchor

ORG, MATTER, REVIEWER, DRAFT = (uuid4() for _ in range(4))
_KEYS = (str(ORG), str(MATTER))
_SCHEMA = """
CREATE TABLE active (
  org TEXT, matter TEXT, version TEXT, original BLOB, exhibit_digest TEXT,
  PRIMARY KEY(org, matter)
);
CREATE TABLE grant_fixture (
  org TEXT, matter TEXT, actor TEXT, PRIMARY KEY(org, matter, actor)
);
CREATE TABLE decision (
  org TEXT, matter TEXT, request_id TEXT, actor TEXT, snapshot TEXT, version TEXT,
  document_digest TEXT, part TEXT, ordinal INTEGER, text_digest TEXT, profile TEXT, disposition TEXT,
  PRIMARY KEY(org, matter, request_id)
);
CREATE TABLE audit_fixture (
  org TEXT, matter TEXT, request_id TEXT, actor TEXT NOT NULL, snapshot TEXT NOT NULL,
  PRIMARY KEY(org, matter, request_id),
  FOREIGN KEY(org, matter, request_id) REFERENCES decision(org, matter, request_id)
);
CREATE TRIGGER decision_no_update BEFORE UPDATE ON decision
BEGIN SELECT RAISE(ABORT, 'decision history is append-only'); END;
CREATE TRIGGER decision_no_delete BEFORE DELETE ON decision
BEGIN SELECT RAISE(ABORT, 'decision history is append-only'); END;
"""


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "synthetic-triage.sqlite"
    with closing(_connect(path)) as db:
        db.executescript(_SCHEMA)
        doc = Document()
        doc.add_paragraph("Observations preliminaires.")
        doc.add_paragraph("Observations preliminaires.")
        target = BytesIO()
        doc.save(target)
        db.execute(
            "INSERT INTO active VALUES (?,?,?,?,?)",
            (*_KEYS, str(DRAFT), target.getvalue(), sha256(b"synthetic-exhibit-1").hexdigest()),
        )
        db.execute("INSERT INTO grant_fixture VALUES (?,?,?)", (*_KEYS, str(REVIEWER)))
    return path


def _connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=0)
    db.execute("PRAGMA foreign_keys=ON")
    return db


@contextmanager
def _serialized(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def _scope(db, keys, actor, ordinal):
    if not db.execute("SELECT 1 FROM grant_fixture WHERE org=? AND matter=? AND actor=?", (
        *keys, str(actor),
    )).fetchone():
        return None
    row = db.execute(
        "SELECT version,original,exhibit_digest FROM active WHERE org=? AND matter=?", keys,
    ).fetchone()
    if row is None:
        return None
    version, docx, exhibit = row
    docx_digest = sha256(docx).hexdigest()
    snapshot = sha256(json.dumps([*keys, version, docx_digest, exhibit]).encode()).hexdigest()
    anchor = resolve_paragraph_review_anchor(
        docx, snapshot_sha256=snapshot, draft_version_id=UUID(version),
        expected_draft_sha256=docx_digest, ordinal=ordinal,
    )
    return ParagraphReviewScope(
        UUID(keys[0]), UUID(keys[1]), anchor.snapshot_sha256, anchor.draft_version_id,
        anchor.draft_sha256, anchor.part, anchor.ordinal, anchor.text_sha256, anchor.profile,
    )


def _lookup(db, keys, request_id):
    row = db.execute(
        "SELECT actor,snapshot,version,document_digest,part,ordinal,text_digest,profile,disposition "
        "FROM decision WHERE org=? AND matter=? AND request_id=?", (*keys, str(request_id)),
    ).fetchone()
    if row is None:
        return None
    actor, snapshot, version, digest, part, ordinal, text_digest, profile, disposition = row
    scope = ParagraphReviewScope(
        UUID(keys[0]), UUID(keys[1]), snapshot, UUID(version), digest, part, ordinal, text_digest, profile,
    )
    return ParagraphTriageDecision(request_id, UUID(actor), scope, ParagraphTriage(disposition))


def _submit(db, authenticated_keys, actor, request):
    with _serialized(db):
        active = _scope(db, authenticated_keys, actor, request.scope.ordinal)
        if active is None or request.scope != active or request.reviewer_id != actor:
            return ParagraphWritePlan.REJECT_SCOPE
        prior = _lookup(db, authenticated_keys, request.request_id)
        plan = plan_paragraph_write(active, actor, request, prior)
        if plan is ParagraphWritePlan.APPEND:
            db.execute("INSERT INTO decision VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
                *authenticated_keys, str(request.request_id), str(actor), active.snapshot_sha256,
                str(active.draft_version_id), active.draft_sha256, active.part, active.ordinal,
                active.text_sha256, active.profile, request.disposition.value,
            ))
            db.execute("INSERT INTO audit_fixture VALUES (?,?,?,?,?)", (
                *authenticated_keys, str(request.request_id), str(actor), active.snapshot_sha256,
            ))
        return plan


def _decision(db):
    scope = _scope(db, _KEYS, REVIEWER, 1)
    assert scope is not None
    return ParagraphTriageDecision(uuid4(), REVIEWER, scope, ParagraphTriage.NO_MATERIAL_ASSERTION)


def _replace_exhibit(db):
    db.execute("UPDATE active SET exhibit_digest=? WHERE org=? AND matter=?", (
        sha256(b"synthetic-exhibit-2").hexdigest(), *_KEYS,
    ))


def _counts(db):
    return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                 for table in ("decision", "audit_fixture"))


@pytest.mark.parametrize("first", ["review", "exhibit"])
def test_snapshot_order_latest_decision_and_cold_reopen(database, first):
    with closing(_connect(database)) as writer, closing(_connect(database)) as editor:
        old = _decision(writer)
        if first == "review":
            assert _submit(writer, _KEYS, REVIEWER, old) is ParagraphWritePlan.APPEND
            assert _submit(writer, _KEYS, REVIEWER, old) is ParagraphWritePlan.RETURN_IDENTICAL
        with _serialized(editor):
            _replace_exhibit(editor)
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                _submit(writer, _KEYS, REVIEWER, old)
        assert _submit(writer, _KEYS, REVIEWER, old) is ParagraphWritePlan.REJECT_SCOPE
    with closing(_connect(database)) as fresh:
        prior = _lookup(fresh, _KEYS, old.request_id)
        current = _scope(fresh, _KEYS, REVIEWER, 1)
        assert current.draft_sha256 == old.scope.draft_sha256
        assert current.snapshot_sha256 != old.scope.snapshot_sha256
        if first == "review":
            assert prior == old
            assert assess_paragraph_review(current, prior) is ParagraphReviewState.RECHECK_REQUIRED
            assert _counts(fresh) == (1, 1)
        else:
            assert prior is None
            assert assess_paragraph_review(current, None) is ParagraphReviewState.UNREVIEWED
            assert _counts(fresh) == (0, 0)
        new = replace(old, request_id=uuid4(), scope=current)
        assert _submit(fresh, _KEYS, REVIEWER, new) is ParagraphWritePlan.APPEND


def test_revocation_and_request_conflict_never_return_historical_success(database):
    with closing(_connect(database)) as db:
        request = _decision(db)
        assert _submit(db, _KEYS, REVIEWER, request) is ParagraphWritePlan.APPEND
        changed = replace(request, disposition=ParagraphTriage.CLAIM_REVIEW_REQUIRED)
        assert _submit(db, _KEYS, REVIEWER, changed) is ParagraphWritePlan.CONFLICT
        assert _submit(db, (str(uuid4()), _KEYS[1]), REVIEWER, request) is ParagraphWritePlan.REJECT_SCOPE
        assert _submit(db, _KEYS, uuid4(), request) is ParagraphWritePlan.REJECT_SCOPE
        db.execute("DELETE FROM grant_fixture WHERE org=? AND matter=? AND actor=?", (*_KEYS, str(REVIEWER)))
        assert _submit(db, _KEYS, REVIEWER, request) is ParagraphWritePlan.REJECT_SCOPE
        assert _scope(db, _KEYS, REVIEWER, 1) is None
        assert _counts(db) == (1, 1)


def test_failed_audit_rolls_back_decision_and_does_not_poison_retry(database):
    with closing(_connect(database)) as db:
        request = _decision(db)
        db.executescript("""
            CREATE TRIGGER fail_audit BEFORE INSERT ON audit_fixture
            BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END;
        """)
        with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
            _submit(db, _KEYS, REVIEWER, request)
        assert _counts(db) == (0, 0)
        db.execute("DROP TRIGGER fail_audit")
        assert _submit(db, _KEYS, REVIEWER, request) is ParagraphWritePlan.APPEND
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE decision SET actor=?", (str(uuid4()),))
        assert _lookup(db, _KEYS, request.request_id) == request
        assert _counts(db) == (1, 1)

def test_disposable_trace_holds_only_for_the_frozen_selection(database):
    with closing(_connect(database)) as db:
        decision = _decision(db)
        assert _submit(db, _KEYS, REVIEWER, decision) is ParagraphWritePlan.APPEND
        first = decision.scope
        second = _scope(db, _KEYS, REVIEWER, 2)
        assert first.text_sha256 == second.text_sha256
        selection = (first, second)
        assert project_frozen_paragraph_trace(selection, None) is None
        trace_without_decisions = project_frozen_paragraph_trace(selection, ())
        assert trace_without_decisions.no_decision_recorded == 2
    with closing(_connect(database)) as fresh:
        prior = _lookup(fresh, _KEYS, decision.request_id)
        trace = project_frozen_paragraph_trace(selection, (prior,))
        assert asdict(trace) == {
            "snapshot_sha256": first.snapshot_sha256,
            "selected_paragraphs": 2,
            "no_material_assertion_recorded": 1,
            "claim_review_required": 0,
            "no_decision_recorded": 1,
            "scope": "selected_paragraphs_only",
            "purpose": "human_triage_trace_not_claim_support_or_clearance",
        }
        fresh_second = replace(
            prior, request_id=uuid4(), scope=second, disposition=ParagraphTriage.CLAIM_REVIEW_REQUIRED,
        )
        assert _submit(fresh, _KEYS, REVIEWER, fresh_second) is ParagraphWritePlan.APPEND
        read_second = _lookup(fresh, _KEYS, fresh_second.request_id)
        complete_selection = project_frozen_paragraph_trace(selection, (prior, read_second))
        assert complete_selection.claim_review_required == 1
        assert complete_selection.no_decision_recorded == 0
        assert project_frozen_paragraph_trace(selection, (prior, prior)) is None
        assert project_frozen_paragraph_trace((first, first), (prior,)) is None
        assert project_frozen_paragraph_trace((second,), (prior,)) is None
        assert project_frozen_paragraph_trace(
            selection, (prior, replace(read_second, request_id=prior.request_id)),
        ) is None
        assert project_frozen_paragraph_trace(
            (first, replace(second, organization_id=uuid4())), (prior,),
        ) is None
        with _serialized(fresh):
            _replace_exhibit(fresh)
        current = _scope(fresh, _KEYS, REVIEWER, 1)
        assert project_frozen_paragraph_trace((current,), (prior,)) is None
        assert project_frozen_paragraph_trace(selection, (prior,)) == trace
