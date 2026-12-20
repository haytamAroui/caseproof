"""Tests for signed source-version rights inspection and recording API (ADR 0036)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.source_rights_api import SignedSourceRightsStore

CASE_ID = "11111111-1111-4111-8111-111111111111"
DOC_ID = "22222222-2222-4222-8222-222222222222"
VER_ID = "33333333-3333-4333-8333-333333333333"
PARENT_VER_ID = "44444444-4444-4444-8444-444444444444"
OTHER_CASE_ID = "99999999-9999-4999-8999-999999999999"
PUB_KEY = "sb_publishable_caseproof_dev_test_key"


def _rights_url(case_id: str = CASE_ID, doc_id: str = DOC_ID, ver_id: str = VER_ID) -> str:
    return f"/v2/matters/{case_id}/sources/{doc_id}/versions/{ver_id}/rights"


@dataclass
class _InMemoryRightsRpc:
    """Simulates caseproof_rights_current, caseproof_rights_recorded, and caseproof_rights_manage."""

    owner_bearer: str = "owner-jwt-token"
    reader_only_bearer: str = "reader-only-jwt-token"
    outsider_bearer: str = "outsider-jwt-token"
    versions: dict[tuple[str, str, str], list[dict[str, Any]]] = field(default_factory=dict)
    requests: dict[tuple[str, str], tuple[str, str, str, str, int]] = field(default_factory=dict)
    parent_link: dict[tuple[str, str, str], tuple[str, str, str]] = field(default_factory=dict)
    seen_headers: list[dict[str, str]] = field(default_factory=list)
    override_response: tuple[int, bytes] | None = None
    override_by_endpoint: dict[str, tuple[int, bytes]] = field(default_factory=dict)

    def _raw_projection(self, key: tuple[str, str, str], *, include_audit: bool = False) -> dict[str, Any]:
        history = self.versions.get(key, [])
        if not history:
            return {"policy_status": "missing"}
        latest = history[-1]
        out: dict[str, Any] = {
            "policy_status": "present",
            "policy_version": latest["policy_version"],
            "origin": latest["origin"],
            "classification": latest["classification"],
            "authorization_reference_present": bool(latest["authorization_reference"]),
            "process": latest["process"],
            "indexForSearch": latest["indexForSearch"],
            "useAcrossMatters": latest["useAcrossMatters"],
            "export": latest["export"],
        }
        if include_audit:
            out["recorded_by_user_id"] = latest["recorded_by_user_id"]
            out["recorded_at"] = latest["recorded_at"]
        return out

    def _effective_projection(self, key: tuple[str, str, str]) -> dict[str, Any]:
        policy = self._raw_projection(key)
        if policy["policy_status"] != "present":
            return policy
        parents: list[dict[str, Any]] = []
        current_key = key
        while current_key in self.parent_link:
            parent_key = self.parent_link[current_key]
            parent_policy = self._raw_projection(parent_key)
            if parent_policy["policy_status"] != "present":
                return {"policy_status": "missing"}
            for flag in (
                "process",
                "indexForSearch",
                "useAcrossMatters",
                "export",
                "authorization_reference_present",
            ):
                policy[flag] = bool(policy[flag]) and bool(parent_policy[flag])
            parents.append(
                {
                    "version_id": parent_key[2],
                    "policy_version": parent_policy["policy_version"],
                }
            )
            current_key = parent_key
        policy["effective_parent_policy_versions"] = parents
        return policy

    def __call__(self, endpoint: str, body: bytes, headers: dict[str, str]) -> tuple[int, bytes]:
        self.seen_headers.append(dict(headers))
        if endpoint in self.override_by_endpoint:
            return self.override_by_endpoint[endpoint]
        if self.override_response is not None:
            return self.override_response
        auth = headers.get("Authorization", "")
        bearer = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else ""
        if bearer not in {self.owner_bearer, self.reader_only_bearer, self.outsider_bearer}:
            return 401, json.dumps({"message": "invalid token"}).encode()
        payload = json.loads(body)
        case_id = payload["p_case"]
        doc_id = payload["p_document"]
        ver_id = payload["p_version"]
        key = (case_id, doc_id, ver_id)

        if endpoint == "/rest/v1/rpc/caseproof_rights_current":
            if bearer == self.outsider_bearer or case_id != CASE_ID:
                return 403, json.dumps({"code": "42501", "message": "rights unavailable"}).encode()
            return 200, json.dumps(self._effective_projection(key)).encode()

        if endpoint == "/rest/v1/rpc/caseproof_rights_recorded":
            if bearer == self.outsider_bearer or case_id != CASE_ID:
                return 403, json.dumps({"code": "42501", "message": "rights unavailable"}).encode()
            return 200, json.dumps(self._raw_projection(key, include_audit=True)).encode()

        if endpoint == "/rest/v1/rpc/caseproof_rights_manage":
            if bearer != self.owner_bearer or case_id != CASE_ID:
                return 403, json.dumps({"code": "42501", "message": "rights unavailable"}).encode()
            expected = payload["p_expected_version"]
            req_id = payload["p_request"]
            pol = payload["p_policy"]
            digest = hashlib.sha256(json.dumps(pol, sort_keys=True).encode()).hexdigest()
            prior = self.requests.get((case_id, req_id))
            if prior is not None:
                p_doc, p_ver, p_digest, p_actor, p_policy_ver = prior
                if (
                    p_actor == bearer
                    and p_doc == doc_id
                    and p_ver == ver_id
                    and p_digest == digest
                    and p_policy_ver == expected + 1
                ):
                    return 200, json.dumps({"policy_version": p_policy_ver, "replay": True}).encode()
                return 409, json.dumps({"code": "23505", "message": "rights request replay conflict"}).encode()
            history = self.versions.setdefault(key, [])
            current_ver = history[-1]["policy_version"] if history else 0
            if current_ver != expected:
                return 409, json.dumps({"code": "23505", "message": "stale rights policy version"}).encode()
            next_ver = current_ver + 1
            history.append(
                {
                    "policy_version": next_ver,
                    "recorded_by_user_id": "55555555-5555-4555-8555-555555555555",
                    "recorded_at": "2026-12-20T07:40:00+00:00",
                    **pol,
                }
            )
            self.requests[(case_id, req_id)] = (doc_id, ver_id, digest, bearer, next_ver)
            return 200, json.dumps({"policy_version": next_ver, "replay": False}).encode()

        return 404, b"{}"


def _client(rpc: _InMemoryRightsRpc) -> TestClient:
    store = SignedSourceRightsStore(PUB_KEY, transport=rpc)
    app = create_litigation_development_app(source_rights=store)
    return TestClient(app, client=("127.0.0.1", 50000))


def test_read_missing_record_v1_update_v2_and_never_echo_firm_reference() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}

    missing_proj = {
        "policy_status": "missing",
        "policy_version": 0,
        "origin": None,
        "classification": None,
        "authorization_reference_present": False,
        "process": False,
        "indexForSearch": False,
        "useAcrossMatters": False,
        "export": False,
    }
    initial = api.get(_rights_url(), headers=headers)
    assert initial.status_code == 200
    assert initial.json() == {
        "schema": "caseproof-source-rights-v1",
        "case_id": CASE_ID,
        "document_id": DOC_ID,
        "version_id": VER_ID,
        "recorded": missing_proj,
        "effective": missing_proj,
        "recorded_by_user_id": None,
        "recorded_at": None,
        "effective_parent_policy_versions": [],
    }

    req1 = str(uuid4())
    secret_ref = "ENGAGEMENT-LETTER-2026-PRIVATE-DPA-991"
    created = api.post(
        _rights_url(),
        headers={**headers, "Idempotency-Key": req1},
        json={
            "request_id": req1,
            "expected_version": 0,
            "authorization_reference": f"  {secret_ref}  ",
            "process": True,
            "export": True,
            "indexForSearch": False,
            "useAcrossMatters": False,
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["schema"] == "caseproof-source-rights-receipt-v1"
    assert body["policy_version"] == 1
    assert body["replay"] is False
    assert body["request_id"] == req1
    assert body["current"]["recorded_by_user_id"] == "55555555-5555-4555-8555-555555555555"
    assert body["current"]["recorded_at"] == "2026-12-20T07:40:00+00:00"
    for side in ("recorded", "effective"):
        assert body["current"][side]["policy_status"] == "present"
        assert body["current"][side]["policy_version"] == 1
        assert body["current"][side]["authorization_reference_present"] is True
        assert body["current"][side]["process"] is True
        assert body["current"][side]["export"] is True
        assert body["current"][side]["indexForSearch"] is False
        assert body["current"][side]["useAcrossMatters"] is False
    # Privacy-minimal invariant: raw firm authorization reference is never returned.
    assert secret_ref not in created.text

    # Exact idempotent replay returns replay=True without incrementing version.
    replayed = api.post(
        _rights_url(),
        headers={**headers, "Idempotency-Key": req1},
        json={
            "request_id": req1,
            "expected_version": 0,
            "authorization_reference": secret_ref,
            "process": True,
            "export": True,
            "indexForSearch": False,
            "useAcrossMatters": False,
        },
    )
    assert replayed.status_code == 200
    assert replayed.json()["policy_version"] == 1
    assert replayed.json()["replay"] is True

    # Stale CAS expected_version=0 with new request_id fails closed with 409.
    stale = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": secret_ref,
            "process": True,
            "export": False,
        },
    )
    assert stale.status_code == 409

    # Conflicting replay payload on same request_id fails closed with 409.
    conflict = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": req1,
            "expected_version": 0,
            "authorization_reference": secret_ref,
            "process": True,
            "export": False,
        },
    )
    assert conflict.status_code == 409

    # Advancing from v1 -> v2 with expected_version=1 succeeds.
    req2 = str(uuid4())
    updated = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": req2,
            "expected_version": 1,
            "authorization_reference": secret_ref,
            "process": True,
            "export": False,
            "indexForSearch": True,
            "useAcrossMatters": False,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["policy_version"] == 2
    assert updated.json()["current"]["recorded"]["export"] is False
    assert updated.json()["current"]["recorded"]["indexForSearch"] is True
    assert updated.json()["current"]["effective"]["export"] is False
    assert updated.json()["current"]["effective"]["indexForSearch"] is True
    # Only the public publishable key + user JWT were ever sent upstream.
    assert all(h["apikey"] == PUB_KEY for h in rpc.seen_headers)
    assert all(h["Authorization"] == f"Bearer {rpc.owner_bearer}" for h in rpc.seen_headers)


def test_derived_version_separates_recorded_from_parent_restricted_effective() -> None:
    rpc = _InMemoryRightsRpc()
    rpc.parent_link[(CASE_ID, DOC_ID, VER_ID)] = (CASE_ID, DOC_ID, PARENT_VER_ID)
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}

    # Parent missing while child has recorded v1: effective stays missing, recorded keeps v1!
    child_v1 = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-CHILD-1",
            "process": True,
            "export": True,
            "indexForSearch": True,
            "useAcrossMatters": False,
        },
    )
    assert child_v1.status_code == 200
    body_parent_missing = child_v1.json()["current"]
    assert body_parent_missing["recorded"]["policy_status"] == "present"
    assert body_parent_missing["recorded"]["policy_version"] == 1
    assert body_parent_missing["recorded"]["export"] is True
    assert body_parent_missing["effective"]["policy_status"] == "missing"
    assert body_parent_missing["effective"]["policy_version"] == 0
    assert body_parent_missing["effective"]["export"] is False

    # Parent records export=false, indexForSearch=true, process=true:
    parent_v1 = api.post(
        _rights_url(ver_id=PARENT_VER_ID),
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-PARENT-1",
            "process": True,
            "export": False,
            "indexForSearch": True,
            "useAcrossMatters": False,
        },
    )
    assert parent_v1.status_code == 200

    # Child now shows recorded export=true vs effective export=false!
    child_get = api.get(_rights_url(), headers=headers)
    assert child_get.status_code == 200
    view = child_get.json()
    assert view["recorded"]["policy_version"] == 1
    assert view["recorded"]["export"] is True
    assert view["recorded"]["indexForSearch"] is True
    assert view["effective"]["policy_version"] == 1
    assert view["effective"]["export"] is False
    assert view["effective"]["indexForSearch"] is True
    assert view["effective_parent_policy_versions"] == [
        {"version_id": PARENT_VER_ID, "policy_version": 1},
    ]

    # Updating child with expected_version=1 succeeds (never fooled by parent).
    child_v2 = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "expected_version": 1,
            "authorization_reference": "DPA-CHILD-2",
            "process": True,
            "export": True,
            "indexForSearch": False,
            "useAcrossMatters": False,
        },
    )
    assert child_v2.status_code == 200
    assert child_v2.json()["current"]["recorded"]["export"] is True
    assert child_v2.json()["current"]["recorded"]["indexForSearch"] is False
    assert child_v2.json()["current"]["effective"]["export"] is False
    assert child_v2.json()["current"]["effective"]["indexForSearch"] is False


def test_reader_without_rights_manage_can_read_but_cannot_mutate_and_outsider_is_masked() -> None:
    rpc = _InMemoryRightsRpc()
    rpc.parent_link[(CASE_ID, DOC_ID, VER_ID)] = (CASE_ID, DOC_ID, PARENT_VER_ID)
    api = _client(rpc)

    # Seed parent v1 and child v1
    assert api.post(
        _rights_url(ver_id=PARENT_VER_ID),
        headers={"Authorization": f"Bearer {rpc.owner_bearer}"},
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-PARENT-01",
            "process": True,
            "export": True,
        },
    ).status_code == 200
    res = api.post(
        _rights_url(),
        headers={"Authorization": f"Bearer {rpc.owner_bearer}"},
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-2026-01",
            "process": True,
            "export": True,
        },
    )
    assert res.status_code == 200
    assert res.json()["current"]["effective_parent_policy_versions"] == [
        {"version_id": PARENT_VER_ID, "policy_version": 1},
    ]

    # Reader without rights:manage can inspect current state, but POST returns 403.
    reader_get = api.get(_rights_url(), headers={"Authorization": f"Bearer {rpc.reader_only_bearer}"})
    assert reader_get.status_code == 200
    assert reader_get.json()["recorded"]["policy_version"] == 1

    reader_post = api.post(
        _rights_url(),
        headers={"Authorization": f"Bearer {rpc.reader_only_bearer}"},
        json={
            "request_id": str(uuid4()),
            "expected_version": 1,
            "authorization_reference": "DPA-2026-02",
            "process": True,
            "export": False,
        },
    )
    assert reader_post.status_code == 403
    assert reader_post.json() == {"error": "permission_denied"}

    # Outsider GET is masked as 404; outsider POST returns identical generic 403.
    outsider_get = api.get(_rights_url(), headers={"Authorization": f"Bearer {rpc.outsider_bearer}"})
    assert outsider_get.status_code == 404
    assert outsider_get.json() == {"error": "not_found"}

    outsider_post = api.post(
        _rights_url(case_id=OTHER_CASE_ID),
        headers={"Authorization": f"Bearer {rpc.outsider_bearer}"},
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-OUTSIDER",
            "process": True,
            "export": False,
        },
    )
    assert outsider_post.status_code == 403
    assert outsider_post.json() == {"error": "permission_denied"}


def test_inconsistent_effective_and_recorded_projections_fail_closed_503() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}
    # Effective widens export=True above recorded export=False -> refused.
    rpc.override_by_endpoint["/rest/v1/rpc/caseproof_rights_current"] = (
        200,
        json.dumps(
            {
                "policy_status": "present",
                "policy_version": 1,
                "origin": "CLIENT_UPLOAD",
                "classification": "CLIENT_CONFIDENTIAL",
                "authorization_reference_present": True,
                "process": True,
                "indexForSearch": False,
                "useAcrossMatters": False,
                "export": True,
                "effective_parent_policy_versions": [],
            }
        ).encode(),
    )
    rpc.override_by_endpoint["/rest/v1/rpc/caseproof_rights_recorded"] = (
        200,
        json.dumps(
            {
                "policy_status": "present",
                "policy_version": 1,
                "origin": "CLIENT_UPLOAD",
                "classification": "CLIENT_CONFIDENTIAL",
                "authorization_reference_present": True,
                "process": True,
                "indexForSearch": False,
                "useAcrossMatters": False,
                "export": False,
                "recorded_by_user_id": "55555555-5555-4555-8555-555555555555",
                "recorded_at": "2026-12-20T07:40:00+00:00",
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503

    # Missing who-and-when metadata on recorded present projection -> refused 503.
    rpc.override_by_endpoint["/rest/v1/rpc/caseproof_rights_current"] = (
        200,
        json.dumps(
            {
                "policy_status": "present",
                "policy_version": 1,
                "origin": "CLIENT_UPLOAD",
                "classification": "CLIENT_CONFIDENTIAL",
                "authorization_reference_present": True,
                "process": True,
                "indexForSearch": False,
                "useAcrossMatters": False,
                "export": False,
                "effective_parent_policy_versions": [],
            }
        ).encode(),
    )
    rpc.override_by_endpoint["/rest/v1/rpc/caseproof_rights_recorded"] = (
        200,
        json.dumps(
            {
                "policy_status": "present",
                "policy_version": 1,
                "origin": "CLIENT_UPLOAD",
                "classification": "CLIENT_CONFIDENTIAL",
                "authorization_reference_present": True,
                "process": True,
                "indexForSearch": False,
                "useAcrossMatters": False,
                "export": False,
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503

    # Torn version between RPCs -> refused.
    rpc.override_by_endpoint["/rest/v1/rpc/caseproof_rights_current"] = (
        200,
        json.dumps(
            {
                "policy_status": "present",
                "policy_version": 2,
                "origin": "CLIENT_UPLOAD",
                "classification": "CLIENT_CONFIDENTIAL",
                "authorization_reference_present": True,
                "process": True,
                "indexForSearch": False,
                "useAcrossMatters": False,
                "export": False,
                "effective_parent_policy_versions": [],
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503


@pytest.mark.parametrize(
    "payload",
    [
        # process=True requires authorization_reference
        {"request_id": str(uuid4()), "expected_version": 0, "process": True, "export": False},
        # whitespace-only reference rejected
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "   ",
            "process": False,
            "export": False,
        },
        # control character rejected
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA\n2026",
            "process": True,
            "export": False,
        },
        # invalid origin rejected
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "origin": "PUBLIC",
            "authorization_reference": "DPA-1",
            "process": True,
            "export": False,
        },
        # extra unexpected field rejected
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-1",
            "process": True,
            "export": False,
            "tenant_id": "injected",
        },
    ],
)
def test_invalid_rights_commands_fail_closed_422(payload: dict[str, Any]) -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    res = api.post(_rights_url(), headers={"Authorization": f"Bearer {rpc.owner_bearer}"}, json=payload)
    assert res.status_code == 422
    assert rpc.seen_headers == []


def test_idempotency_header_mismatch_and_invalid_uuids_rejected() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}
    assert api.get(_rights_url(case_id="not-a-uuid"), headers=headers).status_code == 422
    assert api.get(_rights_url(ver_id="00000000-0000-0000-0000-000000000000"), headers=headers).status_code == 422

    res = api.post(
        _rights_url(),
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-2026",
            "process": True,
            "export": False,
        },
    )
    assert res.status_code == 422
    assert rpc.seen_headers == []


def test_upstream_malformed_or_unavailable_fails_closed_503() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}

    rpc.override_response = (200, b'{"policy_status":"unexpected"}')
    assert api.get(_rights_url(), headers=headers).status_code == 503

    rpc.override_response = (500, b"internal error")
    assert api.get(_rights_url(), headers=headers).status_code == 503

    rpc.override_response = (400, json.dumps({"code": "22023", "message": "invalid"}).encode())
    bad = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-2026",
            "process": True,
            "export": False,
        },
    )
    assert bad.status_code == 422

    # Unconfigured store fails closed with 503 (never falls back to allow).
    unconfigured = TestClient(create_litigation_development_app(), client=("127.0.0.1", 50000))
    assert unconfigured.get(_rights_url(), headers=headers).status_code == 503
