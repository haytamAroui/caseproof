"""One verified Supabase JWT → private PostgREST source version → Storage bytes.

No server-owner database connection. Metadata is resolved from installed
security_invoker view, not trusted from client-supplied tenant/hash/path.
Storage checks the same actor's actual JWT and the current matter grant.
"""
from __future__ import annotations

import http.client
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from application.capacity_envelope import MAX_SOURCE_COUNT
from apps.api.data_rights_shadow import observe_authorized_read
from apps.api.intake_diagnostics import PreserveStage, preserve_stage
from apps.api.signed_supabase_originals import (
    MAX_BYTES,
    MIME,
    RETRYABLE_READ_IO,
    OriginalRef,
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageFailure,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
    SignedOriginalsStorage,
)
from apps.api.supabase_config import supabase_host

PROJECT_HOST = supabase_host()
MAX_METADATA_BYTES = 8192


def _uuid(raw: object) -> UUID:
    if not isinstance(raw, str):
        raise PrivateStorageDenied("Masked or malformed source identifier")
    try:
        value = UUID(raw)
    except (TypeError, AttributeError, ValueError):
        raise PrivateStorageDenied("Masked or malformed source identifier") from None
    if str(value) != raw or value.int == 0:
        raise PrivateStorageDenied("Masked or malformed source identifier")
    return value


@dataclass(frozen=True, slots=True)
class SignedSourceLibrary:
    storage: SignedOriginalsStorage
    timeout_seconds: float = 12.0
    rights_shadow_enabled: bool = False
    _key: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_key", self.storage.publishable_key)
        if not 0.1 <= self.timeout_seconds <= 30.0:
            raise ValueError("Invalid signed source lookup timeout")

    def _metadata_rows(self, path: str, bearer: str, max_bytes: int) -> object:
        conn = http.client.HTTPSConnection(
            supabase_host(self.storage.project_ref), timeout=self.timeout_seconds
        )
        try:
            conn.request(
                "GET", path,
                headers={
                    "apikey": self._key,
                    "Authorization": "Bearer " + bearer,
                    "Accept": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            response = conn.getresponse()
            status = response.status
            # Reject on the observed status; no authorization decision uses a
            # non-200 response body. Its transport cannot promote a denial.
            raw = response.read(max_bytes + 1) if status == 200 else b""
        except (OSError, http.client.HTTPException) as exc:
            if isinstance(exc, RETRYABLE_READ_IO):
                raise PrivateReadTemporarilyUnavailable("Private source lookup unavailable") from None
            raise PrivateStorageOutcomeUnknown("Private source lookup unavailable") from None
        finally:
            conn.close()
        if status in (400, 401, 403, 404):
            raise PrivateStorageDenied("Private source unavailable") from None
        if status in (502, 503, 504):
            raise PrivateReadTemporarilyUnavailable("Private source lookup unavailable") from None
        if status != 200 or len(raw) > max_bytes:
            raise PrivateStorageOutcomeUnknown("Private source lookup incomplete") from None
        try:
            rows = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError):
            raise PrivateStorageOutcomeUnknown("Invalid signed source metadata") from None
        return rows

    def source(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str,
    ) -> tuple[OriginalRef, int]:
        requested = (_uuid(case_id), _uuid(document_id), _uuid(version_id))
        if not isinstance(bearer, str) or not 0 < len(bearer) <= 8192 or (
            "\r" in bearer or "\n" in bearer
        ):
            raise PrivateStorageDenied("Missing or invalid signed identity")
        # Inputs are canonical UUIDs, never URL-embedded untrusted fragments.
        path = (
            "/rest/v1/caseproof_private_source_versions?"
            "select=org_id,case_id,document_id,version_id,"
            "original_sha256_hex,byte_length,media_type"
            f"&case_id=eq.{case_id}&document_id=eq.{document_id}"
            f"&version_id=eq.{version_id}&limit=2"
        )
        rows = self._metadata_rows(path, bearer, MAX_METADATA_BYTES)
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise PrivateStorageDenied("Source version not uniquely authorized") from None
        return self._binding(rows[0], requested)

    @staticmethod
    def _binding(obj: Mapping[str, object], requested: tuple[UUID, UUID, UUID]) -> tuple[OriginalRef, int]:
        try:
            org_id = _uuid(obj["org_id"])
            refs = tuple(_uuid(obj[k]) for k in ("case_id", "document_id", "version_id"))
            digest = obj["original_sha256_hex"]
            mime = obj["media_type"]
            length = obj["byte_length"]
            if refs != requested or type(length) is not int or not 0 < length <= MAX_BYTES:
                raise ValueError("Nonmatching version or unsafe size")
            if not isinstance(digest, str) or not isinstance(mime, str) or mime not in MIME:
                raise ValueError("Unsafe content metadata")
            ref = OriginalRef(org_id, *refs, digest, mime)
        except (KeyError, TypeError, ValueError):
            raise PrivateStorageIntegrityError("Private source metadata inconsistent") from None
        return ref, length

    @contextmanager
    def authorized_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[Mapping[str, Any]],
    ) -> Iterator[Callable[[Mapping[str, Any]], bytes]]:
        """Fresh actor-scoped metadata before and after all authenticated object GETs.

        No new database privilege or elevated key. Results must stay request-local;
        the caller may not release bytes until this context exits successfully.
        """
        case = _uuid(case_id)
        if not isinstance(bearer, str) or not 0 < len(bearer) <= 8192 or "\r" in bearer or "\n" in bearer:
            raise PrivateStorageDenied("Invalid signed identity")
        if not 1 <= len(sources) <= MAX_SOURCE_COUNT:
            raise PrivateStorageIntegrityError("Invalid bundle size")
        expected: dict[UUID, tuple[UUID, str, int, str]] = {}
        documents: set[UUID] = set()
        for row in sources:
            document, version = _uuid(row.get("document_id")), _uuid(row.get("version_id"))
            length = row.get("byte_length")
            digest, media = row.get("sha256"), row.get("media_type")
            if (version in expected or document in documents or type(length) is not int
                    or not 0 < length <= MAX_BYTES or not isinstance(digest, str)
                    or not isinstance(media, str) or media not in MIME):
                raise PrivateStorageIntegrityError("Invalid signed manifest")
            documents.add(document)
            expected[version] = (document, digest, length, media)
        path = ("/rest/v1/caseproof_private_source_versions?"
                "select=org_id,case_id,document_id,version_id,original_sha256_hex,byte_length,media_type"
                f"&case_id=eq.{case}&version_id=in.({','.join(str(v) for v in expected)})"
                f"&limit={len(expected) + 1}")

        def lookup() -> dict[UUID, tuple[OriginalRef, int]]:
            rows = self._metadata_rows(path, bearer, len(expected) * MAX_METADATA_BYTES)
            if not isinstance(rows, list):
                raise PrivateStorageIntegrityError("Invalid signed metadata")
            if len(rows) < len(expected):
                raise PrivateStorageDenied("Signed bundle incomplete")
            if len(rows) != len(expected):
                raise PrivateStorageIntegrityError("Unexpected signed metadata")
            result: dict[UUID, tuple[OriginalRef, int]] = {}
            orgs: set[UUID] = set()
            for item in rows:
                if not isinstance(item, dict):
                    raise PrivateStorageIntegrityError("Invalid signed metadata")
                version = _uuid(item.get("version_id"))
                if version not in expected or version in result:
                    raise PrivateStorageIntegrityError("Unexpected signed version")
                document, digest, length, media = expected[version]
                ref, current_length = self._binding(item, (case, document, version))
                if (ref.sha256_hex, current_length, ref.content_type) != (digest, length, media):
                    raise PrivateStorageIntegrityError("Signed version changed")
                result[version] = ref, current_length
                orgs.add(ref.org_id)
            if len(orgs) != 1:
                raise PrivateStorageIntegrityError("Unexpected signed scope")
            return result

        before = lookup()

        def read_row(row: Mapping[str, Any]) -> bytes:
            version, document = _uuid(row.get("version_id")), _uuid(row.get("document_id"))
            if version not in before or before[version][0].document_id != document:
                raise PrivateStorageDenied("Unbound signed source")
            ref, length = before[version]
            raw = self.storage.get_verified(ref, bearer)
            if len(raw) != length:
                raise PrivateStorageIntegrityError("Original byte length mismatch")
            return raw

        try:
            yield read_row
        finally:
            # Do not let a retained callback use old authorized metadata to open
            # further objects outside the scope it was issued for.
            opened = before.copy()
            before.clear()
        if opened != lookup():
            raise PrivateStorageIntegrityError("Signed version changed during read")
        if self.rights_shadow_enabled:
            def observe(binding: tuple[OriginalRef, int]) -> None:
                ref, _ = binding
                self._observe(bearer, case_id, str(ref.document_id), str(ref.version_id))

            with ThreadPoolExecutor(max_workers=min(8, len(opened))) as pool:
                list(pool.map(observe, opened.values()))

    def _observe(self, bearer: str, case_id: str, document_id: str, version_id: str) -> None:
        from apps.api.data_rights_signed import SignedRightsPolicyReader

        observe_authorized_read(
            policy_lookup=lambda: SignedRightsPolicyReader(self._key).read(
                bearer=bearer, case_id=case_id, document_id=document_id, version_id=version_id,
            ),
            action="process", same_matter=True,
        )

    def read(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str,
    ) -> bytes:
        ref, length = self.source(
            bearer=bearer, case_id=case_id,
            document_id=document_id, version_id=version_id,
        )
        data = self.storage.get_verified(ref, bearer)
        if len(data) != length:
            raise PrivateStorageIntegrityError("Original byte length mismatch")
        # Requery the signed invoker view after the remote Storage read to
        # reject revocation/version metadata drift across the two requests.
        current, current_length = self.source(
            bearer=bearer, case_id=case_id,
            document_id=document_id, version_id=version_id,
        )
        if ref != current or length != current_length:
            raise PrivateStorageFailure("Private source changed during read")
        # PR 1: observational only, AFTER both signed source reads and the
        # verified Storage bytes. Errors never change the existing API result.
        if self.rights_shadow_enabled:
            self._observe(bearer, case_id, document_id, version_id)
        return data

    def put_once(
        self, *, bearer: str, case_id: str, document_id: str,
        version_id: str, data: bytes,
    ) -> None:
        with preserve_stage(PreserveStage.CREATE_METADATA):
            ref, length = self.source(
                bearer=bearer, case_id=case_id,
                document_id=document_id, version_id=version_id,
            )
            if not isinstance(data, bytes) or len(data) != length:
                raise PrivateStorageIntegrityError("Original length mismatch") from None
        with preserve_stage(PreserveStage.POST):
            self.storage.put_once(ref, bearer, data)
        # Always verify real bytes after writing, not just the Storage 200.
        with preserve_stage(PreserveStage.POST_READBACK):
            if self.read(
                bearer=bearer, case_id=case_id,
                document_id=document_id, version_id=version_id,
            ) != data:
                raise PrivateStorageIntegrityError("Original readback mismatch") from None
