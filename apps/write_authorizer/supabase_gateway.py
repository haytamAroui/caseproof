"""Pinned Supabase gateway holding the isolated service-role credential."""
from __future__ import annotations

import base64
import binascii
import http.client
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from application.data_rights import RightsPolicy
from apps.api.access_control import VerifiedSubject
from apps.api.data_rights_signed import (
    MAX_BUNDLE_RESPONSE,
    RightsBundleScope,
    ShadowLookupUnavailable,
)
from apps.api.signed_supabase_originals import OriginalRef, SignedOriginalsStorage
from apps.api.signed_supabase_rpc import API_KEY
from apps.api.supabase_auth_verifier import (
    HttpsSupabaseUserLookup,
    SupabaseAuthUserVerifier,
)
from apps.api.supabase_config import validate_originals_bucket, validate_project_ref

ALLOWED_PRIVILEGED_RPCS = frozenset({
    "caseproof_reviewed_edition_commit",
    "caseproof_dossier_draft_activate",
    "caseproof_dossier_export_release",
})
ALLOWED_USER_RPCS = frozenset({
    "caseproof_dossier_draft_reserve",
    "caseproof_dossier_export_release",
    "caseproof_rights_current",
    "caseproof_rights_bundle_snapshot",
})

_DRAFT_ACTIVATE_KEYS = frozenset({"p_actor", "p_case", "p_request", "p_sha256", "p_length"})
_EXPORT_RELEASE_KEYS = frozenset({"p_case", "p_action", "p_export", "p_data", "p_actor"})
_SECRET_KEY_RE = re.compile(r"^sb_secret_[A-Za-z0-9_-]{16,512}$")


def validate_service_key(key: str) -> str:
    """Accept only an explicit Supabase service-role credential (never publishable/anon)."""
    if not isinstance(key, str) or not 32 <= len(key) <= 4096 or any(ch.isspace() for ch in key):
        raise ValueError("Invalid CASEPROOF_WRITE_SUPABASE_SERVICE_KEY")
    if key.startswith("sb_publishable_"):
        raise ValueError("Publishable key cannot be used as service-role key")
    if _SECRET_KEY_RE.fullmatch(key):
        return key
    if key.startswith("eyJ"):
        parts = key.split(".")
        if len(parts) != 3 or not all(parts):
            raise ValueError("Malformed service-role JWT")
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        except (ValueError, UnicodeError, binascii.Error):
            raise ValueError("Malformed service-role JWT claims") from None
        if not isinstance(claims, dict) or claims.get("role") != "service_role":
            raise ValueError("JWT credential does not carry service_role claim")
        return key
    raise ValueError("Unsupported service-role key format")


def _canonical_json(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


@dataclass(frozen=True, slots=True)
class SupabaseWriteGateway:
    """Single Supabase egress boundary inside the isolated write-authorizer container."""

    project_ref: str
    bucket: str
    publishable_key: str = field(repr=False)
    service_key: str = field(repr=False)

    def __post_init__(self) -> None:
        validate_project_ref(self.project_ref)
        validate_originals_bucket(self.bucket)
        if not isinstance(self.publishable_key, str) or not API_KEY.fullmatch(self.publishable_key):
            raise ValueError("Invalid CASEPROOF_SUPABASE_PUBLISHABLE_KEY")
        validate_service_key(self.service_key)
        if self.service_key == self.publishable_key:
            raise ValueError("Service-role key must be distinct from publishable key")

    @property
    def host(self) -> str:
        return f"{self.project_ref}.supabase.co"

    def _post_rpc(
        self,
        rpc_name: str,
        payload: dict[str, Any],
        *,
        apikey: str,
        bearer: str | None,
        max_response: int,
        timeout: float,
    ) -> tuple[int, bytes]:
        headers = {
            "apikey": apikey,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cache-Control": "no-store",
        }
        if bearer is not None:
            headers["Authorization"] = "Bearer " + bearer
        conn = http.client.HTTPSConnection(self.host, timeout=timeout)
        try:
            conn.request("POST", "/rest/v1/rpc/" + rpc_name, _canonical_json(payload), headers)
            response = conn.getresponse()
            status = response.status
            raw = response.read(max_response + 1)
        finally:
            conn.close()
        if len(raw) > max_response:
            return 502, b""
        return status, raw

    def verify_user(self, bearer: str) -> VerifiedSubject:
        """Fresh uncached verification against Supabase Auth /auth/v1/user."""
        verifier = SupabaseAuthUserVerifier(
            self.project_ref,
            HttpsSupabaseUserLookup(self.project_ref, self.publishable_key),
        )
        return verifier.verify_bearer(bearer)

    def call_user_rpc(
        self,
        rpc_name: str,
        bearer: str,
        payload: dict[str, Any],
        *,
        max_response: int = 65_536,
        timeout: float = 20.0,
    ) -> tuple[int, bytes]:
        """Call one allowlisted signed-user RPC strictly with publishable key + user JWT."""
        if rpc_name not in ALLOWED_USER_RPCS:
            raise ValueError(f"User RPC not allowlisted: {rpc_name}")
        return self._post_rpc(
            rpc_name,
            payload,
            apikey=self.publishable_key,
            bearer=bearer,
            max_response=max_response,
            timeout=timeout,
        )

    def read_rights_policy(
        self,
        *,
        bearer: str,
        case_id: str,
        document_id: str,
        version_id: str,
    ) -> RightsPolicy | None:
        """Read current ancestor-aware effective rights directly on the pinned project host."""
        for value in (case_id, document_id, version_id):
            try:
                if str(UUID(value)) != value or UUID(value).int == 0:
                    raise ValueError
            except (TypeError, ValueError, AttributeError):
                raise ShadowLookupUnavailable("Invalid source identifier") from None
        try:
            status, raw = self.call_user_rpc(
                "caseproof_rights_current",
                bearer,
                {"p_case": case_id, "p_document": document_id, "p_version": version_id},
                max_response=4096,
                timeout=5.0,
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            raise ShadowLookupUnavailable("Policy lookup unavailable") from None
        if status != 200 or len(raw) > 4096:
            raise ShadowLookupUnavailable("Policy lookup not confirmed")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ShadowLookupUnavailable("Malformed rights projection") from None
        if not isinstance(data, dict):
            raise ShadowLookupUnavailable("Malformed rights projection")
        if data.get("policy_status") == "missing" and set(data) == {"policy_status"}:
            return None
        if data.get("policy_status") != "present":
            raise ShadowLookupUnavailable("Unknown rights policy state")
        version = data.get("policy_version")
        if type(version) is not int or version < 1:
            raise ShadowLookupUnavailable("Malformed policy version")
        if data.get("origin") != "CLIENT_UPLOAD" or data.get("classification") != "CLIENT_CONFIDENTIAL":
            raise ShadowLookupUnavailable("Unsupported classification")
        authorization_present = data.get("authorization_reference_present")
        if type(authorization_present) is not bool:
            raise ShadowLookupUnavailable("Malformed authorization flag")
        permissions: dict[str, bool] = {}
        for field_name in ("process", "indexForSearch", "useAcrossMatters", "export"):
            perm_val = data.get(field_name)
            if type(perm_val) is not bool:
                raise ShadowLookupUnavailable("Malformed permission")
            permissions[field_name] = perm_val
        return RightsPolicy(
            version=version,
            authorization_reference="recorded" if authorization_present else None,
            permissions=permissions,
            classification=data["classification"],
            origin=data["origin"],
        )

    def read_rights_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[tuple[str, str]],
    ) -> tuple[RightsPolicy | None, ...]:
        """One fresh authenticated policy snapshot, never a service-role read."""
        scope = RightsBundleScope.bind(case_id, sources)
        if not isinstance(bearer, str) or not 0 < len(bearer) <= 8192 or "\r" in bearer or "\n" in bearer:
            raise ShadowLookupUnavailable("Invalid signed identity")
        try:
            status, raw = self.call_user_rpc(
                "caseproof_rights_bundle_snapshot", bearer, scope.payload(),
                max_response=MAX_BUNDLE_RESPONSE, timeout=5.0,
            )
        except (OSError, TimeoutError, http.client.HTTPException):
            raise ShadowLookupUnavailable("Policy lookup unavailable") from None
        if status != 200:
            raise ShadowLookupUnavailable("Policy lookup not confirmed")
        return scope.decode(raw)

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
        """Independently read and digest-verify the private original via signed-user Storage."""
        storage = SignedOriginalsStorage(
            self.publishable_key,
            project_ref=self.project_ref,
            bucket=self.bucket,
            timeout_seconds=20.0,
        )
        ref = OriginalRef(
            org_id=UUID(org_id),
            case_id=UUID(case_id),
            document_id=UUID(document_id),
            version_id=UUID(version_id),
            sha256_hex=expected_sha256,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        raw = storage.get_verified(ref, bearer)
        if len(raw) != expected_byte_length:
            raise ValueError("storage_byte_length_mismatch")

    def call_privileged_rpc(
        self,
        rpc_name: str,
        payload: dict[str, Any],
        *,
        max_response: int = 16_000_000,
        timeout: float = 60.0,
    ) -> tuple[int, bytes]:
        """Execute strictly one allowlisted privileged RPC with validated parameter shape."""
        if rpc_name not in ALLOWED_PRIVILEGED_RPCS:
            raise ValueError(f"Privileged RPC not allowlisted: {rpc_name}")
        if rpc_name == "caseproof_reviewed_edition_commit":
            if set(payload) != {"p_actor", "p_case", "p_brief", "p_request", "p_parent", "p_child", "p_serial"}:
                raise ValueError("unexpected edition choice parameters")
        elif rpc_name == "caseproof_dossier_draft_activate":
            if set(payload.keys()) != _DRAFT_ACTIVATE_KEYS:
                raise ValueError("Unexpected parameters for caseproof_dossier_draft_activate")
        elif rpc_name == "caseproof_dossier_export_release":
            if set(payload.keys()) != _EXPORT_RELEASE_KEYS or payload.get("p_action") != "release":
                raise ValueError("caseproof_dossier_export_release allows p_action='release' only")
        return self._post_rpc(
            rpc_name,
            payload,
            apikey=self.service_key,
            bearer=self.service_key if self.service_key.startswith("eyJ") else None,
            max_response=max_response,
            timeout=timeout,
        )
