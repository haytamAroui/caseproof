"""Tests for signed source-version rights inspection and recording API (ADR 0036)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.source_rights_api import SignedSourceRightsStore

CASE_ID = "11111111-1111-4111-8111-111111111111"
DOC_ID = "22222222-2222-4222-8222-222222222222"
VER_ID = "33333333-3333-4333-8333-333333333333"
PARENT_VER_ID = "44444444-4444-4444-8444-444444444444"
ACTOR_ID = "55555555-5555-4555-8555-555555555555"
RECORDED_AT = "2026-12-20T07:40:00+00:00"
OTHER_CASE_ID = "99999999-9999-4999-8999-999999999999"
PUB_KEY = "sb_publishable_caseproof_dev_test_key"


def _rights_url(case_id: str = CASE_ID, doc_id: str = DOC_ID, ver_id: str = VER_ID) -> str:
    return f"/v2/matters/{case_id}/sources/{doc_id}/versions/{ver_id}/rights"


@dataclass
class _InMemoryRightsRpc:
    """Simulates atomic caseproof_rights_snapshot and caseproof_rights_manage."""

    owner_bearer: str = "owner-jwt-token"
    reader_only_bearer: str = "reader-only-jwt-token"
    outsider_bearer: str = "outsider-jwt-token"
    versions: dict[tuple[str, str, str], list[dict[str, Any]]] = field(default_factory=dict)
    requests: dict[tuple[str, str], tuple[str, str, str, str, int]] = field(default_factory=dict)
    parent_link: dict[tuple[str, str, str], tuple[str, str, str]] = field(default_factory=dict)
    seen_headers: list[dict[str, str]] = field(default_factory=list)
    override_response: tuple[int, bytes] | None = None
    override_by_endpoint: dict[str, tuple[int, bytes]] = field(default_factory=dict)
    post_write_bump: bool = False

    def _raw_projection(self, key: tuple[str, str, str]) -> dict[str, Any]:
        history = self.versions.get(key, [])
        if not history:
            return {"policy_status": "missing"}
        latest = history[-1]
        return {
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

    def _snapshot(self, key: tuple[str, str, str]) -> dict[str, Any]:
        recorded = self._raw_projection(key)
        if recorded["policy_status"] != "present":
            return {
                "recorded": {"policy_status": "missing"},
                "effective": {"policy_status": "missing"},
                "effective_parent_policy_versions": [],
                "effective_block_reason": "self_missing",
                "recorded_by_user_id": None,
                "recorded_at": None,
                "inherited_from_version_id": None,
            }
        latest = self.versions[key][-1]
        effective = dict(recorded)
        parents: list[dict[str, Any]] = []
        block_reason: str | None = None
        current_key = key
        while current_key in self.parent_link:
            parent_key = self.parent_link[current_key]
            parent_policy = self._raw_projection(parent_key)
            if parent_policy["policy_status"] != "present":
                effective = {"policy_status": "missing"}
                parents = []
                block_reason = "parent_missing"
                break
            if (
                parent_policy["origin"] != recorded["origin"]
                or parent_policy["classification"] != recorded["classification"]
            ):
                effective = {"policy_status": "missing"}
                parents = []
                block_reason = "parent_classification_mismatch"
                break
            for flag in (
                "process",
                "indexForSearch",
                "useAcrossMatters",
                "export",
                "authorization_reference_present",
            ):
                effective[flag] = bool(effective[flag]) and bool(parent_policy[flag])
            parents.append(
                {
                    "version_id": parent_key[2],
                    "policy_version": parent_policy["policy_version"],
                }
            )
            current_key = parent_key
        return {
            "recorded": recorded,
            "effective": effective,
            "effective_parent_policy_versions": parents,
            "effective_block_reason": block_reason,
            "recorded_by_user_id": latest["recorded_by_user_id"],
            "recorded_at": latest["recorded_at"],
            "inherited_from_version_id": latest.get("inherited_from_version_id"),
        }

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

        if endpoint == "/rest/v1/rpc/caseproof_rights_snapshot":
            if bearer == self.outsider_bearer or case_id != CASE_ID:
                return 403, json.dumps({"code": "42501", "message": "rights unavailable"}).encode()
            return 200, json.dumps(self._snapshot(key)).encode()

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
                    "recorded_by_user_id": ACTOR_ID,
                    "recorded_at": RECORDED_AT,
                    "inherited_from_version_id": None,
                    **pol,
                }
            )
            self.requests[(case_id, req_id)] = (doc_id, ver_id, digest, bearer, next_ver)
            if self.post_write_bump:
                history.append(
                    {
                        "policy_version": next_ver + 1,
                        "recorded_by_user_id": ACTOR_ID,
                        "recorded_at": "2026-12-20T07:41:00+00:00",
                        "inherited_from_version_id": None,
                        **{**pol, "export": False},
                    }
                )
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
        "effective_block_reason": "self_missing",
        "recorded_by_user_id": None,
        "recorded_at": None,
        "inherited_from_version_id": None,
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
    assert body["current"]["recorded_by_user_id"] == ACTOR_ID
    assert body["current"]["recorded_at"] == RECORDED_AT
    assert body["current"]["inherited_from_version_id"] is None
    assert body["current"]["effective_block_reason"] is None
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
    assert (
        api.post(
            _rights_url(),
            headers=headers,
            json={
                "request_id": str(uuid4()),
                "expected_version": 0,
                "authorization_reference": secret_ref,
                "process": True,
                "export": False,
            },
        ).status_code
        == 409
    )

    # Conflicting replay payload on same request_id fails closed with 409.
    assert (
        api.post(
            _rights_url(),
            headers=headers,
            json={
                "request_id": req1,
                "expected_version": 0,
                "authorization_reference": secret_ref,
                "process": True,
                "export": False,
            },
        ).status_code
        == 409
    )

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
    assert updated.json()["current"]["effective"]["indexForSearch"] is True
    assert all(h["apikey"] == PUB_KEY for h in rpc.seen_headers)
    assert all(h["Authorization"] == f"Bearer {rpc.owner_bearer}" for h in rpc.seen_headers)


def test_derived_version_separates_recorded_effective_and_inherited_trigger_rows() -> None:
    rpc = _InMemoryRightsRpc()
    rpc.parent_link[(CASE_ID, DOC_ID, VER_ID)] = (CASE_ID, DOC_ID, PARENT_VER_ID)
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}

    # Simulate auto-inherited trigger row v1 on child with parent missing.
    rpc.versions[(CASE_ID, DOC_ID, VER_ID)] = [
        {
            "policy_version": 1,
            "recorded_by_user_id": ACTOR_ID,
            "recorded_at": RECORDED_AT,
            "inherited_from_version_id": PARENT_VER_ID,
            "origin": "CLIENT_UPLOAD",
            "classification": "CLIENT_CONFIDENTIAL",
            "authorization_reference": "DPA-CHILD-1",
            "process": True,
            "export": True,
            "indexForSearch": True,
            "useAcrossMatters": False,
        }
    ]
    child_parent_missing = api.get(_rights_url(), headers=headers)
    assert child_parent_missing.status_code == 200
    body_pm = child_parent_missing.json()
    assert body_pm["inherited_from_version_id"] == PARENT_VER_ID
    assert body_pm["effective_block_reason"] == "parent_missing"
    assert body_pm["recorded"]["policy_version"] == 1
    assert body_pm["effective"]["policy_status"] == "missing"

    # Parent records export=false, process=true.
    assert (
        api.post(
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
        ).status_code
        == 200
    )
    view = api.get(_rights_url(), headers=headers).json()
    assert view["recorded"]["export"] is True
    assert view["effective"]["export"] is False
    assert view["effective_block_reason"] is None
    assert view["effective_parent_policy_versions"] == [
        {"version_id": PARENT_VER_ID, "policy_version": 1},
    ]

    # Updating child clears inherited_from_version_id and advances recorded version.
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
    c2 = child_v2.json()["current"]
    assert c2["inherited_from_version_id"] is None
    assert c2["recorded"]["export"] is True
    assert c2["effective"]["export"] is False


def test_superseded_receipt_returns_newer_current_version() -> None:
    rpc = _InMemoryRightsRpc(post_write_bump=True)
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}
    res = api.post(
        _rights_url(),
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA-RACE-1",
            "process": True,
            "export": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["policy_version"] == 1
    assert body["current"]["recorded"]["policy_version"] == 2
    assert body["current"]["recorded"]["export"] is False


def test_reader_without_rights_manage_can_read_but_cannot_mutate_and_outsider_is_masked() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)

    assert (
        api.post(
            _rights_url(),
            headers={"Authorization": f"Bearer {rpc.owner_bearer}"},
            json={
                "request_id": str(uuid4()),
                "expected_version": 0,
                "authorization_reference": "DPA-2026-01",
                "process": True,
                "export": True,
            },
        ).status_code
        == 200
    )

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


def test_inconsistent_snapshot_and_missing_audit_fields_fail_closed_503() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}
    base_present = {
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

    # Torn root read (recorded present, effective missing, block reason self_missing) -> 503.
    rpc.override_response = (
        200,
        json.dumps(
            {
                "recorded": base_present,
                "effective": {"policy_status": "missing"},
                "effective_parent_policy_versions": [],
                "effective_block_reason": "self_missing",
                "recorded_by_user_id": ACTOR_ID,
                "recorded_at": RECORDED_AT,
                "inherited_from_version_id": None,
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503

    # Effective widens export=True above recorded export=False -> 503.
    rpc.override_response = (
        200,
        json.dumps(
            {
                "recorded": base_present,
                "effective": {**base_present, "export": True},
                "effective_parent_policy_versions": [],
                "effective_block_reason": None,
                "recorded_by_user_id": ACTOR_ID,
                "recorded_at": RECORDED_AT,
                "inherited_from_version_id": None,
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503

    # Missing who-and-when metadata on recorded present row -> 503.
    rpc.override_response = (
        200,
        json.dumps(
            {
                "recorded": base_present,
                "effective": base_present,
                "effective_parent_policy_versions": [],
                "effective_block_reason": None,
                "recorded_by_user_id": None,
                "recorded_at": None,
                "inherited_from_version_id": None,
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503

    # Torn version between recorded and effective -> 503.
    rpc.override_response = (
        200,
        json.dumps(
            {
                "recorded": base_present,
                "effective": {**base_present, "policy_version": 2},
                "effective_parent_policy_versions": [],
                "effective_block_reason": None,
                "recorded_by_user_id": ACTOR_ID,
                "recorded_at": RECORDED_AT,
                "inherited_from_version_id": None,
            }
        ).encode(),
    )
    assert api.get(_rights_url(), headers=headers).status_code == 503


@pytest.mark.parametrize(
    "payload",
    [
        {"request_id": str(uuid4()), "expected_version": 0, "process": True, "export": False},
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "   ",
            "process": False,
            "export": False,
        },
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA\n2026",
            "process": True,
            "export": False,
        },
        # DEL / C1 control / bidi override / lone surrogate
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA\x7f2026",
            "process": True,
            "export": False,
        },
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA\u00852026",
            "process": True,
            "export": False,
        },
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "authorization_reference": "DPA\u202e2026",
            "process": True,
            "export": False,
        },
        {
            "request_id": str(uuid4()),
            "expected_version": 0,
            "origin": "PUBLIC",
            "authorization_reference": "DPA-1",
            "process": True,
            "export": False,
        },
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


def test_non_ascii_bearer_oversized_body_and_idempotency_mismatch_rejected() -> None:
    rpc = _InMemoryRightsRpc()
    store = SignedSourceRightsStore(PUB_KEY, transport=rpc)
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}

    # Lone UTF-16 surrogate sent as valid JSON escape sequence fails closed 422.
    raw_surrogate = (
        f'{{"request_id":"{uuid4()}","expected_version":0,'
        '"authorization_reference":"DPA\\ud8002026","process":true,"export":false}'
    ).encode("ascii")
    surrogate_res = api.post(
        _rights_url(),
        headers={**headers, "Content-Type": "application/json"},
        content=raw_surrogate,
    )
    assert surrogate_res.status_code == 422
    assert rpc.seen_headers == []

    # Non-ASCII bearer token fails closed with AUTHENTICATION_REQUIRED (never UnicodeEncodeError 500).
    with pytest.raises(AccessRejected) as exc_info:
        store.read_current(bearer="euro-€", case_id=CASE_ID, document_id=DOC_ID, version_id=VER_ID)
    assert exc_info.value.code == AccessFailure.AUTHENTICATION_REQUIRED
    assert rpc.seen_headers == []

    # Oversized POST body rejected 413 before parsing.
    oversized = api.post(
        _rights_url(),
        headers={**headers, "Content-Type": "application/json"},
        content=b'{"pad":"' + b"a" * 9000 + b'"}',
    )
    assert oversized.status_code == 413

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


def test_upstream_malformed_post_write_failure_or_unconfigured_fails_closed() -> None:
    rpc = _InMemoryRightsRpc()
    api = _client(rpc)
    headers = {"Authorization": f"Bearer {rpc.owner_bearer}"}

    rpc.override_response = (200, b'{"unexpected":true}')
    assert api.get(_rights_url(), headers=headers).status_code == 503

    rpc.override_response = (500, b"internal error")
    assert api.get(_rights_url(), headers=headers).status_code == 503

    # Write succeeds upstream, then snapshot read fails with 503 -> fails closed 503.
    rpc.override_response = None
    rpc.override_by_endpoint["/rest/v1/rpc/caseproof_rights_snapshot"] = (500, b"boom")
    res = api.post(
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
    assert res.status_code == 503

    rpc.override_by_endpoint.clear()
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

    unconfigured = TestClient(create_litigation_development_app(), client=("127.0.0.1", 50000))
    assert unconfigured.get(_rights_url(), headers=headers).status_code == 503
