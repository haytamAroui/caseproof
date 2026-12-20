"""Signed source-version rights inspection and recording API (ADR 0036).

Forwards the authenticated actor's own bearer JWT to the installed PostgreSQL
RPCs (`caseproof_rights_current`, `caseproof_rights_recorded`, and
`caseproof_rights_manage`) using only the public development publishable key.
Separates each version's own `recorded` decision from its `effective`
permissions (after parent restrictions). Never uses service_role, never accepts
caller-supplied tenant headers, and never returns or logs firm authorization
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

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.litigation_evidence_app import _token
from apps.api.signed_supabase_originals import PROJECT_REF

PROJECT_HOST = PROJECT_REF + ".supabase.co"
MAX_RESPONSE_BYTES = 8192
UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
UUID4_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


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
    recorded_by_user_id: str | None = Field(default=None, pattern=UUID_PATTERN)
    recorded_at: str | None = Field(default=None, max_length=64)
    effective_parent_policy_versions: list[ParentPolicyVersionView] = Field(max_length=32)


class SourceRightsWriteCommand(_StrictContract):
    request_id: str = Field(pattern=UUID4_PATTERN)
    expected_version: int = Field(ge=0, le=9_223_372_036_854_775_805)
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
            if any(ord(ch) < 32 for ch in ref):
                raise ValueError("control characters are not allowed in authorization reference")
            trimmed = ref.strip()
            if not trimmed or len(trimmed) > 256:
                raise ValueError("firm authorization reference must be non-empty and <= 256 chars")
            self.authorization_reference = trimmed
        if self.process and not self.authorization_reference:
            raise ValueError("firm authorization reference is required when process is enabled")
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


def _validate_bearer(bearer: str) -> None:
    if not isinstance(bearer, str) or not 0 < len(bearer) <= 8192 or "\r" in bearer or "\n" in bearer:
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


def _parse_projection_dict(
    data: Any, *, allow_parents: bool
) -> tuple[SourceRightsProjection, list[ParentPolicyVersionView], str | None, str | None]:
    if not isinstance(data, dict):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    status = data.get("policy_status")
    if status == "missing" and set(data) == {"policy_status"}:
        return (
            SourceRightsProjection(
                policy_status="missing",
                policy_version=0,
                origin=None,
                classification=None,
                authorization_reference_present=False,
                process=False,
                indexForSearch=False,
                useAcrossMatters=False,
                export=False,
            ),
            [],
            None,
            None,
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
    parents: list[ParentPolicyVersionView] = []
    recorded_by_user_id: str | None = None
    recorded_at: str | None = None
    if allow_parents:
        raw_parents = data.get("effective_parent_policy_versions", [])
        if not isinstance(raw_parents, list) or len(raw_parents) > 32:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        for item in raw_parents:
            if not isinstance(item, dict):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            parent_vid = item.get("version_id")
            parent_ver = item.get("policy_version")
            if (
                not isinstance(parent_vid, str)
                or type(parent_ver) is not int
                or parent_ver < 1
            ):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            try:
                parsed_parent = UUID(parent_vid)
            except ValueError:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            if str(parsed_parent) != parent_vid or parsed_parent.int == 0:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            parents.append(ParentPolicyVersionView(version_id=parent_vid, policy_version=parent_ver))
    else:
        if "effective_parent_policy_versions" in data:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        raw_actor = data.get("recorded_by_user_id")
        raw_time = data.get("recorded_at")
        if not isinstance(raw_actor, str) or not isinstance(raw_time, str) or len(raw_time) > 64:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            parsed_actor = UUID(raw_actor)
            parsed_time = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        except ValueError:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if str(parsed_actor) != raw_actor or parsed_actor.int == 0 or parsed_time.tzinfo is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        recorded_by_user_id = raw_actor
        recorded_at = raw_time
    return (
        SourceRightsProjection(
            policy_status="present",
            policy_version=version,
            origin="CLIENT_UPLOAD",
            classification="CLIENT_CONFIDENTIAL",
            authorization_reference_present=bool(auth_present),
            process=bool(process),
            indexForSearch=bool(index_for_search),
            useAcrossMatters=bool(use_across),
            export=bool(export),
        ),
        parents,
        recorded_by_user_id,
        recorded_at,
    )


def _assert_projection_consistency(
    *, recorded: SourceRightsProjection, effective: SourceRightsProjection
) -> None:
    if effective.policy_status == "present":
        if recorded.policy_status != "present" or effective.policy_version != recorded.policy_version:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if (
            (effective.process and not recorded.process)
            or (effective.export and not recorded.export)
            or (effective.indexForSearch and not recorded.indexForSearch)
            or (effective.useAcrossMatters and not recorded.useAcrossMatters)
            or (effective.authorization_reference_present and not recorded.authorization_reference_present)
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)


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
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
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
        conn = http.client.HTTPSConnection(PROJECT_HOST, timeout=self.timeout_seconds)
        try:
            conn.request("POST", endpoint, body=encoded, headers=headers)
            response = conn.getresponse()
            status, raw = response.status, response.read(MAX_RESPONSE_BYTES + 1)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            conn.close()
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return status, raw

    def _read_rpc(
        self, endpoint: str, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> Any:
        status, raw = self._post_rpc(
            endpoint,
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
            return json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None

    def read_current(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str
    ) -> SourceRightsView:
        effective_raw = self._read_rpc(
            "/rest/v1/rpc/caseproof_rights_current",
            bearer=bearer,
            case_id=case_id,
            document_id=document_id,
            version_id=version_id,
        )
        recorded_raw = self._read_rpc(
            "/rest/v1/rpc/caseproof_rights_recorded",
            bearer=bearer,
            case_id=case_id,
            document_id=document_id,
            version_id=version_id,
        )
        effective, parents, _, _ = _parse_projection_dict(effective_raw, allow_parents=True)
        recorded, _, recorded_by_user_id, recorded_at = _parse_projection_dict(
            recorded_raw, allow_parents=False
        )
        _assert_projection_consistency(recorded=recorded, effective=effective)
        return SourceRightsView(
            schema="caseproof-source-rights-v1",
            case_id=case_id,
            document_id=document_id,
            version_id=version_id,
            recorded=recorded,
            effective=effective,
            recorded_by_user_id=recorded_by_user_id,
            recorded_at=recorded_at,
            effective_parent_policy_versions=parents,
        )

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
