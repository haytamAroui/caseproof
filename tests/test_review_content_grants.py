"""Authenticated host grant persistence seam, offline with synthetic metadata."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from application.litigation.content_release import ContentRelease
from apps.api.luna_run_ledger import ReviewRunLedger, digest_key
from apps.api.requesty_legal_review import DOSSIER_REQUESTY_DESTINATION
from apps.api.review_content_grants import REVIEW_CONSENT_TERMS, ReviewContentGrantStore
from apps.api.signed_live_composition import signed_dev_app_ports

_BEARER = "synthetic-bearer-not-a-token"
_CASE = "test-dossier"
_BRIEF = "test-brief-revision"
_SNAPSHOT = "a" * 64
_CLAIM = "lclaim-" + "0" * 32
_DEST = DOSSIER_REQUESTY_DESTINATION
_NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def _grant(expiry: datetime, reference: str | None = None) -> ContentRelease:
    return ContentRelease(
        _CASE, _BRIEF, _SNAPSHOT, _DEST, hashlib.sha256(_BEARER.encode()).hexdigest(), expiry, reference
    )


def test_persistent_store_rechecks_exact_scope_and_never_renews(tmp_path: Path) -> None:
    key = Fernet.generate_key()
    file = tmp_path / "ledger"
    t = [_NOW]
    store = ReviewContentGrantStore(ReviewRunLedger(file, key), lambda: t[0])
    args = (_BEARER, _CASE, _BRIEF, _SNAPSHOT, None, _DEST)
    assert store.lookup(*args) is None
    with pytest.raises(ValueError, match="active draft authorization"):
        store.record_grant(_grant(t[0] + timedelta(seconds=190), _CLAIM), REVIEW_CONSENT_TERMS)
    base = store.record_grant(_grant(t[0] + timedelta(seconds=90)), REVIEW_CONSENT_TERMS)
    assert store.record_grant(_grant(t[0] + timedelta(seconds=190)), REVIEW_CONSENT_TERMS) == base
    claim = store.record_grant(_grant(t[0] + timedelta(seconds=190), _CLAIM), REVIEW_CONSENT_TERMS)
    assert claim.expires_at == base.expires_at
    restarted = ReviewContentGrantStore(ReviewRunLedger(file, key), lambda: t[0])
    assert restarted.lookup(*args) == base
    assert restarted.lookup(_BEARER, _CASE, _BRIEF, _SNAPSHOT, _CLAIM, _DEST) == claim
    assert store.lookup(_BEARER, _CASE, _BRIEF, "b" * 64, None, _DEST) is None
    assert store.lookup("other-bearer", _CASE, _BRIEF, _SNAPSHOT, None, _DEST) is None
    assert store.lookup(_BEARER, _CASE, _BRIEF, _SNAPSHOT, _CLAIM, "other destination") is None
    assert store.lookup(_BEARER, _CASE, _BRIEF, _SNAPSHOT, "law-" + "0" * 64, _DEST) is None
    assert _BEARER.encode() not in file.read_bytes()
    assert _CASE.encode() not in file.read_bytes()
    t[0] += timedelta(seconds=91)
    assert restarted.lookup(*args) is None


def test_revoke_cascades_and_new_explicit_grant_has_distinct_generation() -> None:
    store = ReviewContentGrantStore(ReviewRunLedger(), lambda: _NOW)
    base = _grant(_NOW + timedelta(seconds=90))
    first = store.record_grant(base, REVIEW_CONSENT_TERMS)
    store.record_grant(_grant(base.expires_at, _CLAIM), REVIEW_CONSENT_TERMS)
    store.revoke_grant(_CASE, _BRIEF, _SNAPSHOT, _BEARER, None, _DEST)
    new = store.record_grant(base, REVIEW_CONSENT_TERMS)
    assert first.grant_id != new.grant_id
    assert store.lookup(_BEARER, _CASE, _BRIEF, _SNAPSHOT, _CLAIM, _DEST) is None


def test_signed_composition_native_needs_rights_checks_and_never_auto_grants(tmp_path: Path) -> None:
    env = {
        "CASEPROOF_SIGNED_WORKBENCH_DEV": "YES",
        "CASEPROOF_DEV_PUBLISHABLE_KEY": "sb_publishable_fake-fixture-key",
        "CASEPROOF_LUNA_DEEP_REVIEW": "signed-local-v1",
        "CASEPROOF_LUNA_NATIVE_CONSENT_DEV": "YES",
        "CASEPROOF_REQUESTY_EU_KEY": "fixture",
        "CASEPROOF_LUNA_LEDGER_PATH": str(tmp_path / "ledger"),
        "CASEPROOF_LUNA_LEDGER_FERNET_KEY": Fernet.generate_key().decode(),
    }
    with pytest.raises(ValueError, match="signed rights enforcement"):
        signed_dev_app_ports(env)
    env["CASEPROOF_RIGHTS_ENFORCE_DEV"] = "YES"
    with pytest.raises(ValueError, match="approved synthetic case"):
        signed_dev_app_ports(env)
    env.update(CASEPROOF_LUNA_DEV_TEST_CASE_ID=_CASE, CASEPROOF_LUNA_DEV_TEST_BRIEF_ID=_BRIEF)
    ports = signed_dev_app_ports(env)
    native = ports["luna_multipass_advisor"].native_consent
    assert isinstance(native, ReviewContentGrantStore)
    assert native.allows_native_scope(_CASE, _BRIEF)
    assert not native.allows_native_scope(_CASE, "other-brief")
    assert not native.allows_native_scope("other-case", _BRIEF)
    assert native.lookup(_BEARER, _CASE, _BRIEF, _SNAPSHOT, None, _DEST) is None


@pytest.mark.parametrize("revoke_point,requests", [("reservation", 0), ("provider", 1)])
def test_run_never_keeps_or_restarts_results_after_revoke_and_regrant(
    revoke_point: str,
    requests: int,
) -> None:
    from io import BytesIO

    from docx import Document

    from apps.api.requesty_multipass_adapter import make_requesty_luna_multipass_advisor

    ledger = ReviewRunLedger()
    grants = ReviewContentGrantStore(ledger)
    release = _grant(datetime.now(UTC) + timedelta(seconds=90))
    grants.record_grant(release, REVIEW_CONSENT_TERMS)
    sent = 0

    def change_grant() -> None:
        grants.revoke_grant(_CASE, _BRIEF, _SNAPSHOT, _BEARER, None, _DEST)
        grants.record_grant(release, REVIEW_CONSENT_TERMS)

    def reserve(*_args: object) -> bool:
        if revoke_point == "reservation":
            change_grant()
        return True

    def post(*_args: object) -> dict[str, object]:
        nonlocal sent
        sent += 1
        if revoke_point == "provider":
            change_grant()
        return {"choices": [{"message": {"content": '{"claims":[]}'}}]}

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture",
        issue_release=lambda b, c, v, s, d: grants.lookup(b, c, v, s, None, d),
        scoped_release_lookup=grants.lookup,
        reserve_call=reserve,
        run_ledger=ledger,
        post=post,
    )
    doc = Document()
    doc.add_paragraph("Une phrase synthétique, présente uniquement dans le document de test.")
    out = BytesIO()
    doc.save(out)
    report = {"case_id": _CASE, "brief_id": _BRIEF, "snapshot_hash": _SNAPSHOT}

    def run() -> dict[str, object]:
        return advisor.run_queue(
            report=report,
            original=out.getvalue(),
            bearer=_BEARER,
            enable_pass2=True,
            max_calls=None,
            require_current_scope=lambda: None,
        )

    assert run()["unavailable_reason"] == "authorization_missing"
    assert sent == requests
    # Provisioning a different grant does not erase the existing run marker.
    assert run()["unavailable_reason"] == "outcome_unknown"
    assert sent == requests


def test_revoking_draft_forgets_stored_analyses_without_resetting_spend() -> None:
    journal = ReviewRunLedger()
    grants = ReviewContentGrantStore(journal, lambda: _NOW)
    expires = _NOW + timedelta(seconds=90)
    owner = _grant(expires).caller_digest
    draft_key = digest_key(_CASE, _BRIEF, _SNAPSHOT)
    claim_key = digest_key("selected-decision-v1", _CASE, _BRIEF, _SNAPSHOT, _CLAIM)
    grants.record_grant(_grant(expires), REVIEW_CONSENT_TERMS)
    grants.record_grant(_grant(expires, _CLAIM), REVIEW_CONSENT_TERMS)
    for key in (draft_key, claim_key):
        assert journal.inspect(key, owner, "settings", start=True)[0] == "leader"
        journal.finish(key, {"claims": ["private"]})
    budget = journal.budget(draft_key, 1, {})
    assert budget.reserve("luna_pass1")
    grants.revoke_grant(_CASE, _BRIEF, _SNAPSHOT, _BEARER, None, _DEST)
    grants.record_grant(_grant(expires), REVIEW_CONSENT_TERMS)
    for key in (draft_key, claim_key):
        assert journal.inspect(key, owner, "settings", start=True) == ("result_expired", None)
    assert not budget.reserve("decision1_verification")
