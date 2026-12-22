"""Signed source-version rights inspection and recording API (ADR 0036).

Forwards the authenticated actor's own bearer JWT to the installed PostgreSQL
RPCs (`caseproof_rights_snapshot` and `caseproof_rights_manage`) using only the
public development publishable key. Uses a single atomic snapshot read to keep
each version's own `recorded` decision, `effective` permissions,
`effective_block_reason`, `inherited_from_version_id`, `recorded_by_user_id`,
and `recorded_at` mutually consistent. Never uses service_role, never accepts
caller-supplied tenant headers, and never returns or logs firm mandate
reference text or bearer credentials.
"""

from __future__ import annotations

import http.client
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from application.capacity_envelope import MAX_SOURCE_COUNT
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.litigation_evidence_app import _token
from apps.api.supabase_config import supabase_host

PROJECT_HOST = supabase_host()
MAX_RESPONSE_BYTES = 8192
MAX_SAFE_EXPECTED_VERSION = 9_007_199_254_740_991  # exact in int64 and IEEE-754 double
UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
UUID4_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
EffectiveBlockReason = Literal["self_missing", "parent_missing", "parent_classification_mismatch"]


def _is_forbidden_ref_char(ch: str) -> bool:
    code = ord(ch)
    return (
        code < 0x20
        or 0x7F <= code <= 0x9F
        or 0xD800 <= code <= 0xDFFF
        or 0x202A <= code <= 0x202E
        or 0x2066 <= code <= 0x2069
    )


class _StrictContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


class ParentPolicyVersionView(_StrictContract):
    version_id: str = Field(pattern=UUID_PATTERN)
    policy_version: int = Field(ge=1)


class SourceRightsProjection(_StrictContract):
    policy_status: Literal["missing", "present"]
    policy_version: int = Field(ge=0)
    origin: Literal["CLIENT_UPLOAD"] | None = None
    classification: Literal["CLIENT_CONFIDENTIAL"] | None = None
    authorization_reference_present: bool
    process: bool
    indexForSearch: bool
    useAcrossMatters: bool
    export: bool


class SourceRightsView(_StrictContract):
    schema_version: Literal["caseproof-source-rights-v1"] = Field(alias="schema")
    case_id: str = Field(pattern=UUID_PATTERN)
    document_id: str = Field(pattern=UUID_PATTERN)
    version_id: str = Field(pattern=UUID_PATTERN)
    recorded: SourceRightsProjection
    effective: SourceRightsProjection
    effective_block_reason: EffectiveBlockReason | None = None
    recorded_by_user_id: str | None = Field(default=None, pattern=UUID_PATTERN)
    recorded_at: str | None = Field(default=None, max_length=64)
    inherited_from_version_id: str | None = Field(default=None, pattern=UUID_PATTERN)
    effective_parent_policy_versions: list[ParentPolicyVersionView] = Field(max_length=MAX_SOURCE_COUNT)


class SourceRightsWriteCommand(_StrictContract):
    request_id: str = Field(pattern=UUID4_PATTERN)
    expected_version: int = Field(ge=0, le=MAX_SAFE_EXPECTED_VERSION)
    origin: Literal["CLIENT_UPLOAD"] = "CLIENT_UPLOAD"
    classification: Literal["CLIENT_CONFIDENTIAL"] = "CLIENT_CONFIDENTIAL"
    authorization_reference: str | None = Field(default=None, max_length=256)
    process: bool
    export: bool
    indexForSearch: bool = False
    useAcrossMatters: bool = False

    @model_validator(mode="after")
    def validate_policy(self) -> SourceRightsWriteCommand:
        if str(UUID(self.request_id)) != self.request_id or UUID(self.request_id).int == 0:
            raise ValueError("canonical UUIDv4 request_id required")
        ref = self.authorization_reference
        if ref is not None:
            if any(_is_forbidden_ref_char(ch) for ch in ref):
                raise ValueError("control, bidi, or surrogate characters are not allowed")
            trimmed = ref.strip()
            if not trimmed or not trimmed.strip(" ") or len(trimmed) > 256:
                raise ValueError("firm mandate reference must be non-empty and <= 256 chars")
            self.authorization_reference = trimmed
        if self.process and not self.authorization_reference:
            raise ValueError("firm mandate reference is required when process is enabled")
        return self


class SourceRightsWriteReceipt(_StrictContract):
    schema_version: Literal["caseproof-source-rights-receipt-v1"] = Field(alias="schema")
    case_id: str = Field(pattern=UUID_PATTERN)
    document_id: str = Field(pattern=UUID_PATTERN)
    version_id: str = Field(pattern=UUID_PATTERN)
    request_id: str = Field(pattern=UUID4_PATTERN)
    policy_version: int = Field(ge=1)
    replay: bool
    current: SourceRightsView


class SourceRightsStore(Protocol):
    def read_current(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> SourceRightsView: ...

    def record_policy(
        self,
        *,
        bearer: str,
        case_id: str,
        document_id: str,
        version_id: str,
        command: SourceRightsWriteCommand,
    ) -> SourceRightsWriteReceipt: ...


def _canonical_uuid(value: str, label: str) -> str:
    try:
        parsed = UUID(value)
    except (TypeError, ValueError, AttributeError):
        raise HTTPException(422, f"invalid {label}") from None
    if str(parsed) != value or parsed.int == 0:
        raise HTTPException(422, f"invalid {label}")
    return value


def _validate_uuid_value(value: Any) -> str:
    if not isinstance(value, str):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    try:
        parsed = UUID(value)
    except ValueError:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
    if str(parsed) != value or parsed.int == 0:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    return value


def _validate_bearer(bearer: str) -> None:
    if (
        not isinstance(bearer, str)
        or not 0 < len(bearer) <= 8192
        or any(not (33 <= ord(ch) <= 126) for ch in bearer)
    ):
        raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)


def _extract_pg_code(raw: bytes) -> str:
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeError):
        return ""
    if isinstance(parsed, dict):
        code = parsed.get("code")
        if isinstance(code, str):
            return code
    return ""


def _parse_projection_dict(data: Any) -> SourceRightsProjection:
    if not isinstance(data, dict):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    status = data.get("policy_status")
    if status == "missing" and set(data) == {"policy_status"}:
        return SourceRightsProjection(
            policy_status="missing",
            policy_version=0,
            origin=None,
            classification=None,
            authorization_reference_present=False,
            process=False,
            indexForSearch=False,
            useAcrossMatters=False,
            export=False,
        )
    if status != "present":
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    version = data.get("policy_version")
    if type(version) is not int or version < 1:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    origin = data.get("origin")
    classification = data.get("classification")
    if origin != "CLIENT_UPLOAD" or classification != "CLIENT_CONFIDENTIAL":
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    auth_present = data.get("authorization_reference_present")
    process = data.get("process")
    index_for_search = data.get("indexForSearch")
    use_across = data.get("useAcrossMatters")
    export = data.get("export")
    if any(type(flag) is not bool for flag in (auth_present, process, index_for_search, use_across, export)):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    return SourceRightsProjection(
        policy_status="present",
        policy_version=version,
        origin="CLIENT_UPLOAD",
        classification="CLIENT_CONFIDENTIAL",
        authorization_reference_present=bool(auth_present),
        process=bool(process),
        indexForSearch=bool(index_for_search),
        useAcrossMatters=bool(use_across),
        export=bool(export),
    )


def _parse_snapshot(
    data: Any, *, case_id: str, document_id: str, version_id: str
) -> SourceRightsView:
    if not isinstance(data, dict):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    recorded = _parse_projection_dict(data.get("recorded"))
    effective = _parse_projection_dict(data.get("effective"))
    raw_parents = data.get("effective_parent_policy_versions")
    if not isinstance(raw_parents, list) or len(raw_parents) > 32:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    parents: list[ParentPolicyVersionView] = []
    for item in raw_parents:
        if not isinstance(item, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        parent_vid = _validate_uuid_value(item.get("version_id"))
        parent_ver = item.get("policy_version")
        if type(parent_ver) is not int or parent_ver < 1:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        parents.append(ParentPolicyVersionView(version_id=parent_vid, policy_version=parent_ver))

    block_reason_raw = data.get("effective_block_reason")
    block_reason: EffectiveBlockReason | None
    if block_reason_raw is None:
        block_reason = None
    elif block_reason_raw in ("self_missing", "parent_missing", "parent_classification_mismatch"):
        block_reason = block_reason_raw
    else:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)

    raw_actor = data.get("recorded_by_user_id")
    raw_time = data.get("recorded_at")
    raw_inherited = data.get("inherited_from_version_id")
    recorded_by_user_id: str | None = None
    recorded_at: str | None = None
    inherited_from_version_id: str | None = None

    if recorded.policy_status == "missing":
        if (
            effective.policy_status != "missing"
            or block_reason != "self_missing"
            or parents
            or raw_actor is not None
            or raw_time is not None
            or raw_inherited is not None
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    else:
        recorded_by_user_id = _validate_uuid_value(raw_actor)
        if not isinstance(raw_time, str) or len(raw_time) > 64:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            parsed_time = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        except ValueError:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if parsed_time.tzinfo is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        recorded_at = raw_time
        if raw_inherited is not None:
            inherited_from_version_id = _validate_uuid_value(raw_inherited)
        if effective.policy_status == "missing":
            if block_reason not in ("parent_missing", "parent_classification_mismatch") or parents:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        else:
            if block_reason is not None or effective.policy_version != recorded.policy_version:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            if (
                (effective.process and not recorded.process)
                or (effective.export and not recorded.export)
                or (effective.indexForSearch and not recorded.indexForSearch)
                or (effective.useAcrossMatters and not recorded.useAcrossMatters)
                or (
                    effective.authorization_reference_present
                    and not recorded.authorization_reference_present
                )
            ):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)

    return SourceRightsView(
        schema="caseproof-source-rights-v1",
        case_id=case_id,
        document_id=document_id,
        version_id=version_id,
        recorded=recorded,
        effective=effective,
        effective_block_reason=block_reason,
        recorded_by_user_id=recorded_by_user_id,
        recorded_at=recorded_at,
        inherited_from_version_id=inherited_from_version_id,
        effective_parent_policy_versions=parents,
    )


RpcTransport = Callable[[str, bytes, dict[str, str]], tuple[int, bytes]]


@dataclass(frozen=True, slots=True)
class SignedSourceRightsStore:
    """Signed PostgREST adapter over installed caseproof_rights_* RPCs."""

    publishable_key: str
    timeout_seconds: float = 15.0
    transport: RpcTransport | None = None

    def __post_init__(self) -> None:
        if not self.publishable_key.startswith("sb_publishable_") or not 0.5 <= self.timeout_seconds <= 30.0:
            raise ValueError("Invalid signed source rights transport configuration")

    def _post_rpc(self, endpoint: str, payload: dict[str, Any], *, bearer: str) -> tuple[int, bytes]:
        _validate_bearer(bearer)
        try:
            encoded = json.dumps(
                payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        except UnicodeEncodeError:
            raise HTTPException(422, "invalid rights policy encoding") from None
        headers = {
            "apikey": self.publishable_key,
            "Authorization": "Bearer " + bearer,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cache-Control": "no-store",
        }
        if self.transport is not None:
            try:
                status, raw = self.transport(endpoint, encoded, headers)
            except (OSError, TimeoutError, http.client.HTTPException):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            if len(raw) > MAX_RESPONSE_BYTES:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            return status, raw
        conn = http.client.HTTPSConnection(supabase_host(), timeout=self.timeout_seconds)
        try:
            conn.request("POST", endpoint, body=encoded, headers=headers)
            response = conn.getresponse()
            status, raw = response.status, response.read(MAX_RESPONSE_BYTES + 1)
        except (OSError, TimeoutError, http.client.HTTPException, UnicodeEncodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            conn.close()
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return status, raw

    def read_current(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> SourceRightsView:
        status, raw = self._post_rpc(
            "/rest/v1/rpc/caseproof_rights_snapshot",
            {"p_case": case_id, "p_document": document_id, "p_version": version_id},
            bearer=bearer,
        )
        if status == 401:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        if status in (403, 404) or _extract_pg_code(raw) == "42501":
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        return _parse_snapshot(data, case_id=case_id, document_id=document_id, version_id=version_id)

    def record_policy(
        self,
        *,
        bearer: str,
        case_id: str,
        document_id: str,
        version_id: str,
        command: SourceRightsWriteCommand,
    ) -> SourceRightsWriteReceipt:
        policy_payload: dict[str, Any] = {
            "origin": command.origin,
            "classification": command.classification,
            "authorization_reference": command.authorization_reference,
            "process": command.process,
            "indexForSearch": command.indexForSearch,
            "useAcrossMatters": command.useAcrossMatters,
            "export": command.export,
        }
        status, raw = self._post_rpc(
            "/rest/v1/rpc/caseproof_rights_manage",
            {
                "p_case": case_id,
                "p_document": document_id,
                "p_version": version_id,
                "p_expected_version": command.expected_version,
                "p_request": command.request_id,
                "p_policy": policy_payload,
            },
            bearer=bearer,
        )
        pg_code = _extract_pg_code(raw)
        if status == 401:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        if status == 409 or pg_code == "23505":
            raise HTTPException(409, "stale rights policy version or replay conflict")
        if pg_code == "22023":
            raise HTTPException(422, "invalid rights policy")
        if status in (403, 404) or pg_code == "42501":
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)
        if status != 200:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if (
            not isinstance(data, dict)
            or type(data.get("policy_version")) is not int
            or data["policy_version"] < 1
            or type(data.get("replay")) is not bool
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        policy_version = int(data["policy_version"])
        replay = bool(data["replay"])
        current = self.read_current(
            bearer=bearer, case_id=case_id, document_id=document_id, version_id=version_id
        )
        if current.recorded.policy_status != "present" or current.recorded.policy_version < policy_version:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return SourceRightsWriteReceipt(
            schema="caseproof-source-rights-receipt-v1",
            case_id=case_id,
            document_id=document_id,
            version_id=version_id,
            request_id=command.request_id,
            policy_version=policy_version,
            replay=replay,
            current=current,
        )


def create_source_rights_router(store: SourceRightsStore | None) -> APIRouter:
    """Mount signed source-version rights inspection and recording routes."""
    router = APIRouter()
    path = "/v2/matters/{case_id}/sources/{document_id}/versions/{version_id}/rights"

    def require_store(authorization: str | None) -> tuple[SourceRightsStore, str]:
        if store is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return store, _token(authorization)

    @router.get(path, response_model=SourceRightsView, response_model_by_alias=True)
    def get_source_rights(
        case_id: str,
        document_id: str,
        version_id: str,
        authorization: str | None = Header(default=None),
    ) -> SourceRightsView:
        active_store, bearer = require_store(authorization)
        return active_store.read_current(
            bearer=bearer,
            case_id=_canonical_uuid(case_id, "case_id"),
            document_id=_canonical_uuid(document_id, "document_id"),
            version_id=_canonical_uuid(version_id, "version_id"),
        )

    @router.post(path, response_model=SourceRightsWriteReceipt, response_model_by_alias=True)
    def record_source_rights(
        case_id: str,
        document_id: str,
        version_id: str,
        body: SourceRightsWriteCommand,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> SourceRightsWriteReceipt:
        active_store, bearer = require_store(authorization)
        if idempotency_key is not None and idempotency_key != body.request_id:
            raise HTTPException(422, "Idempotency-Key must match request_id")
        return active_store.record_policy(
            bearer=bearer,
            case_id=_canonical_uuid(case_id, "case_id"),
            document_id=_canonical_uuid(document_id, "document_id"),
            version_id=_canonical_uuid(version_id, "version_id"),
            command=body,
        )

    return router
