import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from threading import Barrier

import pytest

from application.litigation.corpus_release import (
    Candidate,
    ReleaseLedger,
    ReleaseRefused,
    SourceObservation,
    observe,
)
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    EvidenceError,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
    Relation,
    Representation,
    TextLayerKind,
    validate_publication_evidence,
)

NOW = datetime(2026, 12, 23, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
PDF = b"%PDF-1.7 disposable publication fixture"
SHA = sha256(PDF).hexdigest()
LAYER = b"official line"
ISSUE = IssueIdentity("reference-1", date(2020, 1, 1), "issue-1", "fr")
ARTIFACT = PublicationArtifact(SHA, Representation.ORIGINAL_ISSUE, ISSUE, 9)
RESOURCE = "be.civil.book8.fr.justel"
LINK = PublicationEvidence(
    RESOURCE, "8.5", ISSUE, Relation.ENACTED_BY, SHA, 2, "581",
    layer_kind=TextLayerKind.PUBLISHER_TEXT, extraction_engine="disposable", extraction_version="1",
    layer_sha256=sha256(LAYER).hexdigest(), text_start=0, text_end=8, quote="official",
)
APPROVAL = ProvenanceApproval("reviewer", LINK, "approved-receipt", frozenset(
    {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"},
))
POLICY = PublicationRights(SHA, "disposable", 1, "reviewed fixture", NOW, LATER,
                           frozenset({Operation.PROMOTE, Operation.EXTRACT}))
PACK = b"Test pack artifact"
CANDIDATE = Candidate(
    "a" * 64, sha256(PACK).hexdigest(), "test-parser", "acquirer",
    (SourceObservation(RESOURCE, SHA, "c" * 64, 1),), ("8.5/fr",),
)


@pytest.fixture
def setup(tmp_path):
    store = {SHA: PDF, "pack": PACK, "layer": LAYER}
    trusted = {APPROVAL.receipt_reference: APPROVAL}
    roles = {
        ("acquirer", "acquire"), ("reviewer", "review"), ("publisher", "publish"),
        ("admin", "rights"), ("admin", "withdraw"),
    }

    def verify(candidate, basis, now):
        approval = trusted.get(basis)
        if not approval or candidate.pack_sha256 != sha256(store["pack"]).hexdigest():
            return False
        if candidate.sources[0].original_sha256 != ARTIFACT.sha256:
            return False
        try:
            return validate_publication_evidence(
                LINK, artifact=ARTIFACT, read_object=store.__getitem__,
                rights=EditionRightsRegistry((POLICY,)), scope="disposable", now=now,
                approval=approval, read_page_layer=lambda _, __: store["layer"], operation=Operation.PROMOTE,
            ) == "reviewed_publication"
        except EvidenceError:
            return False

    ledger = ReleaseLedger(tmp_path / "ledger.sqlite3", authorize=lambda actor, role: (actor, role) in roles,
                           verify_reviewed_candidate=verify)
    ledger.record_rights(RESOURCE, 1, allowed=True, expires=LATER, actor="admin", reason="fixture", now=NOW)
    return ledger, store


def _stage(ledger, candidate=CANDIDATE):
    digest = ledger.stage(candidate, now=NOW)
    ledger.review(digest, review_version=1, reviewer="reviewer", approved=True, basis=APPROVAL.receipt_reference,
                  expires=LATER, now=NOW)
    return digest


def _publish(ledger, digest, expected, *, rollback=False):
    return ledger.publish(digest, expected=expected, publisher="publisher", reason="explicit test review",
                          now=NOW, rollback=rollback)


def test_diffs_rights_only_original_only_and_scope():
    source = CANDIDATE.sources[0]
    assert observe(CANDIDATE, replace(CANDIDATE, sources=(replace(source, rights_version=2),))) == {
        RESOURCE: ("rights",),
    }
    assert observe(CANDIDATE, replace(CANDIDATE, sources=(replace(source, original_sha256="d" * 64),))) == {
        RESOURCE: ("original_bytes",),
    }
    assert observe(CANDIDATE, replace(CANDIDATE, coverage=("8.5/fr", "8.6/fr")))["$coverage"] == (
        "coverage_changed",
    )


def test_trusted_receipt_pack_and_layer_are_rechecked(setup):
    ledger, store = setup
    digest = ledger.stage(CANDIDATE, now=NOW)
    with pytest.raises(ReleaseRefused, match="trusted"):
        ledger.review(digest, review_version=1, reviewer="reviewer", approved=True, basis="forged",
                      expires=LATER, now=NOW)
    _stage(ledger)
    store["layer"] = b"modified"
    with pytest.raises(ReleaseRefused, match="receipt"):
        _publish(ledger, digest, (None, 0))
    store["layer"] = LAYER
    store["pack"] = b"modified"
    with pytest.raises(ReleaseRefused, match="receipt"):
        _publish(ledger, digest, (None, 0))
    store["pack"] = PACK
    assert _publish(ledger, digest, (None, 0)) == 1
    assert ledger.available_default(now=NOW) == digest
    assert ledger.available_default(now=LATER) is None


def test_concurrent_cas_same_base_has_one_winner_and_rollback_preserves_history(setup):
    ledger, _ = setup
    first = _stage(ledger)
    second = _stage(ledger, replace(CANDIDATE, manifest_sha256="d" * 64))
    barrier = Barrier(2)

    def publish(digest):
        barrier.wait()
        try:
            _publish(ledger, digest, (None, 0))
            return digest
        except ReleaseRefused:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, [first, second]))
    assert sum(x is not None for x in results) == 1
    winner = next(x for x in results if x is not None)
    other = next(x for x in (first, second) if x != winner)
    assert _publish(ledger, other, (winner, 1)) == 2
    assert _publish(ledger, winner, (other, 2), rollback=True) == 3
    with pytest.raises(ReleaseRefused, match="generation"):
        _publish(ledger, other, (winner, 1))


def test_concurrent_revocation_and_publish_never_leave_accessible_edition(setup):
    ledger, _ = setup
    digest = _stage(ledger)
    barrier = Barrier(2)

    def revoke():
        barrier.wait()
        ledger.record_rights(RESOURCE, 2, allowed=False, expires=LATER, actor="admin", reason="withdrawn", now=NOW)

    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(revoke)
        barrier.wait()
        try:
            _publish(ledger, digest, (None, 0))
        except ReleaseRefused:
            pass
        future.result()
    assert ledger.available_default(now=NOW) is None
    with pytest.raises(ReleaseRefused, match="rights"):
        _publish(ledger, digest, ledger.pointer())
    ledger.withdraw(digest, actor="admin", reason="operational hold", now=NOW)
    with pytest.raises(ReleaseRefused, match="withdrawn"):
        _publish(ledger, digest, ledger.pointer())


def test_publisher_role_is_actually_checked(setup):
    ledger, _ = setup
    digest = _stage(ledger)
    with pytest.raises(ReleaseRefused, match="not authorized"):
        ledger.publish(digest, expected=(None, 0), publisher="reviewer", reason="self-approved", now=NOW)
    assert ledger.pointer() == (None, 0)


def test_restart_and_read_only_observation_cli_use_single_ledger(setup, tmp_path):
    ledger, _ = setup
    digest = _stage(ledger)
    _publish(ledger, digest, (None, 0))
    reopened = ReleaseLedger(
        ledger.path, authorize=ledger._authorize, verify_reviewed_candidate=ledger._verify_reviewed_candidate,
    )
    assert reopened.pointer() == (digest, 1)
    assert reopened.available_default(now=NOW) == digest
    source = CANDIDATE.sources[0]
    path = tmp_path / "receipt.json"
    changed = replace(CANDIDATE, sources=(replace(source, original_sha256="b" * 64, rights_version=2),))
    path.write_text(json.dumps(changed.payload()), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "scripts.sync_legal_sources", str(path), "--ledger", str(ledger.path)],
        check=True, capture_output=True, text=True,
    )
    report = json.loads(result.stdout)
    assert report["changed"] == {RESOURCE: ["original_bytes", "rights"]}
    assert report["observed_generation"] == 1
    assert report["eligible_for_publication"] is False
    assert reopened.pointer() == (digest, 1)
