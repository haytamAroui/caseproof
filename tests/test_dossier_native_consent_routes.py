"""Native Web grants require a verified actor and exact scoped approval, without dispatch."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected, InvalidBearer
from apps.api.dossier_journey import create_dossier_router
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.requesty_legal_review import DOSSIER_REQUESTY_DESTINATION
from apps.api.requesty_multipass_adapter import make_requesty_luna_multipass_advisor
from apps.api.review_content_grants import REVIEW_CONSENT_TERMS, ReviewContentGrantStore
from tests.test_luna_multipass_api import _SNAP_V1, MultipassFixtureStore, _headers, _queue_url

BASE = _queue_url().removesuffix("/luna-queue")
POLICY = BASE.split("/snapshots/", 1)[0] + "/deep-review/consent-policy"
CONSENT = BASE + "/consent"
BODY = {
    "terms_version": REVIEW_CONSENT_TERMS,
    "destination": DOSSIER_REQUESTY_DESTINATION,
    "queue_item_id": None,
}


class SignedFixture(MultipassFixtureStore):
    def __init__(self) -> None:
        super().__init__(["Première version."], ["Seconde version."])
        self.role = "reviewer"
        self.read_count = 0
        self.authenticated = True
        self.token_expiry = datetime.now(UTC) + timedelta(seconds=75)
        self.rights_gate = SimpleNamespace(require_bundle=lambda **_: None)
        self.revisions = SimpleNamespace(
            verifier=SimpleNamespace(verify_bearer=self.verify),
            reserve=self.check_role,
        )

    def verify(self, bearer: str) -> SimpleNamespace:
        if bearer != "signed" or not self.authenticated:
            raise InvalidBearer
        return SimpleNamespace(expires_at=self.token_expiry)

    def check_role(
        self, bearer: str, case_id: str, request_id: str, action: str, data: dict[str, Any]
    ) -> dict[str, str]:
        assert action == "status"
        assert UUID(request_id).version == 4
        assert data == {"command_sha256": hashlib.sha256(b"caseproof-native-reviewer-status-v1").hexdigest()}
        if (bearer, case_id) != ("signed", "case-1") or self.role != "reviewer":
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return {"state": "absent"}

    def reopen(self, bearer: str, case_id: str, brief_id: str, snapshot_hash: str) -> tuple[dict[str, Any], bytes]:
        self.read_count += 1
        return super().reopen(bearer, case_id, brief_id, snapshot_hash)


def _fixture() -> tuple[TestClient, SignedFixture, ReviewContentGrantStore]:
    dossier = SignedFixture()
    ledger = ReviewRunLedger()
    grants = ReviewContentGrantStore(ledger)

    def no_provider(*_: object) -> dict[str, Any]:
        raise AssertionError("consent must never dispatch a provider")

    adapter = make_requesty_luna_multipass_advisor(
        api_key="fixture-only", issue_release=lambda *_: None, scoped_release_lookup=grants.lookup,
        reserve_call=lambda *_: True, run_ledger=ledger, native_consent=grants, post=no_provider,
    )
    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def masked(_: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(create_dossier_router(dossier, luna_multipass_advisor=adapter))
    return TestClient(app), dossier, grants


def _lookup(grants: ReviewContentGrantStore, bearer: str = "signed") -> object:
    return grants.lookup(bearer, "case-1", "brief-v1", _SNAP_V1, None, DOSSIER_REQUESTY_DESTINATION)


def test_native_policy_is_read_only_and_an_active_duplicate_does_not_extend_expiry() -> None:
    client, dossier, grants = _fixture()
    res = client.get(POLICY, headers=_headers())
    assert res.status_code == 200 and res.json()["schema"] == "caseproof-deep-review-consent-policy-v1"
    assert res.headers["cache-control"] == "no-store"
    assert _lookup(grants) is None and dossier.read_count == 0
    issued = client.post(CONSENT, headers=_headers(), json=BODY)
    duplicate = client.post(CONSENT, headers=_headers(), json=BODY)
    assert issued.status_code == duplicate.status_code == 200
    assert issued.json() == duplicate.json()
    assert datetime.fromisoformat(issued.json()["expires_at"]) == dossier.token_expiry
    assert issued.json()["queue_item_id"] is None
    assert _lookup(grants) is not None and _lookup(grants, "unrelated") is None


def test_native_issuer_requires_current_reviewer_and_fresh_verified_bearer() -> None:
    client, dossier, grants = _fixture()
    assert client.post(CONSENT, json=BODY).status_code == 401
    dossier.role = "viewer"
    assert client.get(POLICY, headers=_headers()).status_code == 404
    assert client.post(CONSENT, headers=_headers(), json=BODY).status_code == 404
    dossier.role = "reviewer"
    dossier.authenticated = False
    assert client.post(CONSENT, headers=_headers(), json=BODY).status_code == 401
    assert _lookup(grants) is None and dossier.read_count == 0


def test_native_issuer_rejects_wrong_terms_destination_and_caller_coordinates() -> None:
    client, dossier, grants = _fixture()
    for change in ({"destination": "wrong"}, {"terms_version": "obsolete"}):
        assert client.post(CONSENT, headers=_headers(), json={**BODY, **change}).status_code == 412
    assert client.post(CONSENT, headers=_headers(), json={**BODY, "reviewer": True}).status_code == 422
    assert client.post(CONSENT, headers={"Authorization": "Bearer signed"}, json=BODY).status_code == 412
    assert _lookup(grants) is None and dossier.read_count == 0


def test_revoke_can_withdraw_old_revision_without_reading_protected_documents() -> None:
    client, dossier, grants = _fixture()
    assert client.post(CONSENT, headers=_headers(), json=BODY).status_code == 200
    dossier.current = "brief-v2"
    assert client.post(CONSENT, headers=_headers(), json=BODY).status_code == 412
    reads = dossier.read_count
    response = client.request("DELETE", CONSENT, headers=_headers(), json=BODY)
    assert response.status_code == 200 and response.json()["status"] == "revoked"
    assert response.json()["expires_at"] is None and _lookup(grants) is None
    assert dossier.read_count == reads
