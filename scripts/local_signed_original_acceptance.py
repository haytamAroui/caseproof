"""Synthetic Auth/Storage acceptance for a caller-owned disposable Supabase stack.

No hosted target, production libraries, UI route or new policy. The owner of
the isolated stack must dispose of it, including volumes, in its own finally
block even if the outcome of an HTTP mutation is unknown.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from apps.api.signed_supabase_originals import BUCKET, OriginalRef

_FIXTURE = b"CaseProof isolated local storage acceptance fixture.\n"
_MAX_READ = 64 * 1024
_KEY = re.compile(r"[A-Za-z0-9._-]{20,8192}")
_HTTP_PATH = re.compile(r"/(?:auth|rest|storage)/v1/[A-Za-z0-9._/?=&-]+")


class LocalSignedAcceptanceFailure(RuntimeError):
    """Sanitized failure, without credentials or backend bodies."""


@dataclass(frozen=True, slots=True)
class LocalStackEndpoint:
    port: int
    publishable: str = field(repr=False)
    admin: str = field(repr=False)

    @classmethod
    def from_owned_cli_status(cls, status: dict[str, Any]) -> LocalStackEndpoint:
        """Accept only actual CLI-style credentials from a disposable profile.

        The caller, not this parser, establishes stack ownership. This
        function must not be used to approve or reuse an arbitrary local DB.
        """
        raw = status.get("API_URL")
        if not isinstance(raw, str):
            raise LocalSignedAcceptanceFailure("loopback API URL required")
        try:
            url = urlsplit(raw)
            port = url.port
        except ValueError:
            raise LocalSignedAcceptanceFailure("loopback API URL required") from None
        if port is None or raw != f"http://127.0.0.1:{port}":
            raise LocalSignedAcceptanceFailure("loopback API URL required")
        publishable = status.get("PUBLISHABLE_KEY") or status.get("ANON_KEY")
        admin = status.get("SECRET_KEY") or status.get("SERVICE_ROLE_KEY")
        if not isinstance(publishable, str) or not isinstance(admin, str):
            raise LocalSignedAcceptanceFailure("local CLI keys required")
        return cls(port, publishable, admin)

    def __post_init__(self) -> None:
        if (
            type(self.port) is not int or not 1024 <= self.port <= 65535
            or not isinstance(self.publishable, str) or not isinstance(self.admin, str)
            or not _KEY.fullmatch(self.publishable) or not _KEY.fullmatch(self.admin)
            or self.publishable == self.admin
            or not self.publishable.startswith(("sb_publishable_", "eyJ"))
            or not self.admin.startswith(("sb_secret_", "eyJ"))
        ):
            raise LocalSignedAcceptanceFailure("local stack configuration rejected")

    def request(
        self, method: str, path: str, *, payload: bytes | None = None,
        session: str | None = None, admin: bool = False, media: str = "application/json",
    ) -> tuple[int, bytes]:
        # HTTPConnection does not follow redirects or consult proxy settings.
        if (
            method not in {"GET", "POST", "DELETE"} or not _HTTP_PATH.fullmatch(path)
            or ".." in path or "//" in path or (session is not None and not _KEY.fullmatch(session))
            or (admin and session is not None)
        ):
            raise LocalSignedAcceptanceFailure("local request refused")
        key = self.admin if admin else self.publishable
        headers = {"apikey": key, "Content-Type": media, "Cache-Control": "no-store", "x-upsert": "false"}
        if session is not None or key.startswith("eyJ"):
            headers["Authorization"] = "Bearer " + (session if session is not None else key)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read(_MAX_READ + 1)
        except (OSError, http.client.HTTPException):
            raise LocalSignedAcceptanceFailure("local acceptance transport unavailable") from None
        finally:
            conn.close()
        if len(raw) > _MAX_READ or 300 <= response.status < 400:
            raise LocalSignedAcceptanceFailure("local acceptance response refused")
        return response.status, raw


def _json_post(
    endpoint: LocalStackEndpoint, path: str, body: dict[str, object], *,
    session: str | None = None, admin: bool = False,
) -> dict[str, Any]:
    code, raw = endpoint.request("POST", path, payload=json.dumps(body).encode(), session=session, admin=admin)
    if code not in (200, 201):
        raise LocalSignedAcceptanceFailure("local acceptance operation refused")
    try:
        val = json.loads(raw)
    except (ValueError, UnicodeError):
        raise LocalSignedAcceptanceFailure("invalid local acceptance response") from None
    if not isinstance(val, dict):
        raise LocalSignedAcceptanceFailure("invalid local acceptance response")
    return val


def _identity(value: object) -> str:
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise LocalSignedAcceptanceFailure("missing local fixture identity") from None


def _user(endpoint: LocalStackEndpoint, email: str, password: str) -> str:
    result = _json_post(endpoint, "/auth/v1/admin/users", {
        "email": email, "password": password, "email_confirm": True,
    }, admin=True)
    return _identity(result.get("id"))


def _session(endpoint: LocalStackEndpoint, email: str, password: str, user: str) -> str:
    result = _json_post(endpoint, "/auth/v1/token?grant_type=password", {"email": email, "password": password})
    token = result.get("access_token")
    public_user = result.get("user")
    if (
        not isinstance(token, str) or not _KEY.fullmatch(token)
        or not isinstance(public_user, dict) or _identity(public_user.get("id")) != user
    ):
        raise LocalSignedAcceptanceFailure("signed session identity mismatch")
    return token


def exercise_local_signed_original(endpoint: LocalStackEndpoint) -> dict[str, bool]:
    """Run only inside a newly started, unlinked disposable profile.

    Exercise existing tracked SQL and Storage policy with real signed users.
    This is not a claim-review, source replacement, export or release test.
    """
    run = uuid4()
    credentials = [
        (f"caseproof-{run.hex}-{role}@example.invalid", secrets.token_urlsafe(32))
        for role in ("owner", "ungranted", "foreign")
    ]
    owner, guest, foreign = [_user(endpoint, *creds) for creds in credentials]
    owner_token, guest_token, foreign_token = [
        _session(endpoint, *creds, actor)
        for creds, actor in zip(credentials, (owner, guest, foreign), strict=True)
    ]
    setup = _json_post(endpoint, "/rest/v1/rpc/caseproof_dev_journey_setup", {
        "p_run": str(run), "p_owner": owner, "p_guest": guest, "p_foreign": foreign,
    }, admin=True)
    org = _identity(setup.get("org_id"))
    rpc = "/rest/v1/rpc/caseproof_dev_journey"
    created = _json_post(endpoint, rpc, {
        "p_action": "create", "p_request": str(uuid4()),
        "p_data": {"org_id": org, "name": "Synthetic local private Storage fixture"},
    }, session=owner_token)
    case = _identity(created.get("case_id"))
    sha = hashlib.sha256(_FIXTURE).hexdigest()
    registration = _json_post(endpoint, rpc, {
        "p_action": "register", "p_case": case, "p_request": str(uuid4()),
        "p_data": {"filename": "synthetic.txt", "sha256": sha,
                   "byte_length": len(_FIXTURE), "media_type": "text/plain"},
    }, session=owner_token)
    ref = OriginalRef(
        UUID(org), UUID(case), UUID(_identity(registration.get("document_id"))),
        UUID(_identity(registration.get("version_id"))), sha, "text/plain",
    )
    obj = f"/storage/v1/object/{BUCKET}/{ref.path}"
    private = f"/storage/v1/object/authenticated/{BUCKET}/{ref.path}"
    uploaded, _ = endpoint.request("POST", obj, payload=_FIXTURE, session=owner_token, media="text/plain")
    if uploaded not in (200, 201):
        raise LocalSignedAcceptanceFailure("signed local original upload refused")

    def read(bearer: str | None) -> tuple[int, bytes]:
        return endpoint.request("GET", private + "?cacheNonce=" + secrets.token_hex(16), session=bearer)

    status, original = read(owner_token)
    if status != 200 or hashlib.sha256(original).hexdigest() != sha:
        raise LocalSignedAcceptanceFailure("signed local original readback mismatch")
    for session in (None, guest_token, foreign_token):
        status, _ = read(session)
        if status not in (400, 401, 403, 404):
            raise LocalSignedAcceptanceFailure("private local original was not denied")
    revoked, raw = endpoint.request("POST", "/rest/v1/rpc/caseproof_dev_journey_revoke", admin=True, payload=json.dumps({
        "p_run": str(run), "p_owner": owner, "p_case": case,
    }).encode())
    if revoked != 200 or raw.strip() != b"true":
        raise LocalSignedAcceptanceFailure("local fixture grant revocation failed")
    fresh = _session(endpoint, *credentials[0], owner)
    if any(read(bearer)[0] not in (400, 401, 403, 404) for bearer in (owner_token, fresh)):
        raise LocalSignedAcceptanceFailure("local revocation did not deny original read")
    return {
        "signed_original_readback": True,
        "anonymous_ungranted_and_foreign_denied": True,
        "same_and_fresh_session_denied_after_revocation": True,
    }
