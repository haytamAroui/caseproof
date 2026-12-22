"""Request signing, replay protection, and idempotency helpers for write-authorizer."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from ipaddress import ip_address
from urllib.parse import urlsplit

PROTOCOL_VERSION = "caseproof-write-auth-v1"
HEADER_USER_BEARER = "x-caseproof-user-bearer"
HEADER_TIMESTAMP = "x-caseproof-write-timestamp"
HEADER_NONCE = "x-caseproof-write-nonce"
HEADER_BODY_SHA256 = "x-caseproof-write-body-sha256"
HEADER_SIGNATURE = "x-caseproof-write-signature"
HEADER_AUDIT_HASH = "x-caseproof-write-audit-hash"

MAX_CLOCK_SKEW_SECONDS = 30
NONCE_TTL_SECONDS = 90
MAX_NONCE_CACHE_SIZE = 10_000
MAX_OPERATION_CACHE_SIZE = 4_096

NONCE_RE = re.compile(r"^[0-9a-f]{32,64}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
TIMESTAMP_RE = re.compile(r"^[1-9][0-9]{8,11}$")
_SINGLE_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_INTERNAL_DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:internal|local)$")


def validate_shared_hmac_secret(secret: str, name: str = "CASEPROOF_WRITE_AUTH_HMAC_SECRET") -> str:
    """Require a dedicated high-entropy shared HMAC secret distinct from Supabase/JWT tokens."""
    if (
        not isinstance(secret, str)
        or not 32 <= len(secret) <= 256
        or any(ch.isspace() for ch in secret)
        or secret.startswith(("sb_", "eyJ"))
    ):
        raise ValueError(f"{name} must be a dedicated secret (>=32 chars)")
    return secret


def validate_internal_authorizer_url(url: str) -> tuple[str, str, int]:
    """Validate that a write-authorizer URL targets an internal-only HTTP(S) endpoint."""
    if not isinstance(url, str) or not url or any(ch.isspace() for ch in url):
        raise ValueError("invalid write authorizer URL")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("write authorizer URL must use http or https")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("write authorizer URL must not include credentials")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("write authorizer URL must not include path, query, or fragment")
    host = parsed.hostname
    if not host:
        raise ValueError("write authorizer URL missing host")
    try:
        ip = ip_address(host)
    except ValueError:
        lower = host.lower()
        if not (
            _SINGLE_LABEL_RE.fullmatch(lower)
            or (len(lower) <= 253 and _INTERNAL_DOMAIN_RE.fullmatch(lower))
        ):
            raise ValueError("write authorizer URL must target an internal host") from None
        canonical_host = lower
    else:
        if ip.is_unspecified or ip.is_multicast or not (
            ip.is_loopback or (ip.is_private and not ip.is_reserved)
        ):
            raise ValueError("write authorizer URL must target a loopback or private IP")
        canonical_host = str(ip)
    try:
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise ValueError("invalid write authorizer URL port") from None
    if not 1 <= port <= 65535:
        raise ValueError("invalid write authorizer URL port")
    return parsed.scheme, canonical_host, port


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_signing_payload(
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body_sha256: str,
    bearer_sha256: str,
) -> bytes:
    """Build the domain-separated canonical envelope bound by HMAC-SHA256."""
    return "\n".join(
        (
            PROTOCOL_VERSION,
            method.upper(),
            path,
            timestamp,
            nonce,
            body_sha256,
            bearer_sha256,
        )
    ).encode("utf-8")


def _valid_bearer(value: str | None) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 8192
        and not any(ch in value for ch in "\r\n")
    )


def sign_write_request(
    *,
    secret: str,
    method: str,
    path: str,
    body: bytes,
    user_bearer: str,
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Sign one internal request to the write authorizer with a fresh nonce."""
    validate_shared_hmac_secret(secret)
    if not _valid_bearer(user_bearer):
        raise ValueError("invalid signed-user bearer")
    ts = str(int(time.time()) if timestamp is None else int(timestamp))
    if not TIMESTAMP_RE.fullmatch(ts):
        raise ValueError("invalid signing timestamp")
    req_nonce = secrets.token_hex(16) if nonce is None else nonce
    if not NONCE_RE.fullmatch(req_nonce):
        raise ValueError("invalid signing nonce")
    body_sha = _sha256_hex(body)
    bearer_sha = _sha256_hex(user_bearer.encode("utf-8"))
    payload = canonical_signing_payload(method, path, ts, req_nonce, body_sha, bearer_sha)
    signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return {
        HEADER_USER_BEARER: user_bearer,
        HEADER_TIMESTAMP: ts,
        HEADER_NONCE: req_nonce,
        HEADER_BODY_SHA256: body_sha,
        HEADER_SIGNATURE: signature,
    }


def verify_write_signature(
    *,
    secrets_to_try: Sequence[str],
    method: str,
    path: str,
    body: bytes,
    headers: Mapping[str, str],
    now_epoch: float | None = None,
) -> tuple[bool, str, str | None, str | None]:
    """Verify request HMAC, bearer binding, body hash, nonce format, and timestamp skew."""
    if not secrets_to_try:
        return False, "missing_hmac_secret", None, None
    lower = {k.lower(): v for k, v in headers.items()}
    user_bearer = lower.get(HEADER_USER_BEARER)
    ts_raw = lower.get(HEADER_TIMESTAMP)
    nonce = lower.get(HEADER_NONCE)
    claimed_body_sha = lower.get(HEADER_BODY_SHA256)
    claimed_sig = lower.get(HEADER_SIGNATURE)

    if not all(isinstance(v, str) and v for v in (user_bearer, ts_raw, nonce, claimed_body_sha, claimed_sig)):
        return False, "missing_signature_headers", None, None
    assert user_bearer is not None and ts_raw is not None and nonce is not None
    assert claimed_body_sha is not None and claimed_sig is not None

    if not _valid_bearer(user_bearer):
        return False, "invalid_user_bearer", None, None
    if not TIMESTAMP_RE.fullmatch(ts_raw):
        return False, "invalid_timestamp", None, None
    if not NONCE_RE.fullmatch(nonce):
        return False, "invalid_nonce", None, None
    if not HEX64_RE.fullmatch(claimed_body_sha):
        return False, "invalid_body_sha256", nonce, None
    if not HEX64_RE.fullmatch(claimed_sig):
        return False, "invalid_signature_format", nonce, None

    actual_body_sha = _sha256_hex(body)
    if not hmac.compare_digest(actual_body_sha, claimed_body_sha):
        return False, "body_sha256_mismatch", nonce, actual_body_sha

    now = time.time() if now_epoch is None else now_epoch
    if abs(now - int(ts_raw)) > MAX_CLOCK_SKEW_SECONDS:
        return False, "timestamp_out_of_window", nonce, actual_body_sha

    bearer_sha = _sha256_hex(user_bearer.encode("utf-8"))
    payload = canonical_signing_payload(method, path, ts_raw, nonce, actual_body_sha, bearer_sha)
    valid = any(
        hmac.compare_digest(
            hmac.new(candidate.encode("utf-8"), payload, hashlib.sha256).hexdigest(),
            claimed_sig,
        )
        for candidate in secrets_to_try
    )
    if not valid:
        return False, "invalid_signature", nonce, actual_body_sha
    return True, "ok", nonce, actual_body_sha


class NonceReplayCache:
    """Thread-safe bounded replay cache that never evicts unexpired nonces."""

    def __init__(
        self,
        *,
        ttl_seconds: float = NONCE_TTL_SECONDS,
        max_size: int = MAX_NONCE_CACHE_SIZE,
        monotonic_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_seconds <= 0 or max_size < 1:
            raise ValueError("invalid replay cache bounds")
        self._ttl = ttl_seconds
        self._max_size = max_size
        self._clock = monotonic_clock
        self._lock = threading.Lock()
        self._entries: dict[str, float] = {}

    def check_and_record(self, nonce: str) -> tuple[bool, str]:
        """Return (True, 'ok') once per nonce; reject duplicates or exhausted capacity."""
        if not NONCE_RE.fullmatch(nonce):
            return False, "invalid_nonce"
        now = self._clock()
        with self._lock:
            expired = [key for key, expires_at in self._entries.items() if expires_at <= now]
            for key in expired:
                del self._entries[key]
            if nonce in self._entries:
                return False, "nonce_replayed"
            if len(self._entries) >= self._max_size:
                return False, "replay_cache_exhausted"
            self._entries[nonce] = now + self._ttl
            return True, "ok"


class OperationIdempotencyTracker:
    """In-process defense-in-depth detector for conflicting retries on one operation ID."""

    def __init__(self, *, max_size: int = MAX_OPERATION_CACHE_SIZE) -> None:
        if max_size < 1:
            raise ValueError("invalid operation cache size")
        self._max_size = max_size
        self._lock = threading.Lock()
        self._records: dict[tuple[str, str, str], tuple[str, str, str]] = {}

    def check(self, operation: str, case_id: str, operation_id: str, actor_id: str, fingerprint: str) -> str:
        """Return 'new', 'match', or 'conflict' without mutating recorded entries."""
        key = (operation, case_id, operation_id)
        with self._lock:
            existing = self._records.get(key)
            if existing is None:
                return "new"
            recorded_actor, recorded_fp, _ = existing
            if recorded_actor == actor_id and hmac.compare_digest(recorded_fp, fingerprint):
                return "match"
            return "conflict"

    def record(
        self, operation: str, case_id: str, operation_id: str, actor_id: str, fingerprint: str, status: str
    ) -> None:
        """Record an authorized operation outcome; never overwrite a conflicting entry."""
        key = (operation, case_id, operation_id)
        with self._lock:
            existing = self._records.get(key)
            if existing is not None:
                recorded_actor, recorded_fp, _ = existing
                if recorded_actor != actor_id or not hmac.compare_digest(recorded_fp, fingerprint):
                    raise ValueError("conflicting idempotency record")
                return
            if len(self._records) >= self._max_size:
                oldest = next(iter(self._records))
                del self._records[oldest]
            self._records[key] = (actor_id, fingerprint, status)
