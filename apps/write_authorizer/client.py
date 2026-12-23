"""Internal client used by the packaged API container to invoke write-authorizer."""
from __future__ import annotations

import http.client
import json
from typing import Any, Protocol

from fastapi import HTTPException

from apps.api.access_control import AccessFailure, AccessRejected
from apps.write_authorizer.signing import (
    sign_write_request,
    validate_internal_authorizer_url,
    validate_shared_hmac_secret,
)

DRAFT_ACTIVATE_PATH = "/v1/writes/draft-activate"
EXPORT_RELEASE_PATH = "/v1/writes/export-release"
_MAX_RESPONSE_BYTES = 16_000_000


class WriteAuthorizerPort(Protocol):
    def edition_choose(self, *, bearer: str, payload: dict[str, Any]) -> dict[str, Any]: ...

    def draft_activate(
        self,
        *,
        bearer: str,
        case_id: str,
        request_id: str,
        command_sha256: str,
        original_sha256: str,
        byte_length: int,
    ) -> dict[str, Any]: ...

    def export_release(
        self,
        *,
        bearer: str,
        case_id: str,
        release_id: str,
        manifest: dict[str, Any],
        human_decisions: list[dict[str, Any]],
        contents: dict[str, str],
    ) -> dict[str, Any]: ...


class RemoteWriteAuthorizerClient:
    """Zero-retry signed HTTP(S) client targeting the isolated write-authorizer service."""

    def __init__(
        self,
        base_url: str,
        hmac_secret: str,
        *,
        timeout_seconds: float = 65.0,
    ) -> None:
        self._scheme, self._host, self._port = validate_internal_authorizer_url(base_url)
        self._hmac_secret = validate_shared_hmac_secret(hmac_secret)
        if not 0.5 <= timeout_seconds <= 120.0:
            raise ValueError("invalid write authorizer timeout")
        self._timeout = timeout_seconds

    def edition_choose(self, *, bearer: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/v1/writes/reviewed-edition-choice", payload, bearer=bearer)

    def _post(self, path: str, payload: dict[str, Any], *, bearer: str) -> dict[str, Any]:
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        try:
            signed_headers = sign_write_request(
                secret=self._hmac_secret,
                method="POST",
                path=path,
                body=body,
                user_bearer=bearer,
            )
        except ValueError:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED) from None
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cache-Control": "no-store",
            **signed_headers,
        }
        conn: http.client.HTTPConnection | http.client.HTTPSConnection
        if self._scheme == "https":
            conn = http.client.HTTPSConnection(self._host, self._port, timeout=self._timeout)
        else:
            conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        try:
            conn.request("POST", path, body=body, headers=headers)
            response = conn.getresponse()
            status = response.status
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except (OSError, TimeoutError, http.client.HTTPException):
            # Never auto-retry a consequential write whose network outcome is unknown.
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            conn.close()

        if status == 401:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        if status == 403:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status == 412:
            raise HTTPException(412, "snapshot is stale")
        if status == 409:
            raise HTTPException(409, "stale write or idempotency conflict")
        if status != 200 or len(raw) > _MAX_RESPONSE_BYTES:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def draft_activate(
        self,
        *,
        bearer: str,
        case_id: str,
        request_id: str,
        command_sha256: str,
        original_sha256: str,
        byte_length: int,
    ) -> dict[str, Any]:
        return self._post(
            DRAFT_ACTIVATE_PATH,
            {
                "case_id": case_id,
                "request_id": request_id,
                "command_sha256": command_sha256,
                "original_sha256": original_sha256,
                "byte_length": byte_length,
            },
            bearer=bearer,
        )

    def export_release(
        self,
        *,
        bearer: str,
        case_id: str,
        release_id: str,
        manifest: dict[str, Any],
        human_decisions: list[dict[str, Any]],
        contents: dict[str, str],
    ) -> dict[str, Any]:
        return self._post(
            EXPORT_RELEASE_PATH,
            {
                "case_id": case_id,
                "release_id": release_id,
                "manifest": manifest,
                "human_decisions": human_decisions,
                "contents": contents,
            },
            bearer=bearer,
        )
