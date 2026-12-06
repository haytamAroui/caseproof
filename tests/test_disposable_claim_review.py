"""Disk-backed transaction rehearsal. No signed accounts, PostgreSQL, or mounted write."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, replace
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from application.litigation.claim_evidence_binding import ClaimEvidenceBinding
from application.litigation.claim_evidence_statement import ClaimEvidenceScope, ClaimEvidenceStatement
from application.litigation.claim_review_record import (
    ClaimDisposition,
    ClaimReviewIntent,
    ClaimTraceSnapshot,
    RecordedClaimReview,
    project_selected_claim_trace,
)
from apps.api.disposable_claim_evidence import sign_claim_evidence
from apps.api.disposable_claim_review import ClaimReviewConflict, ClaimReviewUnavailable, record_claim_review


def _id(number):
    return str(UUID(int=number))


def _scope():
    binding = ClaimEvidenceBinding("a" * 64, "b" * 64, "claim-" + "c" * 24, _id(8),
                                   "d" * 64, 2, "e" * 64, 14, 53)
    return ClaimEvidenceScope(*[_id(i) for i in range(1, 8)], binding=binding)


def _keys(scope):
    return scope.organization_id, scope.matter_id, scope.request_id


class _Tx:
    def __init__(self, db, current, *, fail_audit=False, now=110):
        self.db = db
        self.current = current
        self.fail_audit = fail_audit
        self._now = now

    def current_scope(self, selection):
        # Trusted scope supplied by this isolated fixture, not user input.
        assert self.db.in_transaction
        return self.current

    def now(self):
        return self._now

    def by_request(self, scope):
        row = self.db.execute(
            "select payload from decisions where org=? and matter=? and request=?", _keys(scope),
        ).fetchone()
        if row is None:
            return None
        payload = json.loads(row[0])
        scope_data = payload["scope"]
        scope_data["binding"] = ClaimEvidenceBinding(**scope_data["binding"])
        intent = payload["intent"]
        return RecordedClaimReview(
            ClaimEvidenceScope(**scope_data), ClaimReviewIntent(ClaimDisposition(intent["disposition"]),
                                                                intent["rationale"]), payload["recorded_at"],
        )

    def append_with_audit(self, record):
        key = _keys(record.scope)
        self.db.execute("insert into decisions values (?,?,?,?)", (*key, json.dumps(asdict(record))))
        audit_time = None if self.fail_audit else record.recorded_at
        self.db.execute("insert into audit values (?,?,?,?)", (*key, audit_time))


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "decisions.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            create table decisions(org text, matter text, request text, payload text not null,
                primary key(org,matter,request));
            create table audit(org text, matter text, request text, recorded integer not null,
                primary key(org,matter,request),
                foreign key(org,matter,request) references decisions(org,matter,request));
            create trigger decisions_no_update before update on decisions
            begin select raise(abort, 'immutable decision'); end;
            create trigger decisions_no_delete before delete on decisions
            begin select raise(abort, 'immutable decision'); end;
        """)
    return path


def _submit(path, authority, statement, intent, *, current, fail_audit=False, now=110):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("pragma foreign_keys=on")
        db.execute("begin immediate")
        return record_claim_review(
            _Tx(db, current, fail_audit=fail_audit, now=now), statement, sign_claim_evidence(statement, authority),
            intent, issuer_key=authority.public_key(),
        )


def test_durable_exact_retry_conflict_and_revoked_actor(database):
    scope = _scope()
    key = Ed25519PrivateKey.generate()
    proof = ClaimEvidenceStatement(scope, 100, 120)
    intent = ClaimReviewIntent(ClaimDisposition.PASSAGE_PARTIALLY_SUPPORTS, "Only the first condition")
    first = _submit(database, key, proof, intent, current=scope)
    assert _submit(database, key, proof, intent, current=scope) == first
    with pytest.raises(ClaimReviewConflict):
        _submit(database, key, proof, replace(intent, rationale="Different reason"), current=scope)
    with pytest.raises(ClaimReviewUnavailable):
        _submit(database, key, proof, intent, current=None)
    with pytest.raises(ClaimReviewUnavailable):
        _submit(database, key, proof, intent, current=scope, now=120)
    refreshed = ClaimEvidenceStatement(scope, 120, 140)
    assert _submit(database, key, refreshed, intent, current=scope, now=130) == first
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("select count(*) from decisions").fetchone() == (1,)
        assert db.execute("select count(*) from audit").fetchone() == (1,)


def test_failed_audit_rolls_back_and_recheck_cannot_reuse_old_evidence(database):
    scope = _scope()
    key = Ed25519PrivateKey.generate()
    proof = ClaimEvidenceStatement(scope, 100, 120)
    intent = ClaimReviewIntent(ClaimDisposition.NOT_VERIFIABLE, "Passage unclear")
    with pytest.raises(sqlite3.IntegrityError):
        _submit(database, key, proof, intent, current=scope, fail_audit=True)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("select count(*) from decisions").fetchone() == (0,)
    first = _submit(database, key, proof, intent, current=scope)
    changed = replace(scope, inventory_confirmation_id=_id(99),
                      binding=replace(scope.binding, snapshot="f" * 64, version_id=_id(98)))
    with pytest.raises(ClaimReviewUnavailable):
        _submit(database, key, proof, intent, current=changed)
    with closing(sqlite3.connect(database)) as db:
        historic = _Tx(db, None).by_request(scope)
        assert historic == first
        assert historic is not None
        assert project_selected_claim_trace(ClaimTraceSnapshot.from_scope(changed), (historic,)) is None
        trace = project_selected_claim_trace(ClaimTraceSnapshot.from_scope(scope), (historic,))
        assert trace is not None
        assert trace[0].exhibit_version_id == scope.binding.version_id
        assert trace[0].disposition is ClaimDisposition.NOT_VERIFIABLE
        assert "rationale" not in asdict(trace[0])
        assert "actor_id" not in asdict(trace[0])
        assert project_selected_claim_trace(ClaimTraceSnapshot.from_scope(scope), (historic, historic)) is None
    assert project_selected_claim_trace(ClaimTraceSnapshot.from_scope(scope), None) is None
    assert project_selected_claim_trace(ClaimTraceSnapshot.from_scope(changed), ()) == ()
