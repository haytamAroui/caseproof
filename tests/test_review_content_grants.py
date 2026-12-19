"""Authenticated host grant persistence seam, offline with synthetic metadata."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from application.litigation.content_release import ContentRelease
from apps.api.luna_run_ledger import ReviewRunLedger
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
