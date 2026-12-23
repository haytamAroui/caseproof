"""Loopback signed entry + native consent through real HTTP endpoints.

Auth, current-draft storage, signed rights lookup and Requesty are in-test ports.
The real consent issuer, revocation, provider fences, caches and budgets run
unchanged. This does not claim coverage of live Auth/RLS or use any API key.
"""

from __future__ import annotations

import copy
import re
import runpy
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from application.data_rights import Action, RightsPolicy
from apps.api import litigation_development_app as development
from apps.api import signed_live_composition as composition
from apps.api.access_control import AccessFailure, AccessRejected, InvalidBearer
from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.requesty_legal_review import CHAT_ENDPOINT, DECISION_ENDPOINT, DOSSIER_REQUESTY_DESTINATION
from apps.api.supabase_auth_verifier import HttpsSupabaseUserLookup, SupabaseAuthUserVerifier
from tests.test_luna_integrated_release_gate import (
    BRIEF,
    CASE,
    NEXT_BRIEF,
    NEXT_SNAP,
    SECOND,
    SNAP,
    TOKEN,
    Gate,
    _base,
    _headers,
    _queue,
)
from tests.test_luna_integrated_release_gate import gate as gate

ACTOR = "11111111-1111-4111-8111-111111111111"
TERMS = "caseproof-requesty-eu-v1"
POLICY = f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/deep-review/consent-policy"


@dataclass
class Session:
    fixture: Gate
    processing_permitted: bool = True
    reviewer_permitted: bool = True

    def client(self) -> TestClient:
        # Use the actual runnable application bootstrap, not a bespoke test
        # router that could wire a grant issuer the real entry never installs.
        entry = runpy.run_module("apps.api.dev_live_entry", run_name="_caseproof_native_consent_fixture")
        return TestClient(entry["app"], client=("127.0.0.1", 50000))


@pytest.fixture()
def native(gate: Gate, monkeypatch: pytest.MonkeyPatch) -> Session:
    session = Session(gate)
    # Never consult ambient dev/production configuration. The application sees
    # only these synthetic values; its normal auth/rights/provider ports get
    # replaced at their transport boundaries.
    for name in (
        "CASEPROOF_DEV_AUTH_ADMIN_KEY",
        "CASEPROOF_LEGAL_CORPUS_BY_CASE",
        "CASEPROOF_PHASE3_LIVE",
        "CASEPROOF_WORKSPACE_ENABLED",
        "CASEPROOF_PAGE_WORKER_SECRET",
        "CASEPROOF_RECEIPT_HMAC_SECRET",
        "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS",
        "CASEPROOF_REVIEW_RECORD_SIGNING_KEY_HEX",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in {
        **gate.env,
        "CASEPROOF_LUNA_NATIVE_CONSENT_DEV": "YES",
        "CASEPROOF_RIGHTS_ENFORCE_DEV": "YES",
        "CASEPROOF_LUNA_DEV_TEST_ACTOR_ID": ACTOR,
        "CASEPROOF_LUNA_DEV_TEST_CASE_ID": CASE,
        "CASEPROOF_LUNA_DEV_TEST_BRIEF_ID": BRIEF,
    }.items():
        monkeypatch.setenv(name, value)

    def verify_bearer(_self: Any, token: str) -> SimpleNamespace:
        if token != TOKEN:
            raise InvalidBearer("fixture: not the signed user")
        return SimpleNamespace(subject_id=ACTOR, expires_at=datetime.now(UTC) + timedelta(minutes=10))

    def verified_user(_self: Any, token: str) -> dict[str, str]:
        verify_bearer(None, token)
        return {"id": ACTOR, "email": "reviewer@example.invalid"}

    def get_rights(
        _self: Any, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> RightsPolicy:
        assert bearer == TOKEN and case_id == CASE and document_id and version_id
        return RightsPolicy(1, "synthetic authorization only", {Action.PROCESS: session.processing_permitted})

    def revision_status(
        bearer: str, case_id: str, request_id: str, action: str, payload: dict[str, Any]
    ) -> dict[str, str]:
        assert bearer == TOKEN and case_id == CASE and UUID(request_id)
        assert action == "status", "issue and lookup must not write a draft revision"
        assert set(payload) == {"command_sha256"} and re.fullmatch(r"[a-f0-9]{64}", payload["command_sha256"])
        if not session.reviewer_permitted:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return {"state": "absent"}

    def dossier_store(*_args: Any, rights_gate: Any, **_kwargs: Any) -> Any:
        # Reuse the readback fixture and preserve the host-installed rights gate.
        # Mutations must still go through SignedRightsGate against that backend.
        gate.store.rights_gate = rights_gate
        gate.store.revisions = SimpleNamespace(
            verifier=SimpleNamespace(verify_bearer=lambda token: verify_bearer(None, token)),
            reserve=revision_status,
        )
        return gate.store

    compose = composition.signed_dev_app_ports

    def signed_ports(_ambient: Mapping[str, str]) -> dict[str, Any]:
        return compose(
            {
                **gate.env,
                "CASEPROOF_LUNA_NATIVE_CONSENT_DEV": "YES",
                "CASEPROOF_RIGHTS_ENFORCE_DEV": "YES",
                "CASEPROOF_LUNA_DEV_TEST_ACTOR_ID": ACTOR,
                "CASEPROOF_LUNA_DEV_TEST_CASE_ID": CASE,
                "CASEPROOF_LUNA_DEV_TEST_BRIEF_ID": BRIEF,
            },
            deep_review_post=gate.provider,
        )

    monkeypatch.setattr(composition, "signed_dev_app_ports", signed_ports)
    monkeypatch.setattr(development, "DossierStore", dossier_store)
    monkeypatch.setattr(SupabaseAuthUserVerifier, "verify_bearer", verify_bearer)
    monkeypatch.setattr(HttpsSupabaseUserLookup, "get_verified_user", verified_user)
    monkeypatch.setattr(SignedRightsPolicyReader, "read", get_rights)

    def get_rights_bundle(_reader, *, bearer, case_id, sources):
        return tuple(get_rights(_reader, bearer=bearer, case_id=case_id, document_id=document, version_id=version)
                     for document, version in sources)

    monkeypatch.setattr(SignedRightsPolicyReader, "read_bundle", get_rights_bundle)
    return session


def _consent_body(queue_item_id: str | None = None) -> dict[str, str | None]:
    return {
        "terms_version": TERMS,
        "destination": DOSSIER_REQUESTY_DESTINATION,
        "queue_item_id": queue_item_id,
    }


def _get_capability(client: TestClient) -> dict[str, Any]:
    response = client.get(_base() + "/capability", headers=_headers())
    assert response.status_code == 200, response.text
    return dict(response.json())


def _grant(client: TestClient, queue_item_id: str | None = None) -> None:
    result = client.post(_base() + "/consent", headers=_headers(), json=_consent_body(queue_item_id))
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    grant = result.json()
    assert grant["schema"] == "caseproof-deep-review-consent-v1"
    assert "caller_digest" not in grant and "claims" not in grant
    assert grant["status"] == "granted" and grant["queue_item_id"] == queue_item_id
    assert (grant["destination"], grant["terms_version"]) == (DOSSIER_REQUESTY_DESTINATION, TERMS)
    assert (grant["case_id"], grant["brief_id"], grant["snapshot_hash"]) == (CASE, BRIEF, SNAP)


def _revoke(client: TestClient, queue_item_id: str | None = None) -> None:
    result = client.request(
        "DELETE", _base() + "/consent", headers=_headers(), json=_consent_body(queue_item_id)
    )
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "revoked" and result.json()["expires_at"] is None


def test_native_entry_requires_a_visible_grant_before_sending_claims(native: Session) -> None:
    calls = native.fixture.calls
    with native.client() as client:
        policy = client.get(POLICY, headers=_headers())
        assert policy.status_code == 200, policy.text
        assert (policy.json()["destination"], policy.json()["terms_version"]) == (
            DOSSIER_REQUESTY_DESTINATION,
            TERMS,
        )
        assert _get_capability(client)["available"] is False
        denied = _queue(client)
        assert denied["unavailable_reason"] == "authorization_missing" and denied["claims"] == []
        assert denied["metrics"]["budget_calls_used_total"] == 0
        assert not calls

        wrong_terms = {**_consent_body(), "terms_version": "retired-policy-version"}
        assert client.post(_base() + "/consent", headers=_headers(), json=wrong_terms).status_code == 412
        assert _get_capability(client)["available"] is False
        _grant(client)
        assert not calls  # consent is not a request to process in the background on its own
        assert _get_capability(client)["available"] is True
        selected = next(row for row in _queue(client)["claims"] if row["exact_quote"] == SECOND)
        qid = selected["queue_item_id"]
        endpoint = _base() + f"/claims/{qid}/model-advisory"
        no_claim_grant = client.post(endpoint, headers=_headers(), json={})
        assert no_claim_grant.status_code in {403, 404, 409, 412}
        assert [url for url, _ in calls] == [CHAT_ENDPOINT]

        _grant(client, qid)
        assert [url for url, _ in calls] == [CHAT_ENDPOINT]
        advice = client.post(endpoint, headers=_headers(), json={})
        assert advice.status_code == 200, advice.text
        assert advice.json()["advisory"]["state"] == "advisory_only"
        assert [url for url, _ in calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]

        _revoke(client, qid)
        assert client.post(endpoint, headers=_headers(), json={}).status_code in {403, 404, 409, 412}
        assert [url for url, _ in calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]
        _revoke(client)

    # Reconstruct the entrypoint. A restart may not resurrect revoked consent
    # from the extraction journal, replay old text, or redispatch.
    with native.client() as restarted:
        assert _get_capability(restarted)["available"] is False
        not_available = _queue(restarted)
        assert not_available["unavailable_reason"] == "authorization_missing"
        assert not_available["claims"] == []
        assert [url for url, _ in calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]
        _grant(restarted)
        assert _queue(restarted)["claims"] == []
        assert [url for url, _ in calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]


def test_native_entry_cannot_reuse_old_consent_after_revision_changes(native: Session) -> None:
    calls = native.fixture.calls
    with native.client() as client:
        _grant(client)
        assert not calls
        # A new frozen result can also be generated without changing the Word
        # version, e.g. after evidence changes. Brief-level permission is not enough.
        alternate_snapshot = "4" * 64
        alternate = copy.deepcopy(native.fixture.store.reports[(BRIEF, SNAP)])
        alternate["snapshot_hash"] = alternate_snapshot
        native.fixture.store.reports[(BRIEF, alternate_snapshot)] = alternate
        same_brief = _queue(client, BRIEF, alternate_snapshot)
        assert same_brief["unavailable_reason"] == "authorization_missing" and same_brief["claims"] == []
        native.fixture.store.current = NEXT_BRIEF
        old_grant = client.post(_base() + "/consent", headers=_headers(), json=_consent_body())
        assert old_grant.status_code == 412
        result = _queue(client, NEXT_BRIEF, NEXT_SNAP)
        assert result["unavailable_reason"] == "authorization_missing" and result["claims"] == []
        assert result["metrics"]["budget_calls_used_total"] == 0
        assert not calls
        # The previous revision may no longer be loaded; withdrawing its prior
        # consent must not require reopening the protected bytes.
        _revoke(client)


def test_native_entry_cannot_grant_when_source_processing_is_not_permitted(native: Session) -> None:
    native.processing_permitted = False
    with native.client() as client:
        assert client.get(POLICY, headers=_headers()).status_code in {403, 404}
        result = client.post(_base() + "/consent", headers=_headers(), json=_consent_body())
        assert result.status_code in {403, 404}, result.text
        assert not native.fixture.calls

        native.processing_permitted = True
        assert client.get(POLICY, headers=_headers()).status_code == 200
        assert _get_capability(client)["available"] is False
        assert _queue(client)["claims"] == []
        assert not native.fixture.calls


def test_native_entry_blocks_ineligible_confidential_dossier_across_all_ai_routes(
    native: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.api.review_content_grants import ReviewContentGrantStore

    monkeypatch.setattr(ReviewContentGrantStore, "allows_case", lambda _self, _c: False)
    with native.client() as client:
        assert client.get(POLICY, headers=_headers()).status_code in {403, 404}
        assert client.get(_base() + "/capability", headers=_headers()).status_code in {403, 404}
        assert client.post(_base() + "/consent", headers=_headers(), json=_consent_body()).status_code in {403, 404}
        assert client.post(
            _base() + "/consent",
            headers=_headers(),
            json={"terms_version": "other", "destination": "other", "queue_item_id": None},
        ).status_code == 404
        assert client.post(
            _base() + "/luna-queue", headers=_headers(), json={"enable_pass2": False},
        ).status_code in {403, 404}
        assert not native.fixture.calls


def test_native_entry_revoked_processing_rights_block_dispatch_on_active_consent(native: Session) -> None:
    with native.client() as client:
        _grant(client)
        assert _get_capability(client)["available"] is True
        native.processing_permitted = False
        response = client.post(_base() + "/luna-queue", headers=_headers(), json={"enable_pass2": False})
        assert response.status_code in {403, 404}, response.text
        assert not native.fixture.calls


def test_native_entry_requires_a_reviewer_at_issue_and_at_dispatch(native: Session) -> None:
    with native.client() as client:
        native.reviewer_permitted = False
        denied = client.post(_base() + "/consent", headers=_headers(), json=_consent_body())
        assert denied.status_code in {403, 404}, denied.text
        native.reviewer_permitted = True
        _grant(client)
        assert _get_capability(client)["available"] is True
        native.reviewer_permitted = False
        denied_dispatch = client.post(
            _base() + "/luna-queue", headers=_headers(), json={"enable_pass2": False}
        )
        assert denied_dispatch.status_code in {403, 404} or (
            denied_dispatch.status_code == 200
            and denied_dispatch.json()["unavailable_reason"] == "authorization_missing"
        )
        assert not native.fixture.calls


def test_signed_host_shared_cap_stops_selected_advice_after_inventory(native: Session) -> None:
    native.fixture.env["CASEPROOF_LUNA_SNAPSHOT_CALL_CAP"] = "1"
    with native.client() as client:
        _grant(client)
        selected = next(row for row in _queue(client)["claims"] if row["exact_quote"] == SECOND)
        qid = selected["queue_item_id"]
        _grant(client, qid)
        assert _get_capability(client)["budget"]["remaining"] == 0
        response = client.post(_base() + f"/claims/{qid}/model-advisory", headers=_headers(), json={})
        assert response.status_code == 429 or (
            response.status_code == 200 and response.json()["advisory"]["state"] == "not_evaluated"
        )
        assert [url for url, _ in native.fixture.calls] == [CHAT_ENDPOINT]
        _revoke(client)
        assert _get_capability(client)["budget"]["used"] == 1
