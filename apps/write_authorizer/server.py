"""Dedicated internal HTTP service enforcing pilot write authorization (PR #284).

Holds the Supabase service-role credential outside the API container. Verifies
request HMAC + timestamp + nonce replay cache, fresh Supabase Auth identity,
fresh matter permissions, fresh document rights, Storage readback / manifest
integrity, and idempotency before invoking a purpose-specific allowlisted RPC:
- ``caseproof_reviewed_edition_commit`` (new review snapshot only)
- ``caseproof_dossier_draft_activate``
- ``caseproof_dossier_export_release`` (``p_action == "release"`` only)

Refuses development profile, dev-only variables, AI keys/flags, and missing
network allowlists. AI remains strictly disabled.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import http.client
import json
import os
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from application.data_rights import Action, RightsPolicy
from apps.api.access_control import (
    AccessFailure,
    AccessRejected,
    IdentityServiceUnavailable,
    InvalidBearer,
    VerifiedSubject,
)
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.dossier_draft_revisions import stale_snapshot_conflict
from apps.api.export_rights_manifest import attest_export_rights, validate_export_rights
from apps.api.log_redaction import install_log_redaction
from apps.api.signed_supabase_originals import (
    PrivateStorageDenied,
    PrivateStorageFailure,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
)
from apps.api.supabase_config import resolve_target
from apps.write_authorizer.audit import WriteAuditLogger
from apps.write_authorizer.signing import (
    HEADER_AUDIT_HASH,
    HEADER_USER_BEARER,
    HEX64_RE,
    NonceReplayCache,
    OperationIdempotencyTracker,
    validate_shared_hmac_secret,
    verify_write_signature,
)
from apps.write_authorizer.supabase_gateway import (
    ALLOWED_PRIVILEGED_RPCS,
    SupabaseWriteGateway,
)

DRAFT_ACTIVATE_PATH = "/v1/writes/draft-activate"
EXPORT_RELEASE_PATH = "/v1/writes/export-release"
MAX_DRAFT_ACTIVATE_BODY_BYTES = 16_384
MAX_EXPORT_RELEASE_BODY_BYTES = 16_500_000
MAX_DOCX_BYTES = 5_242_880
MAX_TEXT_ARTIFACT_BYTES = 2_000_000
_REQUIRED_FORMATS = frozenset({"json", "markdown", "docx"})

_FORBIDDEN_ENV_VARS = (
    "CASEPROOF_DEV_AUTH_ADMIN_KEY",
    "CASEPROOF_DEV_PUBLISHABLE_KEY",
    "CASEPROOF_LUNA_NATIVE_CONSENT_DEV",
    "CASEPROOF_PHASE3_LIVE",
    "REQUESTY_API_KEY",
    "CASEPROOF_REQUESTY_EU_KEY",
    "CASEPROOF_LUNA_LEDGER_FERNET_KEY",
    "CASEPROOF_LUNA_LEDGER_PATH",
    "CASEPROOF_LUNA_POSTGRES_DSN",
    "CASEPROOF_AI_DATA_CLASSIFICATION",
    "CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE",
    "CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
)


def _canonical_uuid_str(value: str) -> str:
    try:
        parsed = UUID(value)
    except (TypeError, ValueError, AttributeError):
        raise ValueError("must be a canonical UUID") from None
    if str(parsed) != value or parsed.int == 0:
        raise ValueError("must be a canonical UUID")
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DraftActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_id: str
    request_id: str
    command_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_length: int = Field(ge=1, le=MAX_DOCX_BYTES)

    @field_validator("case_id", "request_id")
    @classmethod
    def check_uuid(cls, value: str) -> str:
        return _canonical_uuid_str(value)


class ReviewedEditionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_id: str
    brief_id: str
    request_id: str
    parent_snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    serialized: str = Field(min_length=1, max_length=7_500_000)

    @field_validator("case_id", "brief_id", "request_id")
    @classmethod
    def check_uuid(cls, value: str) -> str:
        return _canonical_uuid_str(value)


class ExportReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_id: str
    release_id: str
    manifest: dict[str, Any]
    human_decisions: list[dict[str, Any]] = Field(min_length=1, max_length=2000)
    contents: dict[str, str]

    @field_validator("case_id", "release_id")
    @classmethod
    def check_uuid(cls, value: str) -> str:
        return _canonical_uuid_str(value)


class WriteGatewayPort(Protocol):
    def verify_user(self, bearer: str) -> VerifiedSubject: ...

    def call_user_rpc(
        self,
        rpc_name: str,
        bearer: str,
        payload: dict[str, Any],
        *,
        max_response: int = 65_536,
        timeout: float = 20.0,
    ) -> tuple[int, bytes]: ...

    def read_rights_policy(
        self,
        *,
        bearer: str,
        case_id: str,
        document_id: str,
        version_id: str,
    ) -> RightsPolicy | None: ...

    def read_rights_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[tuple[str, str]],
    ) -> tuple[RightsPolicy | None, ...]: ...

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
    ) -> None: ...

    def call_privileged_rpc(
        self,
        rpc_name: str,
        payload: dict[str, Any],
        *,
        max_response: int = 16_000_000,
        timeout: float = 60.0,
    ) -> tuple[int, bytes]: ...


class _GatewayRightsReader:
    def __init__(self, gateway: WriteGatewayPort) -> None:
        self._gateway = gateway

    def read(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> RightsPolicy | None:
        return self._gateway.read_rights_policy(
            bearer=bearer, case_id=case_id, document_id=document_id, version_id=version_id
        )

    def read_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[tuple[str, str]],
    ) -> tuple[RightsPolicy | None, ...]:
        return self._gateway.read_rights_bundle(bearer=bearer, case_id=case_id, sources=sources)


async def _read_bounded_body(request: Request, limit: int) -> bytes | None:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > limit:
                return None
        except ValueError:
            return None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _parse_json_dict(raw: bytes) -> dict[str, Any] | None:
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _validate_release_envelope(req: ExportReleaseRequest, actor_id: str) -> tuple[bool, str, list[dict[str, object]]]:
    """Verify manifest integrity, actor binding, rights attestation shape, and artifact hashes."""
    manifest = req.manifest
    if (
        manifest.get("schema") != "caseproof-reviewed-release-v1"
        or manifest.get("case_id") != req.case_id
        or manifest.get("release_id") != req.release_id
    ):
        return False, "manifest_identity_mismatch", []
    brief_id = manifest.get("brief_id")
    snapshot_hash = manifest.get("snapshot_hash")
    claimed_hash = manifest.get("manifest_sha256")
    server_receipt = manifest.get("server_receipt")
    if not isinstance(brief_id, str):
        return False, "invalid_brief_id", []
    try:
        _canonical_uuid_str(brief_id)
    except ValueError:
        return False, "invalid_brief_id", []
    if (
        not isinstance(snapshot_hash, str)
        or not HEX64_RE.fullmatch(snapshot_hash)
        or not isinstance(claimed_hash, str)
        or not HEX64_RE.fullmatch(claimed_hash)
        or not isinstance(server_receipt, str)
        or not HEX64_RE.fullmatch(server_receipt)
    ):
        return False, "invalid_manifest_digest", []
    unsigned_without_hash = {
        k: v for k, v in manifest.items() if k not in ("server_receipt", "manifest_sha256")
    }
    recomputed = _sha256_hex(_canonical_json(unsigned_without_hash).encode("utf-8"))
    if not hmac.compare_digest(recomputed, claimed_hash):
        return False, "manifest_sha256_mismatch", []

    ack = manifest.get("release_acknowledgement")
    if (
        not isinstance(ack, dict)
        or ack.get("actor_id") != actor_id
        or ack.get("release_id") != req.release_id
        or ack.get("snapshot_hash") != snapshot_hash
    ):
        return False, "actor_binding_mismatch", []

    if manifest.get("review_count") != len(req.human_decisions):
        return False, "review_count_mismatch", []

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict) or set(req.contents.keys()) != _REQUIRED_FORMATS:
        return False, "artifact_set_mismatch", []
    for kind in ("json", "markdown", "docx"):
        encoded = req.contents[kind]
        meta = artifacts.get(kind)
        if not isinstance(encoded, str) or not isinstance(meta, dict) or len(encoded) > 7_500_000:
            return False, "artifact_metadata_invalid", []
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return False, "artifact_base64_invalid", []
        limit = MAX_DOCX_BYTES if kind == "docx" else MAX_TEXT_ARTIFACT_BYTES
        if (
            not 0 < len(raw) <= limit
            or meta.get("byte_length") != len(raw)
            or meta.get("sha256") != _sha256_hex(raw)
        ):
            return False, "artifact_integrity_mismatch", []

    sources = manifest.get("sources")
    rights_attestation = manifest.get("rights_attestation")
    if not isinstance(sources, list) or not isinstance(rights_attestation, dict):
        return False, "rights_attestation_missing", []
    try:
        validate_export_rights(rights_attestation, sources)
    except AccessRejected:
        return False, "rights_attestation_invalid", []

    attested_rows = rights_attestation["sources"]
    sources_for_gate: list[dict[str, object]] = [
        {
            "document_id": row["document_id"],
            "version_id": row["version_id"],
            "sha256": row["original_sha256"],
        }
        for row in attested_rows
    ]
    return True, "ok", sources_for_gate


def _audit_response(
    audit: WriteAuditLogger,
    *,
    status_code: int,
    body: dict[str, Any],
    operation: str,
    rpc_name: str | None,
    decision: str,
    reason: str,
    idempotent_replay: bool = False,
    case_id: str | None = None,
    operation_id: str | None = None,
    actor_id: str | None = None,
    request_nonce: str | None = None,
    payload_sha256: str | None = None,
) -> JSONResponse:
    record = audit.emit(
        operation=operation,
        rpc_name=rpc_name,
        decision=decision,  # type: ignore[arg-type]
        reason=reason,
        http_status=status_code,
        idempotent_replay=idempotent_replay,
        case_id=case_id,
        operation_id=operation_id,
        actor_id=actor_id,
        request_nonce=request_nonce,
        payload_sha256=payload_sha256,
    )
    return JSONResponse(
        body,
        status_code=status_code,
        headers={
            HEADER_AUDIT_HASH: str(record["entry_hash"]),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def create_write_authorizer_app(
    environ: Mapping[str, str] | None = None,
    *,
    gateway: WriteGatewayPort | None = None,
    audit_logger: WriteAuditLogger | None = None,
    clock: Callable[[], float] | None = None,
) -> FastAPI:
    """Build the hardened internal write-authorizer ASGI app (fail-closed)."""
    install_log_redaction()
    env = dict(os.environ if environ is None else environ)

    target = resolve_target(env, require_explicit=True)
    if target.profile == "development":
        raise ValueError("Write authorizer forbids development profile")

    for forbidden in _FORBIDDEN_ENV_VARS:
        if env.get(forbidden):
            raise ValueError(f"Forbidden setting in write authorizer: {forbidden}")

    deep_review_mode = env.get("CASEPROOF_LUNA_DEEP_REVIEW", "").strip()
    if deep_review_mode not in ("", "off"):
        raise ValueError("AI deep review must remain off in write authorizer")

    if env.get("ENFORCE_DOCUMENT_RIGHTS", "true") != "true":
        raise ValueError("ENFORCE_DOCUMENT_RIGHTS must remain true in write authorizer")

    raw_cidrs = env.get("CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS", "")
    allowed_cidrs = tuple(item.strip() for item in raw_cidrs.split(",") if item.strip())
    if not allowed_cidrs:
        raise ValueError("CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS is required")
    allowed_networks = tuple(ip_network(cidr, strict=False) for cidr in allowed_cidrs)

    active_hmac = validate_shared_hmac_secret(
        env.get("CASEPROOF_WRITE_AUTH_HMAC_SECRET", ""), "CASEPROOF_WRITE_AUTH_HMAC_SECRET"
    )
    prev_raw = env.get("CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS", "")
    previous_hmacs = tuple(
        validate_shared_hmac_secret(s.strip(), "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS")
        for s in prev_raw.split(",")
        if s.strip()
    )
    hmac_secrets = (active_hmac, *previous_hmacs)

    active_gateway: WriteGatewayPort
    if gateway is None:
        publishable_key = env.get("CASEPROOF_SUPABASE_PUBLISHABLE_KEY", "")
        service_key = env.get("CASEPROOF_WRITE_SUPABASE_SERVICE_KEY", "")
        if service_key in hmac_secrets:
            raise ValueError("Service-role key must differ from write-authorizer HMAC secret")
        active_gateway = SupabaseWriteGateway(
            project_ref=target.project_ref,
            bucket=target.bucket,
            publishable_key=publishable_key,
            service_key=service_key,
        )
    else:
        active_gateway = gateway

    audit_path_raw = env.get("CASEPROOF_WRITE_AUDIT_LOG_PATH", "").strip()
    audit = audit_logger or WriteAuditLogger(log_path=Path(audit_path_raw) if audit_path_raw else None)
    now_fn = clock or time.time
    replay_cache = NonceReplayCache()
    idempotency = OperationIdempotencyTracker()
    rights_gate = SignedRightsGate(_GatewayRightsReader(active_gateway))

    app = FastAPI(title="CaseProof Write Authorizer", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def client_network_guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        client_host = request.client.host if request.client else ""
        try:
            client_ip = ip_address(client_host)
        except ValueError:
            client_ip = None
        if request.url.path == "/healthz" and client_ip is not None and client_ip.is_loopback:
            return await call_next(request)
        if client_ip is None or not any(client_ip in net for net in allowed_networks):
            return _audit_response(
                audit,
                status_code=403,
                body={"error": "client_network_denied"},
                operation="network_guard",
                rpc_name=None,
                decision="deny",
                reason="client_network_denied",
            )
        return await call_next(request)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "profile": target.profile,
            "allowed_rpcs": sorted(ALLOWED_PRIVILEGED_RPCS),
            "ai_enabled": False,
        }

    def _authenticate_wire(
        request: Request, body: bytes, *, operation: str, rpc_name: str
    ) -> tuple[str | None, str | None, str | None, JSONResponse | None]:
        ok, reason, nonce, body_sha = verify_write_signature(
            secrets_to_try=hmac_secrets,
            method=request.method,
            path=request.url.path,
            body=body,
            headers=request.headers,
            now_epoch=now_fn(),
        )
        if not ok or nonce is None or body_sha is None:
            return None, nonce, body_sha, _audit_response(
                audit,
                status_code=401,
                body={"error": "unauthorized_write_request"},
                operation=operation,
                rpc_name=rpc_name,
                decision="deny",
                reason=reason,
                request_nonce=nonce,
                payload_sha256=body_sha,
            )
        fresh, replay_reason = replay_cache.check_and_record(nonce)
        if not fresh:
            status = 409 if replay_reason == "nonce_replayed" else 503
            return None, nonce, body_sha, _audit_response(
                audit,
                status_code=status,
                body={"error": "request_replay_detected" if status == 409 else "replay_cache_unavailable"},
                operation=operation,
                rpc_name=rpc_name,
                decision="deny" if status == 409 else "error",
                reason=replay_reason,
                request_nonce=nonce,
                payload_sha256=body_sha,
            )
        bearer = request.headers.get(HEADER_USER_BEARER, "")
        return bearer, nonce, body_sha, None

    def _verify_identity(
        bearer: str, *, operation: str, rpc_name: str, nonce: str, body_sha: str, case_id: str, operation_id: str
    ) -> tuple[str | None, JSONResponse | None]:
        try:
            verified = active_gateway.verify_user(bearer)
        except InvalidBearer:
            return None, _audit_response(
                audit,
                status_code=401,
                body={"error": "authentication_required"},
                operation=operation,
                rpc_name=rpc_name,
                decision="deny",
                reason="invalid_or_revoked_bearer",
                case_id=case_id,
                operation_id=operation_id,
                request_nonce=nonce,
                payload_sha256=body_sha,
            )
        except (IdentityServiceUnavailable, OSError, http.client.HTTPException):
            return None, _audit_response(
                audit,
                status_code=503,
                body={"error": "identity_service_unavailable"},
                operation=operation,
                rpc_name=rpc_name,
                decision="error",
                reason="identity_service_unavailable",
                case_id=case_id,
                operation_id=operation_id,
                request_nonce=nonce,
                payload_sha256=body_sha,
            )
        return verified.subject_id, None

    @app.post("/v1/writes/reviewed-edition-choice")
    async def edition_choose(request: Request) -> Response:
        op, rpc = "reviewed_edition_choice", "caseproof_reviewed_edition_commit"
        wire = await _read_bounded_body(request, 16_000_000)
        def report(code: int, reason: str, result: dict[str, Any] | None = None) -> JSONResponse:
            return _audit_response(audit, status_code=code, body=result or {"error": reason}, operation=op,
                                   rpc_name=rpc, decision="allow" if code == 200 else "deny", reason=reason)
        if wire is None:
            return report(413, "payload_too_large")
        bearer, nonce, body_sha, failure = _authenticate_wire(request, wire, operation=op, rpc_name=rpc)
        if failure is not None or not bearer or not nonce or not body_sha:
            return failure or report(403, "invalid_signed_request")
        try:
            req = ReviewedEditionRequest.model_validate_json(wire)
            if _sha256_hex(req.serialized.encode()) != req.snapshot_hash or len(req.serialized.encode()) > 7_500_000:
                raise ValueError
        except ValueError:
            return report(422, "invalid_edition_choice")
        actor, failure = _verify_identity(bearer, operation=op, rpc_name=rpc, nonce=nonce, body_sha=body_sha,
                                          case_id=req.case_id, operation_id=req.request_id)
        if failure is not None or not actor:
            return failure or report(403, "invalid_actor")
        try:
            status, raw = active_gateway.call_privileged_rpc(rpc, {
                "p_actor": actor, "p_case": req.case_id, "p_brief": req.brief_id, "p_request": req.request_id,
                "p_parent": req.parent_snapshot_hash, "p_child": req.snapshot_hash, "p_serial": req.serialized,
            })
        except (OSError, TimeoutError, http.client.HTTPException):
            return report(503, "write_outcome_unknown")
        if status != 200:
            return report(412 if status == 409 and stale_snapshot_conflict(raw) else
                          409 if status == 409 else 403 if status in (400, 401, 403, 404) else 503, "edition_refused")
        result = _parse_json_dict(raw)
        if not result or result.get("snapshot_hash") != req.snapshot_hash or result.get("actor_id") != actor:
            return report(503, "write_outcome_unknown")
        return report(200, "edition_selected", result)

    @app.post(DRAFT_ACTIVATE_PATH)
    async def draft_activate(request: Request) -> Response:
        op = "draft_activate"
        rpc = "caseproof_dossier_draft_activate"
        body = await _read_bounded_body(request, MAX_DRAFT_ACTIVATE_BODY_BYTES)
        if body is None:
            return _audit_response(
                audit, status_code=413, body={"error": "payload_too_large"},
                operation=op, rpc_name=rpc, decision="deny", reason="payload_too_large",
            )
        bearer, nonce, body_sha, auth_err = _authenticate_wire(request, body, operation=op, rpc_name=rpc)
        if auth_err is not None or bearer is None or nonce is None or body_sha is None:
            return auth_err  # type: ignore[return-value]
        try:
            req = DraftActivateRequest.model_validate_json(body)
        except ValidationError:
            return _audit_response(
                audit, status_code=422, body={"error": "invalid_request"},
                operation=op, rpc_name=rpc, decision="deny", reason="schema_validation_failed",
                request_nonce=nonce, payload_sha256=body_sha,
            )
        actor_id, id_err = _verify_identity(
            bearer, operation=op, rpc_name=rpc, nonce=nonce, body_sha=body_sha,
            case_id=req.case_id, operation_id=req.request_id,
        )
        if id_err is not None or actor_id is None:
            return id_err  # type: ignore[return-value]

        try:
            status_code, raw_status = active_gateway.call_user_rpc(
                "caseproof_dossier_draft_reserve",
                bearer,
                {
                    "p_case": req.case_id,
                    "p_request": req.request_id,
                    "p_action": "status",
                    "p_data": {"command_sha256": req.command_sha256},
                },
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="reservation_lookup_unavailable",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if status_code in (400, 401, 403, 404):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="matter_permission_denied",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if status_code == 409:
            return _audit_response(
                audit, status_code=409, body={"error": "idempotency_or_state_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="reservation_command_conflict",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        reservation = _parse_json_dict(raw_status) if status_code == 200 else None
        if reservation is None:
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="reservation_lookup_invalid",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if (
            reservation.get("state") not in ("reserved", "active")
            or reservation.get("actor_id") != actor_id
            or reservation.get("case_id") != req.case_id
            or reservation.get("request_id") != req.request_id
        ):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="reservation_binding_mismatch",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        try:
            org_id = _canonical_uuid_str(str(reservation.get("org_id", "")))
            document_id = _canonical_uuid_str(str(reservation.get("document_id", "")))
            parent_version_id = _canonical_uuid_str(str(reservation.get("parent_version_id", "")))
            version_id = _canonical_uuid_str(str(reservation.get("version_id", "")))
        except ValueError:
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="reservation_identifiers_invalid",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            rights_gate.require(
                bearer=bearer,
                case_id=req.case_id,
                document_id=document_id,
                version_id=parent_version_id,
                action=Action.PROCESS,
            )
        except AccessRejected as exc:
            status = 403 if exc.code is AccessFailure.RESOURCE_MASKED else 503
            return _audit_response(
                audit, status_code=status,
                body={"error": "resource_masked" if status == 403 else "rights_service_unavailable"},
                operation=op, rpc_name=rpc,
                decision="deny" if status == 403 else "error",
                reason="document_rights_denied" if status == 403 else "document_rights_unavailable",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        if idempotency.check(op, req.case_id, req.request_id, actor_id, body_sha) == "conflict":
            return _audit_response(
                audit, status_code=409, body={"error": "idempotency_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="idempotency_payload_conflict",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if (
            reservation.get("command_sha256") != req.command_sha256
            or reservation.get("original_sha256") != req.original_sha256
            or reservation.get("byte_length") != req.byte_length
        ):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="reservation_binding_mismatch",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            active_gateway.verify_storage_readback(
                bearer=bearer,
                org_id=org_id,
                case_id=req.case_id,
                document_id=document_id,
                version_id=version_id,
                expected_sha256=req.original_sha256,
                expected_byte_length=req.byte_length,
            )
        except PrivateStorageDenied:
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="storage_readback_denied",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        except (PrivateStorageIntegrityError, ValueError):
            return _audit_response(
                audit, status_code=409, body={"error": "storage_readback_mismatch"},
                operation=op, rpc_name=rpc, decision="conflict", reason="storage_readback_mismatch",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        except (PrivateStorageOutcomeUnknown, PrivateStorageFailure, OSError, http.client.HTTPException):
            return _audit_response(
                audit, status_code=503, body={"error": "storage_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="storage_readback_unavailable",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            rpc_status, rpc_raw = active_gateway.call_privileged_rpc(
                rpc,
                {
                    "p_actor": actor_id,
                    "p_case": req.case_id,
                    "p_request": req.request_id,
                    "p_sha256": req.original_sha256,
                    "p_length": req.byte_length,
                },
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            return _audit_response(
                audit, status_code=503, body={"error": "write_outcome_unknown"},
                operation=op, rpc_name=rpc, decision="error", reason="privileged_rpc_unavailable",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if rpc_status == 409:
            if stale_snapshot_conflict(rpc_raw):
                return _audit_response(
                    audit, status_code=412, body={"error": "snapshot_stale"},
                    operation=op, rpc_name=rpc, decision="conflict", reason="stale_parent_snapshot",
                    case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                    request_nonce=nonce, payload_sha256=body_sha,
                )
            return _audit_response(
                audit, status_code=409, body={"error": "idempotency_or_state_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="privileged_rpc_conflict",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if rpc_status in (400, 401, 403, 404):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="privileged_rpc_denied",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        result = _parse_json_dict(rpc_raw) if rpc_status == 200 else None
        if result is None:
            return _audit_response(
                audit, status_code=503, body={"error": "write_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="privileged_rpc_bad_response",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        try:
            idempotency.record(op, req.case_id, req.request_id, actor_id, body_sha, "active")
        except ValueError:
            return _audit_response(
                audit, status_code=409, body={"error": "idempotency_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="idempotency_payload_conflict",
                case_id=req.case_id, operation_id=req.request_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        return _audit_response(
            audit,
            status_code=200,
            body=result,
            operation=op,
            rpc_name=rpc,
            decision="allow",
            reason="activated",
            idempotent_replay=bool(result.get("replayed")),
            case_id=req.case_id,
            operation_id=req.request_id,
            actor_id=actor_id,
            request_nonce=nonce,
            payload_sha256=body_sha,
        )

    @app.post(EXPORT_RELEASE_PATH)
    async def export_release(request: Request) -> Response:
        op = "export_release"
        rpc = "caseproof_dossier_export_release"
        body = await _read_bounded_body(request, MAX_EXPORT_RELEASE_BODY_BYTES)
        if body is None:
            return _audit_response(
                audit, status_code=413, body={"error": "payload_too_large"},
                operation=op, rpc_name=rpc, decision="deny", reason="payload_too_large",
            )
        bearer, nonce, body_sha, auth_err = _authenticate_wire(request, body, operation=op, rpc_name=rpc)
        if auth_err is not None or bearer is None or nonce is None or body_sha is None:
            return auth_err  # type: ignore[return-value]
        try:
            req = ExportReleaseRequest.model_validate_json(body)
        except ValidationError:
            return _audit_response(
                audit, status_code=422, body={"error": "invalid_request"},
                operation=op, rpc_name=rpc, decision="deny", reason="schema_validation_failed",
                request_nonce=nonce, payload_sha256=body_sha,
            )
        actor_id, id_err = _verify_identity(
            bearer, operation=op, rpc_name=rpc, nonce=nonce, body_sha=body_sha,
            case_id=req.case_id, operation_id=req.release_id,
        )
        if id_err is not None or actor_id is None:
            return id_err  # type: ignore[return-value]

        valid_env, env_reason, sources_for_gate = _validate_release_envelope(req, actor_id)
        if not valid_env:
            return _audit_response(
                audit, status_code=422, body={"error": env_reason},
                operation=op, rpc_name=rpc, decision="deny", reason=env_reason,
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            authz_status, authz_raw = active_gateway.call_user_rpc(
                "caseproof_dossier_export_release",
                bearer,
                {"p_case": req.case_id, "p_action": "authorize", "p_export": None, "p_data": {}},
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="export_authorize_unavailable",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        authz_data = _parse_json_dict(authz_raw) if authz_status == 200 else None
        if authz_status in (400, 401, 403, 404) or (authz_data is not None and not authz_data.get("authorized")):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="export_permission_denied",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if authz_data is None:
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="export_authorize_invalid",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            live_attestation = attest_export_rights(
                rights_gate, bearer=bearer, case_id=req.case_id, sources=sources_for_gate
            )
        except AccessRejected as exc:
            status = 403 if exc.code is AccessFailure.RESOURCE_MASKED else 503
            return _audit_response(
                audit, status_code=status,
                body={"error": "resource_masked" if status == 403 else "rights_service_unavailable"},
                operation=op, rpc_name=rpc,
                decision="deny" if status == 403 else "error",
                reason="export_rights_denied" if status == 403 else "export_rights_unavailable",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if live_attestation != req.manifest["rights_attestation"]:
            return _audit_response(
                audit, status_code=409, body={"error": "source_rights_changed"},
                operation=op, rpc_name=rpc, decision="conflict", reason="export_rights_version_drift",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        if idempotency.check(op, req.case_id, req.release_id, actor_id, body_sha) == "conflict":
            return _audit_response(
                audit, status_code=409, body={"error": "idempotency_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="idempotency_payload_conflict",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            st_status, st_raw = active_gateway.call_user_rpc(
                "caseproof_dossier_export_release",
                bearer,
                {"p_case": req.case_id, "p_action": "status", "p_export": req.release_id, "p_data": {}},
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="release_status_unavailable",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if st_status in (400, 401, 403, 404):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="release_status_denied",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        existing = _parse_json_dict(st_raw) if st_status == 200 else None
        if existing is None or existing.get("state") not in ("absent", "released"):
            return _audit_response(
                audit, status_code=503, body={"error": "permission_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="release_status_invalid",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if existing.get("state") == "released":
            if existing.get("manifest") != req.manifest:
                return _audit_response(
                    audit, status_code=409, body={"error": "release_replay_conflict"},
                    operation=op, rpc_name=rpc, decision="conflict", reason="release_replay_conflict",
                    case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                    request_nonce=nonce, payload_sha256=body_sha,
                )
            try:
                idempotency.record(op, req.case_id, req.release_id, actor_id, body_sha, "released")
            except ValueError:
                return _audit_response(
                    audit, status_code=409, body={"error": "release_replay_conflict"},
                    operation=op, rpc_name=rpc, decision="conflict", reason="release_replay_conflict",
                    case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                    request_nonce=nonce, payload_sha256=body_sha,
                )
            return _audit_response(
                audit, status_code=200, body=existing,
                operation=op, rpc_name=rpc, decision="allow", reason="released_replay",
                idempotent_replay=True,
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )

        try:
            rpc_status, rpc_raw = active_gateway.call_privileged_rpc(
                rpc,
                {
                    "p_case": req.case_id,
                    "p_action": "release",
                    "p_export": req.release_id,
                    "p_data": {
                        "manifest": req.manifest,
                        "human_decisions": req.human_decisions,
                        "contents": req.contents,
                    },
                    "p_actor": actor_id,
                },
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            return _audit_response(
                audit, status_code=503, body={"error": "write_outcome_unknown"},
                operation=op, rpc_name=rpc, decision="error", reason="privileged_rpc_unavailable",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if rpc_status == 409:
            return _audit_response(
                audit, status_code=409, body={"error": "stale_release_or_idempotency_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="privileged_rpc_conflict",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        if rpc_status in (400, 401, 403, 404):
            return _audit_response(
                audit, status_code=403, body={"error": "resource_masked"},
                operation=op, rpc_name=rpc, decision="deny", reason="privileged_rpc_denied",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        result = _parse_json_dict(rpc_raw) if rpc_status == 200 else None
        if result is None:
            return _audit_response(
                audit, status_code=503, body={"error": "write_service_unavailable"},
                operation=op, rpc_name=rpc, decision="error", reason="privileged_rpc_bad_response",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        try:
            idempotency.record(op, req.case_id, req.release_id, actor_id, body_sha, "released")
        except ValueError:
            return _audit_response(
                audit, status_code=409, body={"error": "release_replay_conflict"},
                operation=op, rpc_name=rpc, decision="conflict", reason="release_replay_conflict",
                case_id=req.case_id, operation_id=req.release_id, actor_id=actor_id,
                request_nonce=nonce, payload_sha256=body_sha,
            )
        return _audit_response(
            audit,
            status_code=200,
            body=result,
            operation=op,
            rpc_name=rpc,
            decision="allow",
            reason="released",
            idempotent_replay=False,
            case_id=req.case_id,
            operation_id=req.release_id,
            actor_id=actor_id,
            request_nonce=nonce,
            payload_sha256=body_sha,
        )

    @app.api_route(
        "/v1/writes/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
        include_in_schema=False,
    )
    def deny_unknown_write(rest: str) -> Response:
        _ = rest
        return _audit_response(
            audit,
            status_code=404,
            body={"error": "not_found"},
            operation="unknown",
            rpc_name=None,
            decision="deny",
            reason="rpc_not_allowlisted",
        )

    return app


def create_app() -> FastAPI:
    """ASGI factory entrypoint: uvicorn --factory apps.write_authorizer.server:create_app."""
    return create_write_authorizer_app()
