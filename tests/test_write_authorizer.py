"""Comprehensive security & contract tests for apps/write_authorizer (PR #284).

Covers fail-closed startup configuration, strict RPC allowlisting, internal CIDR
enforcement, HMAC signing/rotation/tampering, timestamp skew, nonce replay
protection, fresh Auth identity & revoked/banned users, matter permissions,
document rights & policy-version drift, Storage readback integrity, manifest &
actor binding, idempotency vs conflict, zero-retry client, hash-chained audit
integrity, and SEC-07 canary redaction.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from application.data_rights import RightsPolicy
from apps.api.access_control import AccessRejected, IdentityServiceUnavailable, InvalidBearer, VerifiedSubject
from apps.api.signed_supabase_originals import PrivateStorageDenied, PrivateStorageIntegrityError
from apps.write_authorizer.audit import GENESIS_HASH, WriteAuditLogger, verify_audit_chain
from apps.write_authorizer.client import (
    DRAFT_ACTIVATE_PATH,
    EXPORT_RELEASE_PATH,
    RemoteWriteAuthorizerClient,
)
from apps.write_authorizer.server import create_write_authorizer_app
from apps.write_authorizer.signing import (
    HEADER_AUDIT_HASH,
    HEADER_BODY_SHA256,
    HEADER_NONCE,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    HEADER_USER_BEARER,
    NonceReplayCache,
    sign_write_request,
    validate_internal_authorizer_url,
    verify_write_signature,
)
from apps.write_authorizer.supabase_gateway import (
    ALLOWED_PRIVILEGED_RPCS,
    SupabaseWriteGateway,
    validate_service_key,
)

PILOT_REF = "abcdefghijklmnopqrst"
PILOT_BUCKET = "caseproof-originals-pilot"
PUB_KEY = "sb_publishable_pilot_synthetic_123456"
SVC_KEY = "sb_secret_" + "s" * 40
HMAC_SECRET = "w" * 40
OLD_HMAC_SECRET = "v" * 40
ALLOWED_IP = ("172.29.30.5", 50000)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _valid_env(**overrides: str) -> dict[str, str]:
    env = {
        "CASEPROOF_SUPABASE_PROFILE": "pilot",
        "CASEPROOF_SUPABASE_PROJECT_REF": PILOT_REF,
        "CASEPROOF_ORIGINALS_BUCKET": PILOT_BUCKET,
        "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": PUB_KEY,
        "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": SVC_KEY,
        "CASEPROOF_WRITE_AUTH_HMAC_SECRET": HMAC_SECRET,
        "CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS": "172.29.30.0/24",
        "ENFORCE_DOCUMENT_RIGHTS": "true",
        "CASEPROOF_LUNA_DEEP_REVIEW": "off",
    }
    env.update(overrides)
    return env


def _allow_policy(version: int = 1, *, export: bool = True, process: bool = True) -> RightsPolicy:
    return RightsPolicy(
        version=version,
        authorization_reference="recorded",
        permissions={
            "process": process,
            "indexForSearch": True,
            "useAcrossMatters": False,
            "export": export,
        },
        classification="CLIENT_CONFIDENTIAL",
        origin="CLIENT_UPLOAD",
    )


def _make_release_request(
    *,
    actor_id: str,
    case_id: str | None = None,
    release_id: str | None = None,
    policy_version: int = 1,
    doc_id: str | None = None,
    ver_id: str | None = None,
) -> dict[str, Any]:
    cid = case_id or str(uuid4())
    rid = release_id or str(uuid4())
    bid = ver_id or str(uuid4())
    did = doc_id or str(uuid4())
    snap = "a" * 64
    docx_bytes = b"PK\x03\x04synthetic-docx"
    json_bytes = b'{"report":"synthetic"}'
    md_bytes = b"# Synthetic report\n"
    raw_map = {"docx": docx_bytes, "json": json_bytes, "markdown": md_bytes}
    draft_sha = _sha(b"original-draft")
    sources = [{"role": "draft", "version_id": bid, "sha256": draft_sha}]
    rights_attestation = {
        "schema": "caseproof-export-rights-v1",
        "action": "export",
        "scope": "same_matter",
        "decision": "allow",
        "sources": [
            {
                "document_id": did,
                "version_id": bid,
                "original_sha256": draft_sha,
                "decision": "allow",
                "policy_version": policy_version,
            }
        ],
    }
    decisions = [
        {
            "reference_id": "ref-1",
            "decision": "CONFIRMED_QUALIFIED",
            "rationale": "CONFIDENTIAL_RATIONALE_CANARY_42",
            "reviewer_id": actor_id,
            "request_id": str(uuid4()),
            "timestamp": "2026-12-22T00:00:00+00:00",
            "reviewed_region_ids": [],
        }
    ]
    unsigned: dict[str, Any] = {
        "schema": "caseproof-reviewed-release-v1",
        "case_id": cid,
        "brief_id": bid,
        "release_id": rid,
        "snapshot_hash": snap,
        "bundle_signature": "b" * 64,
        "confirmation_id": str(uuid4()),
        "review_count": 1,
        "sources": sources,
        "rights_attestation": rights_attestation,
        "release_acknowledgement": {
            "schema": "caseproof-release-ack-v1",
            "intent": "AUTHORIZE_REVIEW_RECORD_RELEASE",
            "actor_id": actor_id,
            "actor_label": "lawyer.canary@firm.be",
            "actor_label_type": "confirmed_email",
            "release_id": rid,
            "snapshot_hash": snap,
            "release_type": "complete_review",
            "acknowledged_at": "2026-12-22T00:00:00+00:00",
            "notice": "notice",
        },
        "artifacts": {
            k: {"sha256": _sha(v), "byte_length": len(v)} for k, v in raw_map.items()
        },
    }
    manifest_sha = _sha(_canonical(unsigned).encode("utf-8"))
    manifest = {**unsigned, "manifest_sha256": manifest_sha, "server_receipt": "c" * 64}
    return {
        "case_id": cid,
        "release_id": rid,
        "manifest": manifest,
        "human_decisions": decisions,
        "contents": {k: base64.b64encode(v).decode("ascii") for k, v in raw_map.items()},
    }


def _rehash_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    unsigned = {k: v for k, v in manifest.items() if k not in ("server_receipt", "manifest_sha256")}
    return {
        **unsigned,
        "manifest_sha256": _sha(_canonical(unsigned).encode("utf-8")),
        "server_receipt": manifest["server_receipt"],
    }


class FakeGateway:
    def __init__(self, *, actor_id: str) -> None:
        self.actor_id = actor_id
        self.verify_error: Exception | None = None
        self.verify_calls = 0
        self.user_rpc_calls: list[tuple[str, dict[str, Any]]] = []
        self.privileged_calls: list[tuple[str, dict[str, Any]]] = []
        self.storage_calls = 0
        self.storage_error: Exception | None = None
        self.rights_policy: RightsPolicy | None = _allow_policy(1)
        self.rights_error: Exception | None = None
        self.reservation_response: tuple[int, dict[str, Any]] = (200, {"state": "absent"})
        self.authorize_response: tuple[int, dict[str, Any]] = (200, {"authorized": True})
        self.status_response: tuple[int, dict[str, Any]] = (200, {"state": "absent"})
        self.privileged_response: tuple[int, dict[str, Any]] = (200, {"state": "active", "replayed": False})
        self.privileged_exception: Exception | None = None

    def verify_user(self, bearer: str) -> VerifiedSubject:
        self.verify_calls += 1
        if self.verify_error is not None:
            raise self.verify_error
        now = datetime.now(UTC)
        return VerifiedSubject(
            subject_id=self.actor_id,
            issuer=f"https://{PILOT_REF}.supabase.co/auth/v1",
            audience="authenticated",
            verified_at=now,
            expires_at=now + timedelta(minutes=30),
            human_authenticated=False,
        )

    def call_user_rpc(
        self,
        rpc_name: str,
        bearer: str,
        payload: dict[str, Any],
        *,
        max_response: int = 65_536,
        timeout: float = 20.0,
    ) -> tuple[int, bytes]:
        self.user_rpc_calls.append((rpc_name, payload))
        if rpc_name == "caseproof_dossier_draft_reserve":
            code, body = self.reservation_response
            return code, _canonical(body).encode("utf-8")
        if rpc_name == "caseproof_dossier_export_release":
            action = payload.get("p_action")
            code, body = self.authorize_response if action == "authorize" else self.status_response
            return code, _canonical(body).encode("utf-8")
        raise AssertionError(f"unexpected user rpc: {rpc_name}")

    def read_rights_policy(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> RightsPolicy | None:
        if self.rights_error is not None:
            raise self.rights_error
        return self.rights_policy

    def read_rights_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[tuple[str, str]],
    ) -> tuple[RightsPolicy | None, ...]:
        return tuple(self.read_rights_policy(bearer=bearer, case_id=case_id, document_id=document, version_id=version)
                     for document, version in sources)

    def verify_storage_readback(
        self,
        *,
        bearer: str,
        org_id: str,
        case_id: str,
        document_id: str,
        version_id: str,
        expected_sha256: str,
        expected_byte_length: int,
    ) -> None:
        self.storage_calls += 1
        if self.storage_error is not None:
            raise self.storage_error

    def call_privileged_rpc(
        self,
        rpc_name: str,
        payload: dict[str, Any],
        *,
        max_response: int = 16_000_000,
        timeout: float = 60.0,
    ) -> tuple[int, bytes]:
        assert rpc_name in ALLOWED_PRIVILEGED_RPCS
        self.privileged_calls.append((rpc_name, payload))
        if self.privileged_exception is not None:
            raise self.privileged_exception
        code, body = self.privileged_response
        return code, _canonical(body).encode("utf-8")


class _ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def _make_client_and_audit(
    tmp_path: Path,
    *,
    actor_id: str | None = None,
    env_overrides: dict[str, str] | None = None,
    now_epoch: float | None = None,
) -> tuple[TestClient, FakeGateway, Path, _ListHandler]:
    aid = actor_id or str(uuid4())
    gateway = FakeGateway(actor_id=aid)
    audit_file = tmp_path / "audit.jsonl"
    logger = logging.getLogger(f"test.write_auth.{uuid4().hex}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = _ListHandler()
    logger.addHandler(handler)
    audit = WriteAuditLogger(log_path=audit_file, logger=logger)
    env = _valid_env(**(env_overrides or {}))
    app = create_write_authorizer_app(
        env,
        gateway=gateway,
        audit_logger=audit,
        clock=(lambda: now_epoch) if now_epoch is not None else None,
    )
    return TestClient(app, client=ALLOWED_IP), gateway, audit_file, handler


def _signed_post(
    client: TestClient,
    path: str,
    payload: Mapping[str, Any],
    *,
    bearer: str = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.sig",
    secret: str = HMAC_SECRET,
    timestamp: int | None = None,
    nonce: str | None = None,
) -> Any:
    raw = _canonical(payload).encode("utf-8")
    headers = sign_write_request(
        secret=secret,
        method="POST",
        path=path,
        body=raw,
        user_bearer=bearer,
        timestamp=timestamp,
        nonce=nonce,
    )
    headers["Content-Type"] = "application/json"
    return client.post(path, content=raw, headers=headers)


def _draft_payload(gateway: FakeGateway, *, case_id: str | None = None, request_id: str | None = None) -> dict[str, Any]:
    cid = case_id or str(uuid4())
    rid = request_id or str(uuid4())
    cmd_sha = "1" * 64
    orig_sha = "2" * 64
    size = 1234
    gateway.reservation_response = (
        200,
        {
            "state": "reserved",
            "actor_id": gateway.actor_id,
            "org_id": str(uuid4()),
            "case_id": cid,
            "request_id": rid,
            "document_id": str(uuid4()),
            "parent_version_id": str(uuid4()),
            "version_id": str(uuid4()),
            "command_sha256": cmd_sha,
            "original_sha256": orig_sha,
            "byte_length": size,
        },
    )
    return {
        "case_id": cid,
        "request_id": rid,
        "command_sha256": cmd_sha,
        "original_sha256": orig_sha,
        "byte_length": size,
    }


def _read_audit(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.mark.parametrize(
    "override,match",
    [
        ({"CASEPROOF_SUPABASE_PROFILE": "development"}, "Development target is pinned"),
        (
            {
                "CASEPROOF_SUPABASE_PROFILE": "development",
                "CASEPROOF_SUPABASE_PROJECT_REF": "ldwmocpxwskvhoojndrd",
                "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-dev",
            },
            "development profile",
        ),
        ({"CASEPROOF_DEV_AUTH_ADMIN_KEY": "sb_secret_dev"}, "CASEPROOF_DEV_AUTH_ADMIN_KEY"),
        ({"REQUESTY_API_KEY": "rq-never"}, "REQUESTY_API_KEY"),
        ({"OPENAI_API_KEY": "sk-never"}, "OPENAI_API_KEY"),
        ({"ANTHROPIC_API_KEY": "sk-never"}, "ANTHROPIC_API_KEY"),
        ({"CASEPROOF_LUNA_DEEP_REVIEW": "signed-local-v1"}, "AI deep review"),
        ({"ENFORCE_DOCUMENT_RIGHTS": "false"}, "ENFORCE_DOCUMENT_RIGHTS"),
        ({"CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS": ""}, "CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS"),
        ({"CASEPROOF_WRITE_AUTH_HMAC_SECRET": "short"}, "CASEPROOF_WRITE_AUTH_HMAC_SECRET"),
        ({"CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": PUB_KEY}, "Publishable key"),
        ({"CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": HMAC_SECRET}, "must differ"),
    ],
)
def test_startup_fails_closed_on_unsafe_config(override: dict[str, str], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        create_write_authorizer_app(_valid_env(**override))


def test_validate_service_key_and_gateway_allowlist() -> None:
    assert validate_service_key(SVC_KEY) == SVC_KEY
    service_jwt = (
        "eyJhbGciOiJIUzI1NiJ9."
        + base64.urlsafe_b64encode(b'{"role":"service_role"}').decode().rstrip("=")
        + ".sig1234567890"
    )
    assert validate_service_key(service_jwt) == service_jwt
    anon_jwt = (
        "eyJhbGciOiJIUzI1NiJ9."
        + base64.urlsafe_b64encode(b'{"role":"anon"}').decode().rstrip("=")
        + ".sig1234567890"
    )
    with pytest.raises(ValueError, match="service_role"):
        validate_service_key(anon_jwt)
    with pytest.raises(ValueError, match="Publishable"):
        validate_service_key(PUB_KEY)

    gw = SupabaseWriteGateway(PILOT_REF, PILOT_BUCKET, PUB_KEY, SVC_KEY)
    with pytest.raises(ValueError, match="not allowlisted"):
        gw.call_privileged_rpc("caseproof_dev_fixture_cleanup", {})
    with pytest.raises(ValueError, match="not allowlisted"):
        gw.call_privileged_rpc("caseproof_dossier_document_edit_activate", {})
    with pytest.raises(ValueError, match="p_action='release'"):
        gw.call_privileged_rpc(
            "caseproof_dossier_export_release",
            {"p_case": str(uuid4()), "p_action": "list", "p_export": None, "p_data": {}, "p_actor": str(uuid4())},
        )
    with pytest.raises(ValueError, match="Unexpected parameters"):
        gw.call_privileged_rpc("caseproof_dossier_draft_activate", {"extra": True})
    with pytest.raises(ValueError, match="not allowlisted"):
        gw.call_user_rpc("caseproof_dossier_draft_activate", "tok", {})


@pytest.mark.parametrize("bad_url", ["https://example.com", "ftp://write-authorizer", "http://user:pw@write-authorizer:8002", "http://write-authorizer:8002/path"])
def test_internal_authorizer_url_validation(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_internal_authorizer_url(bad_url)


def test_draft_activate_happy_path_replay_and_conflicts(tmp_path: Path) -> None:
    client, gw, audit_file, _ = _make_client_and_audit(tmp_path)
    assert client.get("/healthz").json() == {
        "status": "ok",
        "profile": "pilot",
        "allowed_rpcs": sorted(ALLOWED_PRIVILEGED_RPCS),
        "ai_enabled": False,
    }
    payload = _draft_payload(gw)
    resp = _signed_post(client, DRAFT_ACTIVATE_PATH, payload)
    assert resp.status_code == 200
    assert resp.headers[HEADER_AUDIT_HASH]
    assert gw.verify_calls == 1
    assert gw.storage_calls == 1
    assert gw.privileged_calls == [
        (
            "caseproof_dossier_draft_activate",
            {
                "p_actor": gw.actor_id,
                "p_case": payload["case_id"],
                "p_request": payload["request_id"],
                "p_sha256": payload["original_sha256"],
                "p_length": payload["byte_length"],
            },
        )
    ]

    # Exact replay with a fresh wire nonce succeeds and records idempotent_replay=True.
    gw.privileged_response = (200, {"state": "active", "replayed": True})
    replay = _signed_post(client, DRAFT_ACTIVATE_PATH, payload)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True

    # Conflicting payload on the same request_id fails 409 before hitting privileged RPC.
    conflict_payload = {**payload, "byte_length": 9999}
    conflict = _signed_post(client, DRAFT_ACTIVATE_PATH, conflict_payload)
    assert conflict.status_code == 409
    assert len(gw.privileged_calls) == 2

    # Once matter reviewer grant is revoked, the same conflicting retry MUST return 403 (not 409).
    saved_reservation = gw.reservation_response
    gw.reservation_response = (403, {"message": "unavailable"})
    revoked_conflict = _signed_post(client, DRAFT_ACTIVATE_PATH, conflict_payload)
    assert revoked_conflict.status_code == 403
    assert len(gw.privileged_calls) == 2
    gw.reservation_response = saved_reservation

    # Once document processing rights are revoked, the same conflicting retry MUST return 403 (not 409).
    gw.rights_policy = _allow_policy(1, process=False)
    rights_revoked_conflict = _signed_post(client, DRAFT_ACTIVATE_PATH, conflict_payload)
    assert rights_revoked_conflict.status_code == 403
    assert len(gw.privileged_calls) == 2
    gw.rights_policy = _allow_policy(1)

    records = _read_audit(audit_file)
    verify_audit_chain(records)
    assert records[0]["decision"] == "allow"
    assert records[0]["idempotent_replay"] is False
    assert records[1]["decision"] == "allow"
    assert records[1]["idempotent_replay"] is True
    assert records[2]["decision"] == "conflict"
    assert records[3]["decision"] == "deny"
    assert records[3]["reason"] == "matter_permission_denied"
    assert records[4]["decision"] == "deny"
    assert records[4]["reason"] == "document_rights_denied"


def test_draft_activate_stale_parent_and_storage_and_rights_denials(tmp_path: Path) -> None:
    client, gw, audit_file, _ = _make_client_and_audit(tmp_path)
    payload = _draft_payload(gw)

    # Storage readback denied -> 403, zero privileged calls.
    gw.storage_error = PrivateStorageDenied("denied")
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload).status_code == 403
    assert gw.privileged_calls == []

    # Storage digest mismatch -> 409, zero privileged calls.
    gw.storage_error = PrivateStorageIntegrityError("mismatch")
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload).status_code == 409
    assert gw.privileged_calls == []
    gw.storage_error = None

    # Document rights denied -> 403, zero privileged calls.
    gw.rights_policy = _allow_policy(1, process=False)
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload).status_code == 403
    assert gw.privileged_calls == []
    gw.rights_policy = _allow_policy(1)

    # Reservation actor mismatch -> 403, zero privileged calls.
    gw.reservation_response[1]["actor_id"] = str(uuid4())
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload).status_code == 403
    assert gw.privileged_calls == []
    gw.reservation_response[1]["actor_id"] = gw.actor_id

    # Stale parent SQL conflict maps to 412.
    gw.privileged_response = (409, {"code": "23505", "message": "stale parent"})
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload).status_code == 412

    verify_audit_chain(_read_audit(audit_file))


def test_export_release_happy_path_replay_and_all_denials(tmp_path: Path) -> None:
    client, gw, audit_file, _ = _make_client_and_audit(tmp_path)
    req = _make_release_request(actor_id=gw.actor_id, policy_version=2)
    gw.rights_policy = _allow_policy(2)
    gw.privileged_response = (200, {"state": "released", "manifest": req["manifest"]})

    # Authorized release succeeds.
    resp = _signed_post(client, EXPORT_RELEASE_PATH, req)
    assert resp.status_code == 200
    assert len(gw.privileged_calls) == 1
    assert gw.privileged_calls[0][0] == "caseproof_dossier_export_release"
    assert gw.privileged_calls[0][1]["p_action"] == "release"
    assert gw.privileged_calls[0][1]["p_actor"] == gw.actor_id

    # Idempotent replay reconciled via status RPC without a second privileged write.
    gw.status_response = (200, {"state": "released", "manifest": req["manifest"]})
    replay = _signed_post(client, EXPORT_RELEASE_PATH, req)
    assert replay.status_code == 200
    assert len(gw.privileged_calls) == 1

    # New release ID with policy version drift (2 -> 3) fails 409 before privileged write.
    req_drift = _make_release_request(actor_id=gw.actor_id, policy_version=2)
    gw.status_response = (200, {"state": "absent"})
    gw.rights_policy = _allow_policy(3)
    assert _signed_post(client, EXPORT_RELEASE_PATH, req_drift).status_code == 409
    assert len(gw.privileged_calls) == 1

    # Export rights denied -> 403.
    gw.rights_policy = _allow_policy(2, export=False)
    assert _signed_post(client, EXPORT_RELEASE_PATH, req_drift).status_code == 403
    gw.rights_policy = _allow_policy(2)

    # Matter export permission revoked -> 403 (even on an already-released ID with conflicting payload).
    gw.authorize_response = (403, {"message": "release unavailable"})
    assert _signed_post(client, EXPORT_RELEASE_PATH, req_drift).status_code == 403
    revoked_conflict = {**req, "human_decisions": [{"probe": 0}]}
    assert _signed_post(client, EXPORT_RELEASE_PATH, revoked_conflict).status_code == 403
    gw.authorize_response = (200, {"authorized": True})

    # Forged acknowledgement actor_id -> 422.
    forged_actor = _make_release_request(actor_id=str(uuid4()), policy_version=2)
    assert _signed_post(client, EXPORT_RELEASE_PATH, forged_actor).status_code == 422

    # Tampered manifest -> 422.
    tampered = _make_release_request(actor_id=gw.actor_id, policy_version=2)
    tampered["manifest"]["review_count"] = 99
    assert _signed_post(client, EXPORT_RELEASE_PATH, tampered).status_code == 422

    # Tampered artifact bytes -> 422.
    bad_bytes = _make_release_request(actor_id=gw.actor_id, policy_version=2)
    bad_bytes["contents"]["docx"] = base64.b64encode(b"tampered").decode("ascii")
    assert _signed_post(client, EXPORT_RELEASE_PATH, bad_bytes).status_code == 422

    # Extra forbidden fields (p_actor / p_action) -> 422.
    with_actor = {**req_drift, "p_actor": str(uuid4())}
    assert _signed_post(client, EXPORT_RELEASE_PATH, with_actor).status_code == 422

    assert len(gw.privileged_calls) == 1
    records = _read_audit(audit_file)
    verify_audit_chain(records)
    assert any(r["idempotent_replay"] is True for r in records)
    assert any(r["reason"] == "export_rights_version_drift" for r in records)
    assert any(r["reason"] == "actor_binding_mismatch" for r in records)


def test_packaged_full_release_uses_one_pinned_signed_rights_snapshot(monkeypatch, tmp_path: Path) -> None:
    client, gateway, audit_file, _ = _make_client_and_audit(tmp_path)
    wire = SupabaseWriteGateway(PILOT_REF, PILOT_BUCKET, PUB_KEY, SVC_KEY)
    request = _make_release_request(actor_id=gateway.actor_id)
    attestation = request["manifest"]["rights_attestation"]["sources"]
    for i in range(51):
        document, version, digest = str(uuid4()), str(uuid4()), _sha(str(i).encode())
        request["manifest"]["sources"].append({
            "role": "inventory" if i == 0 else "exhibit", "version_id": version, "sha256": digest,
        })
        attestation.append({"document_id": document, "version_id": version, "original_sha256": digest,
                            "decision": "allow", "policy_version": 1})
    request["manifest"] = _rehash_manifest(request["manifest"])
    expected = [{"document_id": row["document_id"], "version_id": row["version_id"]} for row in attestation]
    policy = {"policy_status": "present", "policy_version": 1, "origin": "CLIENT_UPLOAD",
              "classification": "CLIENT_CONFIDENTIAL", "authorization_reference_present": True,
              "process": True, "indexForSearch": True, "useAcrossMatters": False, "export": True}
    calls = []
    outcome = ["allow"]

    class SignedConnection:
        def __init__(self, host, timeout):
            assert host == f"{PILOT_REF}.supabase.co" and timeout == 5

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/rest/v1/rpc/caseproof_rights_bundle_snapshot"
            assert headers["apikey"] == PUB_KEY and headers["Authorization"].startswith("Bearer ")
            assert SVC_KEY not in str(headers) and headers["Cache-Control"] == "no-store"
            assert headers["Authorization"] == "Bearer synthetic-user-bearer"
            assert json.loads(body) == {"p_case": request["case_id"], "p_sources": expected}
            calls.append(path)
            rows = [{**identity, "policy": dict(policy)} for identity in expected]
            self.status = 200
            if outcome[0] == "deny":
                rows[-1]["policy"]["export"] = False
            elif outcome[0] == "drift":
                rows[-1]["policy"]["policy_version"] = 2
            elif outcome[0] == "incomplete":
                rows.pop()
            elif outcome[0] == "offline":
                self.status = 503
            self.raw = _canonical({"case_id": request["case_id"], "sources": rows}).encode()

        def getresponse(self):
            return self

        def read(self, size):
            assert size == 32769
            return self.raw[:size]

        def close(self):
            pass

    def forbidden_single(**_kwargs):
        pytest.fail("Bundled release fell back to individual signed policies")

    monkeypatch.setattr(http.client, "HTTPSConnection", SignedConnection)
    monkeypatch.setattr(gateway, "read_rights_bundle", wire.read_rights_bundle)
    monkeypatch.setattr(gateway, "read_rights_policy", forbidden_single)
    gateway.privileged_response = (200, {"state": "released", "manifest": request["manifest"]})

    # The read-only RPC may never be dispatched with the service credential.
    with pytest.raises(ValueError, match="not allowlisted"):
        wire.call_privileged_rpc("caseproof_rights_bundle_snapshot", {})
    for name, status in (("allow", 200), ("deny", 403), ("drift", 409), ("incomplete", 503), ("offline", 503)):
        outcome[0] = name
        before = len(calls)
        result = _signed_post(client, EXPORT_RELEASE_PATH, request, bearer="synthetic-user-bearer")
        assert result.status_code == status, result.text
        assert len(calls) == before + 1 and len(gateway.privileged_calls) == 1
    verify_audit_chain(_read_audit(audit_file))


def test_network_guard_signing_rotation_skew_replay_and_unknown_routes(tmp_path: Path) -> None:
    fixed_now = 1_800_000_000.0
    client, gw, audit_file, _ = _make_client_and_audit(
        tmp_path,
        env_overrides={"CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS": OLD_HMAC_SECRET},
        now_epoch=fixed_now,
    )
    payload = _draft_payload(gw)

    # Disallowed client IP rejected 403.
    untrusted_app = create_write_authorizer_app(
        _valid_env(), gateway=gw, audit_logger=WriteAuditLogger(log_path=tmp_path / "net.jsonl")
    )
    untrusted = TestClient(untrusted_app, client=("203.0.113.9", 40000))
    assert untrusted.post(DRAFT_ACTIVATE_PATH, json=payload).status_code == 403

    # Unknown route rejected 404 and audited.
    assert client.post("/v1/writes/caseproof_dev_fixture_cleanup", json={}).status_code == 404

    # Invalid HMAC rejected 401 before Auth lookup.
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload, secret="z" * 40, timestamp=int(fixed_now)).status_code == 401
    assert gw.verify_calls == 0

    # Stale timestamp outside ±30s rejected 401.
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload, timestamp=int(fixed_now) - 60).status_code == 401
    assert gw.verify_calls == 0

    # Rotated previous secret is accepted with valid timestamp & fresh nonce.
    fixed_nonce = "ab" * 16
    ok = _signed_post(
        client, DRAFT_ACTIVATE_PATH, payload, secret=OLD_HMAC_SECRET, timestamp=int(fixed_now), nonce=fixed_nonce
    )
    assert ok.status_code == 200
    assert gw.verify_calls == 1

    # Exact wire nonce replay rejected 409 before Auth lookup.
    replay = _signed_post(
        client, DRAFT_ACTIVATE_PATH, payload, secret=OLD_HMAC_SECRET, timestamp=int(fixed_now), nonce=fixed_nonce
    )
    assert replay.status_code == 409
    assert gw.verify_calls == 1

    # Revoked bearer rejected 401; Auth outage rejected 503.
    gw.verify_error = InvalidBearer("revoked")
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload, timestamp=int(fixed_now)).status_code == 401
    gw.verify_error = IdentityServiceUnavailable("down")
    assert _signed_post(client, DRAFT_ACTIVATE_PATH, payload, timestamp=int(fixed_now)).status_code == 503

    # Bearer tampering invalidates signature.
    raw = _canonical(payload).encode("utf-8")
    hdrs = sign_write_request(
        secret=HMAC_SECRET, method="POST", path=DRAFT_ACTIVATE_PATH, body=raw,
        user_bearer="token-a", timestamp=int(fixed_now),
    )
    hdrs[HEADER_USER_BEARER] = "token-b"
    hdrs["Content-Type"] = "application/json"
    assert client.post(DRAFT_ACTIVATE_PATH, content=raw, headers=hdrs).status_code == 401

    verify_audit_chain(_read_audit(audit_file))


def test_nonce_cache_exhaustion_fails_closed() -> None:
    cache = NonceReplayCache(ttl_seconds=60.0, max_size=2, monotonic_clock=lambda: 100.0)
    assert cache.check_and_record("0" * 32) == (True, "ok")
    assert cache.check_and_record("1" * 32) == (True, "ok")
    assert cache.check_and_record("0" * 32) == (False, "nonce_replayed")
    assert cache.check_and_record("2" * 32) == (False, "replay_cache_exhausted")


def test_verify_write_signature_rejects_body_tamper() -> None:
    headers = sign_write_request(
        secret=HMAC_SECRET, method="POST", path=DRAFT_ACTIVATE_PATH, body=b'{"a":1}',
        user_bearer="jwt-val", timestamp=1_800_000_000,
    )
    assert headers[HEADER_BODY_SHA256] == _sha(b'{"a":1}')
    assert headers[HEADER_TIMESTAMP] == "1800000000"
    assert len(headers[HEADER_NONCE]) == 32
    assert len(headers[HEADER_SIGNATURE]) == 64
    ok, reason, _, _ = verify_write_signature(
        secrets_to_try=(HMAC_SECRET,), method="POST", path=DRAFT_ACTIVATE_PATH,
        body=b'{"a":2}', headers=headers, now_epoch=1_800_000_000.0,
    )
    assert ok is False and reason == "body_sha256_mismatch"


def test_audit_chain_detects_tampering(tmp_path: Path) -> None:
    audit_file = tmp_path / "chain.jsonl"
    audit = WriteAuditLogger(log_path=audit_file)
    audit.emit(operation="draft_activate", rpc_name="caseproof_dossier_draft_activate", decision="allow", reason="ok", http_status=200)
    audit.emit(operation="export_release", rpc_name="caseproof_dossier_export_release", decision="deny", reason="denied", http_status=403)
    records = _read_audit(audit_file)
    assert records[0]["prev_hash"] == GENESIS_HASH
    verify_audit_chain(records)

    tampered = [dict(r) for r in records]
    tampered[0]["reason"] = "forged"
    with pytest.raises(ValueError, match="entry_hash"):
        verify_audit_chain(tampered)

    dropped = [records[1]]
    with pytest.raises(ValueError, match="out-of-order seq"):
        verify_audit_chain(dropped)

    relinked = [dict(r) for r in records]
    relinked[1]["prev_hash"] = "f" * 64
    with pytest.raises(ValueError, match="linkage"):
        verify_audit_chain(relinked)


def test_remote_client_does_not_retry_on_network_failure() -> None:
    calls = 0

    class BrokenConn:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def request(self, *_args: Any, **_kwargs: Any) -> None:
            nonlocal calls
            calls += 1
            raise OSError("network dropped")

        def close(self) -> None:
            pass

    client = RemoteWriteAuthorizerClient("http://write-authorizer:8002", HMAC_SECRET)
    with patch("apps.write_authorizer.client.http.client.HTTPConnection", BrokenConn):
        with pytest.raises(AccessRejected):
            client.draft_activate(
                bearer="tok",
                case_id=str(uuid4()),
                request_id=str(uuid4()),
                command_sha256="1" * 64,
                original_sha256="2" * 64,
                byte_length=10,
            )
    assert calls == 1


def test_remote_client_maps_409_and_412_and_audit_contains_no_canaries(tmp_path: Path) -> None:
    canary_jwt = "eyJhbGciOiJIUzI1NiJ9.CANARY_WRITE_AUTH_JWT_9988.sig"
    client, gw, audit_file, handler = _make_client_and_audit(tmp_path)
    req = _make_release_request(actor_id=gw.actor_id, policy_version=1)
    gw.privileged_response = (200, {"state": "released", "manifest": req["manifest"]})
    assert _signed_post(client, EXPORT_RELEASE_PATH, req, bearer=canary_jwt).status_code == 200

    all_output = audit_file.read_text(encoding="utf-8") + "\n" + "\n".join(handler.lines)
    for forbidden in (
        canary_jwt,
        SVC_KEY,
        HMAC_SECRET,
        "lawyer.canary@firm.be",
        "CONFIDENTIAL_RATIONALE_CANARY_42",
    ):
        assert forbidden not in all_output

    class StatusConn:
        def __init__(self, status: int) -> None:
            self._status = status

        def request(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def getresponse(self) -> Any:
            return type("R", (), {"status": self._status, "read": lambda _s, _n: b'{"error":"x"}'})()

        def close(self) -> None:
            pass

    remote = RemoteWriteAuthorizerClient("http://write-authorizer:8002", HMAC_SECRET)
    with patch("apps.write_authorizer.client.http.client.HTTPConnection", return_value=StatusConn(412)):
        with pytest.raises(HTTPException) as exc:
            remote.draft_activate(
                bearer="tok", case_id=str(uuid4()), request_id=str(uuid4()),
                command_sha256="1" * 64, original_sha256="2" * 64, byte_length=10,
            )
    assert exc.value.status_code == 412

    with patch("apps.write_authorizer.client.http.client.HTTPConnection", return_value=StatusConn(409)):
        with pytest.raises(HTTPException) as exc2:
            remote.draft_activate(
                bearer="tok", case_id=str(uuid4()), request_id=str(uuid4()),
                command_sha256="1" * 64, original_sha256="2" * 64, byte_length=10,
            )
    assert exc2.value.status_code == 409

    # Ensure manifest helper can rehash without affecting tests (unused sanity guard).
    rehashed = _rehash_manifest(req["manifest"])
    assert rehashed["manifest_sha256"] == req["manifest"]["manifest_sha256"]
    assert isinstance(http.client.HTTPConnection, type)
