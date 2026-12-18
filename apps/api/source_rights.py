"""Signed source-rights step for the Web intake.

The installed dossier snapshot trigger refuses to write a snapshot for a source
version that carries no `process` rights policy, and only the signed
`caseproof_rights_manage` RPC may append one. Until now the official Web intake
had no way to take that step, so on a project where the private enforcement
control is on, a Web-imported matter could be imported and confirmed and then
fail at the end of the first check with an opaque refusal.

This module is a thin, caller-scoped client for the two already-installed RPCs:

- `caseproof_rights_current` reads the latest policy projection for one exact
  source version (it never returns the firm authorization text);
- `caseproof_rights_manage` appends a policy version, and decides for itself who
  may do so: the caller must be the matter's creator and hold `rights:manage` on
  the organization membership and the matter grant.

Nothing here grants a permission, relaxes a guard or writes a table directly. A
caller without `rights:manage` is refused by the database and that refusal is
reported to the client as a neutral "not recorded", with no object identity.
"""

from __future__ import annotations

import http.client
import json
from typing import Any, Protocol

from apps.api.access_control import AccessFailure, AccessRejected

RIGHTS_SCHEMA = "caseproof-workspace-source-rights-v1"
MAX_REFERENCE = 256


class RightsTransport(Protocol):
    def call(self, path: str, bearer: str, body: dict[str, Any]) -> tuple[int, bytes]: ...


class PostgrestTransport:
    """One PostgREST RPC call under the caller's own signed bearer."""

    def __init__(self, host: str, key: str) -> None:
        self.host, self.key = host, key

    def call(self, path: str, bearer: str, body: dict[str, Any]) -> tuple[int, bytes]:
        connection = http.client.HTTPSConnection(self.host, timeout=30)
        try:
            connection.request(
                "POST",
                path,
                json.dumps(body, sort_keys=True, separators=(",", ":")).encode(),
                {
                    "apikey": self.key,
                    "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            response = connection.getresponse()
            return response.status, response.read(65537)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            connection.close()


def _payload(status: int, raw: bytes) -> dict[str, Any]:
    if status != 200 or len(raw) > 65536:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeError):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
    if not isinstance(parsed, dict):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    return parsed


class SourceRights:
    """Read the policy projection and append the processing policy per source."""

    def __init__(self, transport: RightsTransport) -> None:
        self.transport = transport

    def current(self, bearer: str, case: str, document: str, version: str) -> dict[str, Any]:
        status, raw = self.transport.call(
            "/rest/v1/rpc/caseproof_rights_current",
            bearer,
            {"p_case": case, "p_document": document, "p_version": version},
        )
        if status in (400, 401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return _payload(status, raw)

    def record(
        self,
        bearer: str,
        *,
        case: str,
        document: str,
        version: str,
        expected_version: int,
        request_id: str,
        authorization_reference: str,
    ) -> dict[str, Any]:
        status, raw = self.transport.call(
            "/rest/v1/rpc/caseproof_rights_manage",
            bearer,
            {
                "p_case": case,
                "p_document": document,
                "p_version": version,
                "p_expected_version": expected_version,
                "p_request": request_id,
                "p_policy": {
                    "origin": "CLIENT_UPLOAD",
                    "classification": "CLIENT_CONFIDENTIAL",
                    "process": True,
                    # Least privilege at intake: export and search rights are a
                    # separate, later decision, never a side effect of importing.
                    "export": False,
                    "indexForSearch": False,
                    "useAcrossMatters": False,
                    "authorization_reference": authorization_reference,
                },
            },
        )
        if status in (400, 401, 403, 404):
            # Either the caller is not this matter's rights manager or the
            # version moved under the write. Both are "not recorded" to the
            # browser, with nothing about the object.
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)
        return _payload(status, raw)

    def status(
        self, bearer: str, case: str, sources: list[dict[str, Any]]
    ) -> tuple[bool, int]:
        """Whether every active source version carries a process policy."""
        missing = 0
        for row in sources:
            current = self.current(bearer, case, row["document_id"], row["version_id"])
            if not (current.get("policy_status") == "present" and current.get("process") is True):
                missing += 1
        return missing == 0, missing

    def record_all(
        self,
        bearer: str,
        *,
        case: str,
        sources: list[dict[str, Any]],
        request_id: str,
        authorization_reference: str,
    ) -> int:
        """Append the processing policy for each source that still lacks one.

        The per-source request id is derived from the caller's request id, so a
        retried command replays the same policy version instead of appending a
        second one.
        """
        from uuid import UUID, uuid5

        namespace = UUID(case)
        recorded = 0
        for row in sources:
            current = self.current(bearer, case, row["document_id"], row["version_id"])
            if current.get("policy_status") == "present" and current.get("process") is True:
                continue
            expected = int(current.get("policy_version") or 0)
            self.record(
                bearer,
                case=case,
                document=row["document_id"],
                version=row["version_id"],
                expected_version=expected,
                request_id=str(uuid5(namespace, f"{row['version_id']}:{request_id}")),
                authorization_reference=authorization_reference,
            )
            recorded += 1
        return recorded
