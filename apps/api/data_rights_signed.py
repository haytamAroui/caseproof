"""Signed, read-only PostgREST projection for rights shadow observation.

Only sanitized decision inputs are returned. No service key, direct private table
grants, bearer logging or policy mutation. Call after existing source authorization.
"""
from __future__ import annotations

import http.client
import json
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from application.capacity_envelope import MAX_SOURCE_COUNT
from application.data_rights import RightsPolicy
from apps.api.supabase_config import supabase_host

PROJECT_HOST = supabase_host()

MAX_RESPONSE = 4096
# Each of at most 52 rows has two UUIDs and the minimal effective policy.
# No raw policy history, reference text, or personnel identity is returned.
MAX_BUNDLE_RESPONSE = 32768
_PERMISSIONS = ("process", "indexForSearch", "useAcrossMatters", "export")
_PRESENT_FIELDS = {
    "policy_status", "policy_version", "origin", "classification",
    "authorization_reference_present", *_PERMISSIONS,
}


class ShadowLookupUnavailable(Exception):
    """Observation was unavailable; must never affect the original response."""


def _canonical_uuid(value: str) -> str:
    try:
        if str(UUID(value)) != value or UUID(value).int == 0:
            raise ValueError
    except (TypeError, ValueError, AttributeError) as exc:
        raise ShadowLookupUnavailable("Invalid source identifier") from exc
    return value


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _policy(data: object, *, exact: bool = False) -> RightsPolicy | None:
    if not isinstance(data, dict):
        raise ShadowLookupUnavailable("Malformed shadow projection")
    if data.get("policy_status") == "missing" and set(data) == {"policy_status"}:
        return None
    if data.get("policy_status") != "present":
        raise ShadowLookupUnavailable("Unknown shadow policy state")
    if exact and set(data) != _PRESENT_FIELDS:
        raise ShadowLookupUnavailable("Malformed bundle policy projection")
    version = data.get("policy_version")
    if type(version) is not int or version < 1:
        raise ShadowLookupUnavailable("Malformed policy version")
    if data.get("origin") != "CLIENT_UPLOAD" or data.get("classification") != "CLIENT_CONFIDENTIAL":
        raise ShadowLookupUnavailable("Unsupported classification")
    authorization_present = data.get("authorization_reference_present")
    if type(authorization_present) is not bool:
        raise ShadowLookupUnavailable("Malformed authorization flag")
    permissions = {}
    for field in _PERMISSIONS:
        value = data.get(field)
        if type(value) is not bool:
            raise ShadowLookupUnavailable("Malformed permission")
        permissions[field] = value
    return RightsPolicy(
        version=version,
        authorization_reference="recorded" if authorization_present else None,
        permissions=permissions,
        classification=data["classification"],
        origin=data["origin"],
    )


@dataclass(frozen=True, slots=True)
class SignedRightsPolicyReader:
    publishable_key: str
    timeout_seconds: float = 3.0

    def __post_init__(self) -> None:
        if not self.publishable_key.startswith("sb_publishable_") or not 0.1 <= self.timeout_seconds <= 10:
            raise ValueError("Invalid rights shadow transport")

    def read(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str,
    ) -> RightsPolicy | None:
        data = self._request(
            bearer=bearer, path="/rest/v1/rpc/caseproof_rights_current",
            payload={"p_case": _canonical_uuid(case_id), "p_document": _canonical_uuid(document_id),
                     "p_version": _canonical_uuid(version_id)}, max_response=MAX_RESPONSE,
        )
        # The single-source legacy projection includes parent versions, which
        # are not decision inputs. Preserve its existing response contract.
        return _policy(data)

    def read_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[tuple[str, str]],
    ) -> tuple[RightsPolicy | None, ...]:
        """One signed read-only statement snapshot of all requested policies.

        The exact ordered scope is server-resolved by the caller. Every lookup
        is fresh: a failed/missing RPC is unavailable, never a reason to fan
        out into the legacy single-source requests or reuse a previous result.
        """
        case = _canonical_uuid(case_id)
        if not isinstance(sources, Sequence) or not 0 < len(sources) <= MAX_SOURCE_COUNT:
            raise ShadowLookupUnavailable("Invalid rights bundle size")
        requested: list[dict[str, str]] = []
        found: set[str] = set()
        for pair in sources:
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise ShadowLookupUnavailable("Invalid source identity")
            document, version = pair
            document, version = _canonical_uuid(document), _canonical_uuid(version)
            if version in found:
                raise ShadowLookupUnavailable("Duplicate source version")
            found.add(version)
            requested.append({"document_id": document, "version_id": version})
        data = self._request(
            bearer=bearer, path="/rest/v1/rpc/caseproof_rights_bundle_snapshot",
            payload={"p_case": case, "p_sources": requested},
            max_response=MAX_BUNDLE_RESPONSE, exact_json=True,
        )
        if (
            not isinstance(data, dict) or set(data) != {"case_id", "sources"}
            or data["case_id"] != case or not isinstance(data["sources"], list)
            or len(data["sources"]) != len(requested)
        ):
            raise ShadowLookupUnavailable("Unbound rights bundle projection")
        policies: list[RightsPolicy | None] = []
        for row, identity in zip(data["sources"], requested, strict=True):
            if (
                not isinstance(row, dict) or set(row) != {"document_id", "version_id", "policy"}
                or row["document_id"] != identity["document_id"]
                or row["version_id"] != identity["version_id"]
            ):
                raise ShadowLookupUnavailable("Unbound rights bundle row")
            policies.append(_policy(row["policy"], exact=True))
        return tuple(policies)

    def _request(
        self, *, bearer: str, path: str, payload: dict[str, object],
        max_response: int, exact_json: bool = False,
    ) -> object:
        if not isinstance(bearer, str) or not 0 < len(bearer) <= 8192 or "\r" in bearer or "\n" in bearer:
            raise ShadowLookupUnavailable("Invalid signed identity")
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        conn = http.client.HTTPSConnection(supabase_host(), timeout=self.timeout_seconds)
        try:
            conn.request(
                "POST", path, body=body,
                headers={
                    "apikey": self.publishable_key,
                    "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            response = conn.getresponse()
            status = response.status
            raw = response.read(max_response + 1) if status == 200 else b""
        except (OSError, TimeoutError, http.client.HTTPException) as exc:
            raise ShadowLookupUnavailable("Policy lookup unavailable") from exc
        finally:
            conn.close()
        if status != 200 or len(raw) > max_response:
            raise ShadowLookupUnavailable("Policy lookup not confirmed")
        try:
            if exact_json:
                return json.loads(raw, object_pairs_hook=_unique_json_fields)
            return json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise ShadowLookupUnavailable("Malformed shadow projection") from exc
