"""Tenant-scoped immutable OCR page cache port (zero web, ORM, or LLM imports).

Cache entries are strictly keyed by tenant, matter, document/source version,
immutable original SHA-256, physical page number, engine version, languages,
and cache kind. Cross-tenant or cross-case hits are structurally impossible.
Every readback verifies SHA-256 digest and HMAC integrity; tampering fails closed
to a cache miss (``None``).
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import re
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from threading import Lock
from typing import Any, Literal, Protocol

from application.capacity_envelope import MAX_PDF_PAGES

CacheKind = Literal["ocr_page", "visual_page"]
_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_CACHE_SERIALIZED_BYTES = 524_288


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class OCRCacheKey:
    tenant_scope: str
    case_id: str
    document_id: str
    source_version_id: str
    original_sha256: str
    page_number: int
    engine_version: str
    languages: str
    cache_kind: CacheKind

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_scope, str) or not self.tenant_scope.strip():
            raise ValueError("tenant_scope required")
        if not isinstance(self.case_id, str) or not self.case_id.strip():
            raise ValueError("case_id required")
        if not isinstance(self.document_id, str) or not self.document_id.strip():
            raise ValueError("document_id required")
        if not isinstance(self.source_version_id, str) or not self.source_version_id.strip():
            raise ValueError("source_version_id required")
        if not isinstance(self.original_sha256, str) or _HEX_SHA256.fullmatch(self.original_sha256) is None:
            raise ValueError("original_sha256 must be 64-hex")
        if type(self.page_number) is not int or not 1 <= self.page_number <= MAX_PDF_PAGES:
            raise ValueError("page_number out of bounds")
        if not isinstance(self.engine_version, str) or not 1 <= len(self.engine_version) <= 512:
            raise ValueError("engine_version out of bounds")
        if not isinstance(self.languages, str) or not 1 <= len(self.languages) <= 64:
            raise ValueError("languages out of bounds")
        if self.cache_kind not in ("ocr_page", "visual_page"):
            raise ValueError("invalid cache_kind")

    def as_tuple(self) -> tuple[str, str, str, str, str, int, str, str, CacheKind]:
        return (
            self.tenant_scope,
            self.case_id,
            self.document_id,
            self.source_version_id,
            self.original_sha256,
            self.page_number,
            self.engine_version,
            self.languages,
            self.cache_kind,
        )

    def digest(self) -> str:
        return hashlib.sha256(_canonical(self.as_tuple()).encode("utf-8")).hexdigest()


class OCRPageCache(Protocol):
    """Port implemented by in-memory dev cache and signed Supabase RPC cache."""

    def get(self, key: OCRCacheKey, *, bearer: str | None = None) -> dict[str, Any] | None: ...

    def put(self, key: OCRCacheKey, payload: Mapping[str, Any], *, bearer: str | None = None) -> None: ...


class InMemoryOCRPageCache:
    """Thread-safe bounded LRU OCR cache sealed with per-instance HMAC + SHA-256."""

    def __init__(self, *, max_entries: int = 512, hmac_secret: bytes | None = None) -> None:
        if type(max_entries) is not int or not 1 <= max_entries <= 10_000:
            raise ValueError("max_entries out of bounds")
        if hmac_secret is not None and len(hmac_secret) < 16:
            raise ValueError("hmac_secret must be at least 16 bytes")
        self._max_entries = max_entries
        self._key = hmac_secret if hmac_secret is not None else os.urandom(32)
        self._entries: OrderedDict[tuple[str, str, str, str, str, int, str, str, CacheKind], tuple[str, str, str]] = (
            OrderedDict()
        )
        self._lock = Lock()

    def _seal(self, key: OCRCacheKey, serialized: str, artifact_hash: str) -> str:
        message = f"ocr-cache-v1\x00{key.digest()}\x00{artifact_hash}\x00{serialized}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def get(self, key: OCRCacheKey, *, bearer: str | None = None) -> dict[str, Any] | None:
        del bearer
        slot = key.as_tuple()
        with self._lock:
            entry = self._entries.get(slot)
            if entry is None:
                return None
            serialized, artifact_hash, mac = entry
            if hashlib.sha256(serialized.encode("utf-8")).hexdigest() != artifact_hash:
                self._entries.pop(slot, None)
                return None
            expected = self._seal(key, serialized, artifact_hash)
            if not hmac.compare_digest(expected, mac):
                self._entries.pop(slot, None)
                return None
            try:
                decoded = json.loads(serialized)
            except (ValueError, UnicodeError):
                self._entries.pop(slot, None)
                return None
            if type(decoded) is not dict:
                self._entries.pop(slot, None)
                return None
            self._entries.move_to_end(slot)
            return copy.deepcopy(decoded)

    def put(self, key: OCRCacheKey, payload: Mapping[str, Any], *, bearer: str | None = None) -> None:
        del bearer
        if not isinstance(payload, Mapping):
            return
        serialized = _canonical(dict(payload))
        if len(serialized.encode("utf-8")) > MAX_CACHE_SERIALIZED_BYTES:
            return
        artifact_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        mac = self._seal(key, serialized, artifact_hash)
        slot = key.as_tuple()
        with self._lock:
            existing = self._entries.get(slot)
            if existing is not None:
                self._entries.move_to_end(slot)
                return
            self._entries[slot] = (serialized, artifact_hash, mac)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
