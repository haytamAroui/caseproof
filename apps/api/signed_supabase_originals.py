"""Signed-user HTTPS transport for immutable originals in CaseProof-dev.

Supabase Auth issues the bearer. Storage enforces exact case/document/version
scope through reviewed storage.objects policies; no service role, owner DB key,
tenant header, upsert or signed URL. All errors are sanitized. This is a
transport, not an ingestion/ledger approval service.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import secrets
from dataclasses import dataclass, field
from urllib.parse import quote
from uuid import UUID

from application.capacity_envelope import MAX_SOURCE_BYTES
from apps.api.supabase_config import (
    originals_bucket,
    supabase_host,
    supabase_project_ref,
    validate_originals_bucket,
)

BUCKET = originals_bucket()
PROJECT_REF = supabase_project_ref()
MAX_BYTES = MAX_SOURCE_BYTES
MIME = frozenset({
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
    "image/png",
    "image/jpeg",
})
DIGEST = re.compile(r"^[0-9a-f]{64}$")
API_KEY = re.compile(r"^sb_publishable_[A-Za-z0-9_-]+$")


class PrivateStorageFailure(RuntimeError):
    """No backend response bodies/identities/paths in exception messages."""


class PrivateStorageDenied(PrivateStorageFailure):
    pass


class PrivateObjectNotVisible(PrivateStorageDenied):
    """Object GET only: missing and an object masked by the store are indistinguishable."""


class PrivateStorageExists(PrivateStorageFailure):
    pass


class PrivateStorageOutcomeUnknown(PrivateStorageFailure):
    pass


RETRYABLE_READ_IO = (TimeoutError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError,
                     http.client.RemoteDisconnected, http.client.IncompleteRead)


class PrivateReadTemporarilyUnavailable(PrivateStorageOutcomeUnknown):
    """Only transport/timeouts or 502/503/504 while reading; never a write outcome."""


class PrivateStorageIntegrityError(PrivateStorageFailure):
    pass


_MAX_STORAGE_ERROR = 2048


def _object_error(raw: bytes, *, missing: bool) -> bool:
    """Match only documented modern or legacy Storage object errors, never the outer 400 alone."""
    if not raw or len(raw) > _MAX_STORAGE_ERROR:
        return False
    try:
        info = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        return False
    if not isinstance(info, dict):
        return False
    expected_status = 404 if missing else 409
    if "code" in info:
        return (info["code"] in (("NoSuchKey",) if missing else ("KeyAlreadyExists", "ResourceAlreadyExists"))
                and info.get("statusCode") in (None, expected_status, str(expected_status)))
    return (info.get("statusCode") in (expected_status, str(expected_status))
            and (info.get("error") == "not_found" and info.get("message") == "Object not found" if missing
                 else info.get("error") in (None, "Duplicate") and info.get("message") == "The resource already exists"))


@dataclass(frozen=True, slots=True)
class OriginalRef:
    org_id: UUID
    case_id: UUID
    document_id: UUID
    version_id: UUID
    sha256_hex: str
    content_type: str

    def __post_init__(self) -> None:
        for field_name in ("org_id", "case_id", "document_id", "version_id"):
            if not isinstance(getattr(self, field_name), UUID):
                raise ValueError("Exact UUID original reference required")
        if not isinstance(self.sha256_hex, str) or not DIGEST.fullmatch(self.sha256_hex):
            raise ValueError("Canonical SHA-256 required")
        if self.content_type not in MIME:
            raise ValueError("Unsupported original MIME")

    @property
    def path(self) -> str:
        return "/".join((
            str(self.org_id), str(self.case_id),
            str(self.document_id), str(self.version_id), self.sha256_hex,
        ))


@dataclass(frozen=True, slots=True)
class SignedOriginalsStorage:
    publishable_key: str = field(repr=False)
    timeout_seconds: float = 12.0
    project_ref: str | None = None
    bucket: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.publishable_key, str) or not API_KEY.fullmatch(
            self.publishable_key
        ):
            raise ValueError("Use a Supabase publishable key, never a service key")
        if not 0.1 <= self.timeout_seconds <= 30.0:
            raise ValueError("Invalid storage timeout")
        if self.project_ref is not None:
            supabase_host(self.project_ref)
        if self.bucket is not None:
            validate_originals_bucket(self.bucket)

    def _request(
        self, method: str, ref: OriginalRef, bearer: str, payload: bytes | None,
    ) -> tuple[int, bytes]:
        if (
            not isinstance(bearer, str) or not bearer or len(bearer) > 8192
            or any(ch in bearer for ch in "\r\n")
            or method not in ("POST", "GET")
        ):
            raise ValueError("Invalid signed-user Storage request")
        active_bucket = originals_bucket()
        if self.bucket is not None and self.bucket != active_bucket:
            raise ValueError("Storage bucket conflicts with configured target")
        prefix = "/storage/v1/object/authenticated/" if method == "GET" else "/storage/v1/object/"
        path = prefix + active_bucket + "/" + quote(ref.path, safe="/")
        if method == "GET":
            # Cloudflare's private-object CDN can replay a prior success for
            # this user's same URL after a matter-grant revocation.
            # A fresh nonce forces an origin authorization check per read.
            # No sensitive identifier or JWT is included in this query value.
            path += "?cacheNonce=" + secrets.token_hex(16)
        conn = http.client.HTTPSConnection(
            supabase_host(self.project_ref), timeout=self.timeout_seconds,
        )
        headers = {
            "apikey": self.publishable_key,
            "Authorization": "Bearer " + bearer,
            "Cache-Control": "no-store",
            "Accept": "application/octet-stream",
        }
        if method == "POST":
            headers["Content-Type"] = ref.content_type
            headers["x-upsert"] = "false"
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            status = response.status
            # A known refusal cannot be made retryable by a partial/slow body.
            # Only these ambiguous outer statuses use a bounded, never-logged
            # structured discriminator. Truncation or malformed data is denial.
            if status == 400 or (status == 404 and method == "GET"):
                try:
                    raw = response.read(_MAX_STORAGE_ERROR + 1)
                except (OSError, http.client.HTTPException):
                    raw = b""
            elif (method == "GET" and status != 200) or status >= 400:
                raw = b""
            else:
                raw = response.read(MAX_BYTES + 1)
        except (OSError, http.client.HTTPException) as exc:
            if method == "GET" and isinstance(exc, RETRYABLE_READ_IO):
                raise PrivateReadTemporarilyUnavailable("Private read unavailable") from None
            raise PrivateStorageOutcomeUnknown("Storage network outcome unknown") from None
        finally:
            conn.close()
        if len(raw) > MAX_BYTES:
            raise PrivateStorageFailure("Oversized Storage response")
        return status, raw

    def put_once(self, ref: OriginalRef, bearer: str, payload: bytes) -> None:
        if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_BYTES:
            raise ValueError("Original size outside allowed bounds")
        if hashlib.sha256(payload).hexdigest() != ref.sha256_hex:
            raise PrivateStorageIntegrityError("Original SHA-256 mismatch")
        status, body = self._request("POST", ref, bearer, payload)
        if status in (200, 201):
            return
        if status == 409 or (status == 400 and _object_error(body, missing=False)):
            raise PrivateStorageExists("Original already exists; no overwrite") from None
        if status in (400, 401, 403, 404, 422):
            raise PrivateStorageDenied("Storage rejected private original") from None
        raise PrivateStorageOutcomeUnknown("Storage write outcome unverified") from None

    def get_verified(self, ref: OriginalRef, bearer: str) -> bytes:
        status, body = self._request("GET", ref, bearer, None)
        if status in (400, 404) and _object_error(body, missing=True):
            # Supabase can hide a missing or masked object. This is not a
            # positive absence proof and must never authorize an overwrite.
            raise PrivateObjectNotVisible("Original unavailable to signed user") from None
        if status in (400, 401, 403, 404):
            raise PrivateStorageDenied("Original unavailable to signed user") from None
        if status in (502, 503, 504):
            raise PrivateReadTemporarilyUnavailable("Private read unavailable") from None
        if status != 200:
            raise PrivateStorageOutcomeUnknown("Storage read outcome unverified") from None
        if not 0 < len(body) <= MAX_BYTES:
            raise PrivateStorageIntegrityError("Empty or oversized original") from None
        if hashlib.sha256(body).hexdigest() != ref.sha256_hex:
            raise PrivateStorageIntegrityError("Stored original checksum mismatch") from None
        return body
