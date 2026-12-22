"""Signed Supabase RPC adapter for tenant-scoped immutable OCR page caching.

Uses the caller's fresh bearer token and publishable key only; never holds a
service-role key or bypasses RLS. Seals cached payloads with a dedicated HMAC
key and fails closed to a cache miss on any integrity or transport failure.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from application.litigation.ocr_cache import MAX_CACHE_SERIALIZED_BYTES, OCRCacheKey
from apps.api.dossier_journey import canonical
from apps.api.litigation_live_journey import HOST

_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_RPC_RESPONSE = MAX_CACHE_SERIALIZED_BYTES + 16_384


class SignedSupabaseOCRCache:
    """OCRPageCache backed by ``public.caseproof_ocr_cache``."""

    def __init__(self, publishable_key: str, receipt_secret: str) -> None:
        if (
            type(publishable_key) is not str
            or not publishable_key
            or publishable_key.startswith(("sb_secret_", "eyJ"))
        ):
            raise ValueError("publishable Supabase key required")
        if (
            type(receipt_secret) is not str
            or len(receipt_secret) < 32
            or receipt_secret.startswith(("sb_", "eyJ"))
        ):
            raise ValueError("dedicated OCR cache receipt secret (>=32 chars) required")
        self._publishable_key = publishable_key
        self._receipt_key = hmac.digest(receipt_secret.encode("utf-8"), b"caseproof:ocr-cache:v1", "sha256")

    def _seal(self, key: OCRCacheKey, payload_canonical: str) -> str:
        message = f"ocr-cache-rpc-v1\x00{key.digest()}\x00{payload_canonical}".encode()
        return hmac.new(self._receipt_key, message, hashlib.sha256).hexdigest()

    def _call(self, bearer: str, case_id: str, action: str, data: dict[str, Any]) -> dict[str, Any] | None:
        try:
            UUID(case_id)
        except (ValueError, TypeError, AttributeError):
            return None
        if action not in ("get", "put"):
            return None
        conn = http.client.HTTPSConnection(HOST, timeout=15)
        try:
            body = canonical({"p_case": case_id, "p_action": action, "p_data": data}).encode("utf-8")
            conn.request(
                "POST",
                "/rest/v1/rpc/caseproof_ocr_cache",
                body=body,
                headers={
                    "apikey": self._publishable_key,
                    "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            res = conn.getresponse()
            raw = res.read(_MAX_RPC_RESPONSE + 1)
        except (OSError, TimeoutError, http.client.HTTPException):
            return None
        finally:
            conn.close()
        if res.status != 200 or len(raw) > _MAX_RPC_RESPONSE:
            return None
        try:
            parsed = json.loads(raw)
        except (ValueError, UnicodeError):
            return None
        return parsed if type(parsed) is dict else None

    @staticmethod
    def _key_data(key: OCRCacheKey) -> dict[str, Any]:
        return {
            "document_id": key.document_id,
            "source_version_id": key.source_version_id,
            "original_sha256": key.original_sha256,
            "page_number": key.page_number,
            "engine_version": key.engine_version,
            "languages": key.languages,
            "cache_kind": key.cache_kind,
        }

    def get(self, key: OCRCacheKey, *, bearer: str | None = None) -> dict[str, Any] | None:
        if not bearer:
            return None
        row = self._call(bearer, key.case_id, "get", self._key_data(key))
        if not row or row.get("hit") is not True:
            return None
        serialized = row.get("serialized")
        artifact_hash = row.get("artifact_hash")
        if (
            not isinstance(serialized, str)
            or not isinstance(artifact_hash, str)
            or _HEX_SHA256.fullmatch(artifact_hash) is None
            or hashlib.sha256(serialized.encode("utf-8")).hexdigest() != artifact_hash
        ):
            return None
        try:
            envelope = json.loads(serialized)
        except (ValueError, UnicodeError):
            return None
        if type(envelope) is not dict:
            return None
        receipt = envelope.get("receipt")
        payload = envelope.get("payload")
        if not isinstance(receipt, str) or type(payload) is not dict:
            return None
        if not hmac.compare_digest(self._seal(key, canonical(payload)), receipt):
            return None
        return payload

    def put(self, key: OCRCacheKey, payload: Mapping[str, Any], *, bearer: str | None = None) -> None:
        if not bearer or not isinstance(payload, Mapping):
            return
        payload_dict = dict(payload)
        receipt = self._seal(key, canonical(payload_dict))
        serialized = canonical({"payload": payload_dict, "receipt": receipt})
        if len(serialized.encode("utf-8")) > MAX_CACHE_SERIALIZED_BYTES:
            return
        artifact_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        data = {
            **self._key_data(key),
            "serialized": serialized,
            "artifact_hash": artifact_hash,
        }
        self._call(bearer, key.case_id, "put", data)
