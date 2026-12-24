"""Development-only real signed matter -> original TXT -> immutable ingest -> brief.

All ordinary mutations use signed JWT and publishable key. TXT promotion
instead uses loopback server verification of GoTrue and actual Storage bytes,
then a service-only SQL function. Clients cannot self-certify original text.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import json
import re
from collections.abc import Sequence
from enum import StrEnum
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from application.capacity_envelope import MAX_BASE64_CHARS, MAX_PDF_PAGES
from application.data_rights import Action
from application.documents.file_boundary import validate_original_container
from application.extraction.contracts import ExtractionError
from application.litigation.matter_title import normalize_matter_title
from apps.api.access_control import (
    AccessFailure,
    AccessRejected,
    IdentityServiceUnavailable,
    InvalidBearer,
)
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.litigation_evidence_app import _token
from apps.api.signed_document_parse import BINARY_MEDIA, MAX_BINARY_BYTES, parse_verified_original
from apps.api.signed_supabase_originals import (
    RETRYABLE_READ_IO,
    PrivateStorageExists,
    PrivateStorageFailure,
    SignedOriginalsStorage,
)
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from apps.api.supabase_auth_verifier import HttpsSupabaseUserLookup, SupabaseAuthUserVerifier
from apps.api.supabase_config import development_target, supabase_host, supabase_project_ref
from infrastructure.parsers.ocr_geometry_sidecar import (
    GeometryReference,
    GeometryRejected,
    verify_page_geometry,
)
from infrastructure.parsers.pdf_ocr import OCRUnavailable, PDFOCRAdapter
from infrastructure.parsers.pdf_source_crop import CropBox, crop_scanned_pdf

HOST = supabase_host()
MAX_TXT = 1024 * 1024
MAX_ORIGINAL = MAX_BINARY_BYTES
MAX_RPC_RESPONSE = 2 * 1024 * 1024
MAX_GEOMETRY_BATCH_PAGES = 8
MAX_GEOMETRY_BATCH_RESPONSE = 16 * 1024 * 1024 + 8192
GEOMETRY_BATCH_SCHEMA = "caseproof-signed-ocr-geometry-batch-v1"
GeometryPageResult = tuple[GeometryReference, dict[str, object]] | None


class GeometryReadTemporarilyUnavailable(AccessRejected):
    """Explicit transport failure of the read-only, signed geometry RPC."""

    def __init__(self) -> None:
        super().__init__(AccessFailure.SERVICE_UNAVAILABLE)


class GeometryBatchFailureCategory(StrEnum):
    """Fixed, nonidentifying diagnostics; never include an upstream body."""

    HTTP400 = "GEOMETRY_BATCH_HTTP400"
    HTTP401 = "GEOMETRY_BATCH_HTTP401"
    HTTP403 = "GEOMETRY_BATCH_HTTP403"
    HTTP404 = "GEOMETRY_BATCH_HTTP404"
    HTTP429 = "GEOMETRY_BATCH_HTTP429"
    HTTP500 = "GEOMETRY_BATCH_HTTP500"
    HTTP502 = "GEOMETRY_BATCH_HTTP502"
    HTTP503 = "GEOMETRY_BATCH_HTTP503"
    HTTP504 = "GEOMETRY_BATCH_HTTP504"
    HTTP_OTHER = "GEOMETRY_BATCH_HTTP_OTHER"
    TYPED_IO = "GEOMETRY_BATCH_TYPED_IO"
    OTHER_IO = "GEOMETRY_BATCH_OTHER_IO"
    BODY_LIMIT = "GEOMETRY_BATCH_BODY_LIMIT"
    INVALID = "GEOMETRY_BATCH_INVALID"
    INTEGRITY = "GEOMETRY_BATCH_INTEGRITY"


class GeometryBatchFailure(AccessRejected):
    def __init__(self, code: AccessFailure, category: GeometryBatchFailureCategory) -> None:
        super().__init__(code)
        self.category = category


class GeometryBatchTemporarilyUnavailable(GeometryReadTemporarilyUnavailable):
    def __init__(self, category: GeometryBatchFailureCategory) -> None:
        super().__init__()
        self.category = category


_GEOMETRY_BATCH_STATUS = {int(category.name[4:]): category for category in GeometryBatchFailureCategory
                          if category.name.startswith("HTTP") and category.name[4:].isdigit()}


def _uuid(value: str) -> str:
    try:
        parsed = UUID(value)
    except ValueError:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
    if str(parsed) != value:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    return value


class SignedCropRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    page_number: int = Field(ge=1, le=MAX_PDF_PAGES)
    left: int = Field(ge=0)
    top: int = Field(ge=0)
    width: int = Field(ge=1, le=5000)
    height: int = Field(ge=1, le=6500)


class SignedEvidenceSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=2, max_length=120)


class MatterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: UUID
    name: str = Field(min_length=1, max_length=160)
    request_id: UUID

    @field_validator("name")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        return normalize_matter_title(value)


def safe_original_filename(value: str) -> str:
    """Reject traversal, absolute paths, control characters and ambiguous names."""
    import unicodedata

    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        raise ValueError("invalid original filename")
    if unicodedata.normalize("NFKC", value) != value:
        raise ValueError("noncanonical original filename")
    if value in {".", ".."} or "/" in value or chr(92) in value or ":" in value:
        raise ValueError("path-like original filename")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or value != value.strip():
        raise ValueError("unsafe original filename")
    return value


class OriginalRegister(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=128)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        return safe_original_filename(value)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_length: int = Field(ge=1, le=MAX_ORIGINAL)
    media_type: str = Field(pattern=r"^(text/plain|application/pdf|application/vnd\.openxmlformats-officedocument\.wordprocessingml\.document)$")
    request_id: UUID


class OriginalUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_base64: str = Field(min_length=1, max_length=MAX_BASE64_CHARS)


class AuthoredBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_version_id: UUID
    text: str = Field(min_length=1, max_length=8000)
    quote: str = Field(min_length=3, max_length=100)
    request_id: UUID


class JourneyClient:
    def __init__(self, publishable_key: str, trusted_ingest_key: str | None = None,
                 *, ocr: PDFOCRAdapter | None = None,
                  rights_gate: SignedRightsGate | None = None,
                  project_ref: str | None = None):
        if not publishable_key.startswith("sb_publishable_"):
            raise ValueError("development publishable key required")
        self._key = publishable_key
        if trusted_ingest_key is not None and not (
            trusted_ingest_key.startswith('sb_secret_') or trusted_ingest_key.startswith('eyJ')
        ):
            raise ValueError('protected development admin key required')
        if trusted_ingest_key is not None:
            development_target()
        self._trusted_ingest_key = trusted_ingest_key
        self._ocr = ocr
        self.rights_gate = rights_gate
        self._project_ref = supabase_project_ref()
        if project_ref is not None:
            supabase_host(project_ref)
        self._verifier = (
            SupabaseAuthUserVerifier(
                self._project_ref,
                HttpsSupabaseUserLookup(self._project_ref, publishable_key),
            ) if trusted_ingest_key is not None else None
        )
        self.library = SignedSourceLibrary(
            SignedOriginalsStorage(publishable_key, project_ref=self._project_ref)
        )

    def call(
        self, bearer: str, action: str, *,
        case_id: str | None = None,
        request_id: str | None = None,
        data: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        if action not in {"create", "register", "brief", "state"}:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        body: dict[str, object] = {"p_action": action, "p_data": data or {}}
        if case_id is not None:
            body["p_case"] = _uuid(case_id)
        if request_id is not None:
            body["p_request"] = _uuid(request_id)
        con = http.client.HTTPSConnection(supabase_host(self._project_ref), timeout=20)
        try:
            con.request(
                "POST", "/rest/v1/rpc/caseproof_dev_journey",
                body=json.dumps(body, separators=(",", ":")).encode("utf-8"),
                headers={
                    "apikey": self._key,
                    "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            response = con.getresponse()
            status, raw = response.status, response.read(MAX_RPC_RESPONSE + 1)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404, 409, 422):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200 or len(raw) > MAX_RPC_RESPONSE:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
        except (UnicodeError, ValueError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def call_create_organizations(self, bearer: str) -> dict[str, Any]:
        con = http.client.HTTPSConnection(supabase_host(self._project_ref), timeout=12)
        try:
            con.request(
                "POST", "/rest/v1/rpc/caseproof_dev_journey_organizations",
                body=b"{}", headers={
                    "apikey": self._key, "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json", "Cache-Control": "no-store",
                },
            )
            response = con.getresponse()
            status, raw = response.status, response.read(16385)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200 or len(raw) > 16384:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
        except (UnicodeError, ValueError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict) or result.get("schema") != "caseproof-dev-create-orgs-v1":
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def bundle_manifest(self, bearer: str, case_id: str) -> dict[str, Any]:
        con = http.client.HTTPSConnection(supabase_host(self._project_ref), timeout=15)
        try:
            con.request("POST", "/rest/v1/rpc/caseproof_dev_bundle_manifest",
                        json.dumps({"p_case": _uuid(case_id)}).encode(), headers={
                            "apikey": self._key, "Authorization": "Bearer " + bearer,
                            "Content-Type": "application/json", "Cache-Control": "no-store",
                        })
            response = con.getresponse()
            status, raw = response.status, response.read(MAX_RPC_RESPONSE + 1)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404, 409, 422):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200 or len(raw) > MAX_RPC_RESPONSE:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict) or result.get("case_id") != case_id or not isinstance(result.get("sources"), list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def read_geometry(self, bearer: str, version_id: str, page_number: int) -> tuple[GeometryReference, dict[str, object]]:
        # The browser calls only CaseProof's signed crop API. This server invokes
        # a narrow SECURITY INVOKER RPC under the caller's JWT; RLS applies.
        con = http.client.HTTPSConnection(supabase_host(self._project_ref), timeout=15)
        try:
            con.request(
                "POST", "/rest/v1/rpc/caseproof_signed_ocr_geometry",
                body=json.dumps({"p_version": _uuid(version_id), "p_page": page_number}).encode("utf-8"),
                headers={
                    "apikey": self._key, "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json", "Cache-Control": "no-store",
                },
            )
            response = con.getresponse()
            status = response.status
            # A definitive HTTP denial remains a denial even if its error
            # body subsequently fails. No non-200 body can carry geometry.
            raw = response.read(8 * 1024 * 1024 + 2048) if status == 200 else b""
        except (OSError, http.client.HTTPException) as exc:
            if isinstance(exc, RETRYABLE_READ_IO):
                raise GeometryReadTemporarilyUnavailable() from None
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status in (502, 503, 504):
            raise GeometryReadTemporarilyUnavailable() from None
        if status != 200:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if len(raw) > 8 * 1024 * 1024 + 1024:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        try:
            rows = json.loads(raw)
            if not isinstance(rows, list) or len(rows) != 1:
                raise ValueError("missing sidecar")
            row = rows[0]
            if type(row["page_number"]) is not int or row["page_number"] != page_number:
                raise ValueError("unexpected geometry page")
            reference = GeometryReference(
                original_sha256=row["original_sha256_hex"],
                geometry_sha256=row["geometry_sha256_hex"],
                page_number=row["page_number"],
                word_count=row["word_count"],
                coordinate_basis=row["coordinate_basis"],
            )
            payload = verify_page_geometry(reference, row["payload"].encode("utf-8"))
        except (ValueError, TypeError, KeyError, AttributeError, GeometryRejected):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        return reference, payload

    def read_geometry_batch(
        self, bearer: str, case_id: str, plan: Sequence[tuple[str, str, int]],
    ) -> dict[tuple[str, int], GeometryPageResult] | None:
        """One signed, read-only batch. None means the server explicitly requires a split.

        Every requested version, digest and physical page must be accounted for;
        an explicitly absent sidecar is different from an incomplete response.
        No legacy retry/fallback can bypass the batch's current scope checks.
        """
        if (not isinstance(bearer, str) or not 0 < len(bearer) <= 8192 or "\r" in bearer or "\n" in bearer
                or not isinstance(case_id, str) or not 1 <= len(plan) <= MAX_GEOMETRY_BATCH_PAGES):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        _uuid(case_id)
        keys: set[tuple[str, int]] = set()
        pages = []
        for version, digest, page in plan:
            if (not isinstance(version, str) or not isinstance(digest, str)
                    or re.fullmatch(r"[a-f0-9]{64}", digest) is None
                    or type(page) is not int or not 1 <= page <= MAX_PDF_PAGES or (version, page) in keys):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            _uuid(version)
            keys.add((version, page))
            pages.append({"version_id": version, "original_sha256_hex": digest, "page_number": page})
        con = http.client.HTTPSConnection(supabase_host(self._project_ref), timeout=15)
        try:
            con.request(
                "POST", "/rest/v1/rpc/caseproof_signed_ocr_geometry_batch",
                body=json.dumps({"p_case": case_id, "p_pages": pages}, separators=(",", ":")).encode("utf-8"),
                headers={"apikey": self._key, "Authorization": "Bearer " + bearer,
                         "Content-Type": "application/json", "Cache-Control": "no-store"},
            )
            response = con.getresponse()
            status = response.status
            raw = response.read(MAX_GEOMETRY_BATCH_RESPONSE + 1) if status == 200 else b""
        except (OSError, http.client.HTTPException) as exc:
            if isinstance(exc, RETRYABLE_READ_IO):
                raise GeometryBatchTemporarilyUnavailable(GeometryBatchFailureCategory.TYPED_IO) from None
            raise GeometryBatchFailure(AccessFailure.SERVICE_UNAVAILABLE, GeometryBatchFailureCategory.OTHER_IO) from None
        finally:
            con.close()
        category = _GEOMETRY_BATCH_STATUS.get(status, GeometryBatchFailureCategory.HTTP_OTHER)
        if status in (400, 401, 403, 404):
            raise GeometryBatchFailure(AccessFailure.RESOURCE_MASKED, category)
        if status in (502, 503, 504):
            raise GeometryBatchTemporarilyUnavailable(category) from None
        if status != 200:
            raise GeometryBatchFailure(AccessFailure.SERVICE_UNAVAILABLE, category)
        if len(raw) > MAX_GEOMETRY_BATCH_RESPONSE:
            raise GeometryBatchFailure(AccessFailure.SERVICE_UNAVAILABLE, GeometryBatchFailureCategory.BODY_LIMIT)
        results: dict[tuple[str, int], GeometryPageResult] = {}
        geometry_fields = {"geometry_sha256_hex", "coordinate_basis", "word_count", "payload"}
        try:
            body = json.loads(raw)
            if (not isinstance(body, dict) or set(body) != {"schema", "state", "rows"}
                    or body["schema"] != GEOMETRY_BATCH_SCHEMA):
                raise ValueError("unexpected batch envelope")
            if body["state"] == "split_required":
                if len(plan) > 1 and body["rows"] == []:
                    return None
                raise ValueError("invalid split response")
            rows = body["rows"]
            if body["state"] != "complete" or not isinstance(rows, list) or len(rows) != len(plan):
                raise ValueError("incomplete geometry batch")
            for (version, digest, page), row in zip(plan, rows, strict=True):
                if (not isinstance(row, dict)
                        or set(row) != {"version_id", "original_sha256_hex", "page_number", "present", *geometry_fields}
                        or row["version_id"] != version or row["original_sha256_hex"] != digest
                        or type(row["page_number"]) is not int or row["page_number"] != page
                        or type(row["present"]) is not bool):
                    raise ValueError("geometry batch identity mismatch")
                if not row["present"]:
                    if any(row[k] is not None for k in geometry_fields):
                        raise ValueError("absent geometry has payload")
                    results[(version, page)] = None
                    continue
                if (not isinstance(row["geometry_sha256_hex"], str)
                        or re.fullmatch(r"[a-f0-9]{64}", row["geometry_sha256_hex"]) is None
                        or not isinstance(row["coordinate_basis"], str) or not 1 <= len(row["coordinate_basis"]) <= 100
                        or type(row["word_count"]) is not int or not 0 <= row["word_count"] <= 20_000
                        or not isinstance(row["payload"], str)):
                    raise ValueError("invalid geometry metadata")
                reference = GeometryReference(
                    original_sha256=digest, geometry_sha256=row["geometry_sha256_hex"], page_number=page,
                    word_count=row["word_count"], coordinate_basis=row["coordinate_basis"],
                )
                payload = verify_page_geometry(reference, row["payload"].encode("utf-8"))
                if type(payload["page_number"]) is not int:
                    raise ValueError("invalid geometry page")
                words = payload["words"]
                if words and (not isinstance(words[0], dict) or any(
                    type(words[0].get(k)) is not int or words[0][k] < minimum
                    for k, minimum in (("left", 0), ("top", 0), ("width", 1), ("height", 1))
                )):
                    raise ValueError("invalid geometry coordinates")
                if words and ("image_width_px" in payload or "image_height_px" in payload):
                    width, height = payload.get("image_width_px"), payload.get("image_height_px")
                    if (type(width) is not int or type(height) is not int or width <= 0 or height <= 0
                            or words[0]["left"] + words[0]["width"] > width
                            or words[0]["top"] + words[0]["height"] > height):
                        raise ValueError("geometry outside raster")
                results[(version, page)] = (reference, payload)
        except GeometryRejected:
            raise GeometryBatchFailure(AccessFailure.SERVICE_UNAVAILABLE, GeometryBatchFailureCategory.INTEGRITY) from None
        except (ValueError, TypeError, KeyError, AttributeError):
            # A malformed or corrupted batch is not evidence that a sidecar is
            # missing. No generic retry may turn it into a successful projection.
            raise GeometryBatchFailure(AccessFailure.SERVICE_UNAVAILABLE, GeometryBatchFailureCategory.INVALID) from None
        return results

    def upload(
        self, bearer: str, case_id: str, doc_id: str, version_id: str, content: str,
    ) -> dict[str, object]:
        try:
            encoded = content.encode("ascii")
            if len(encoded) > MAX_BASE64_CHARS:
                raise ValueError("oversize")
            data = base64.b64decode(encoded, validate=True)
        except (UnicodeError, ValueError, binascii.Error):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        if not 0 < len(data) <= MAX_ORIGINAL:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        digest = hashlib.sha256(data).hexdigest()
        try:
            source, size = self.library.source(
                bearer=bearer, case_id=_uuid(case_id),
                document_id=_uuid(doc_id), version_id=_uuid(version_id),
            )
            if (source.sha256_hex != digest or size != len(data) or
                (source.content_type == "text/plain" and len(data) > MAX_TXT) or
                (source.content_type not in BINARY_MEDIA and source.content_type != "text/plain")):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            try:
                validate_original_container(data, source.content_type)
            except ExtractionError:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
            try:
                self.library.put_once(
                    bearer=bearer, case_id=case_id, document_id=doc_id,
                    version_id=version_id, data=data,
                )
            except PrivateStorageExists:
                if self.library.read(
                    bearer=bearer, case_id=case_id,
                    document_id=doc_id, version_id=version_id,
                ) != data:
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        return {"document_id": doc_id, "version_id": version_id, "sha256": digest, "verified": True}

    def ingest(
        self, bearer: str, case_id: str, doc_id: str, version_id: str, request_id: str,
    ) -> dict[str, Any]:
        try:
            ref, length = self.library.source(
                bearer=bearer, case_id=_uuid(case_id),
                document_id=_uuid(doc_id), version_id=_uuid(version_id),
            )
            if ref.content_type not in BINARY_MEDIA and ref.content_type != "text/plain":
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            raw = self.library.read(
                bearer=bearer, case_id=case_id,
                document_id=doc_id, version_id=version_id,
            )
            if len(raw) != length or not raw or len(raw) > MAX_ORIGINAL:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            if ref.content_type == "text/plain":
                if len(raw) > MAX_TXT:
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                raw.decode("utf-8", errors="strict")
        except (PrivateStorageFailure, UnicodeError):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        # Only trusted loopback API may promote a verified source. The actor
        # is established by GoTrue, NEVER accepted from request JSON.
        if self._trusted_ingest_key is None or self._verifier is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            actor = self._verifier.verify_bearer(bearer)
        except InvalidBearer:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED) from None
        except IdentityServiceUnavailable:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if self.rights_gate is not None:
            self.rights_gate.require(
                bearer=bearer, case_id=case_id, document_id=doc_id,
                version_id=version_id, action=Action.PROCESS,
            )
        data: dict[str, object] = {
            "p_actor": _uuid(actor.subject_id),
            "p_case": _uuid(case_id),
            "p_request": _uuid(request_id),
            "p_document": _uuid(doc_id),
            "p_version": _uuid(version_id),
            "p_content_base64": base64.b64encode(raw).decode("ascii"),
        }
        rpc = "/rest/v1/rpc/caseproof_dev_ingest_verified"
        if ref.content_type in BINARY_MEDIA:
            from application.extraction.contracts import ExtractionError
            try:
                geometry: list[dict[str, object]] = []
                def capture(reference: GeometryReference, encoded: bytes) -> None:
                    geometry.append({
                        "page_number": reference.page_number,
                        "geometry_sha256": reference.geometry_sha256,
                        "coordinate_basis": reference.coordinate_basis,
                        "payload_text": encoded.decode("utf-8"),
                    })
                representation, manifest = parse_verified_original(
                    document_id=doc_id, version_id=version_id,
                    data=raw, media_type=ref.content_type, ocr=self._ocr,
                    persist_geometry=capture,
                )
            except (ExtractionError, ValueError):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
            rpc = "/rest/v1/rpc/caseproof_dev_ingest_parsed_verified"
            data["p_representation"] = representation
            data["p_manifest"] = manifest
            data["p_geometry"] = geometry
            rpc = "/rest/v1/rpc/caseproof_dev_ingest_parsed_with_geometry"
        # Refresh policy immediately before the trusted promotion request.
        # SQL transactional fencing remains a separate PR2 acceptance gate.
        if self.rights_gate is not None:
            self.rights_gate.require(
                bearer=bearer, case_id=case_id, document_id=doc_id,
                version_id=version_id, action=Action.PROCESS,
            )
        development_target()
        admin = self._trusted_ingest_key
        headers = {
            "apikey": admin, "Content-Type": "application/json",
            "Cache-Control": "no-store",
        }
        if admin.startswith("eyJ"):
            headers["Authorization"] = "Bearer " + admin
        con = http.client.HTTPSConnection(supabase_host(self._project_ref), timeout=20)
        try:
            con.request(
                "POST", rpc,
                body=json.dumps(data, separators=(",", ":")).encode("utf-8"),
                headers=headers,
            )
            response = con.getresponse()
            status, body = response.status, response.read(MAX_RPC_RESPONSE + 1)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404, 409, 422):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200 or len(body) > MAX_RPC_RESPONSE:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(body)
        except (UnicodeError, ValueError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result


def create_live_journey_router(
    publishable_key: str | None, trusted_ingest_key: str | None = None,
    *, ocr: PDFOCRAdapter | None = None,
    rights_gate: SignedRightsGate | None = None,
) -> APIRouter:
    router = APIRouter()
    if not publishable_key:
        client = None
    elif rights_gate is not None:
        client = JourneyClient(
            publishable_key, trusted_ingest_key, ocr=ocr, rights_gate=rights_gate,
        )
    else:
        client = JourneyClient(publishable_key, trusted_ingest_key, ocr=ocr)

    def active(authorization: str | None) -> tuple[JourneyClient, str]:
        if client is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return client, _token(authorization)

    @router.get("/dev/live/create-organizations")
    def create_organizations(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.call_create_organizations(bearer)

    @router.post("/dev/live/matters")
    def create(body: MatterCreate, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.call(bearer, "create", request_id=str(body.request_id),
                      data={"org_id": str(body.org_id), "name": body.name})

    @router.post("/dev/live/matters/{case_id}/sources")
    def register(case_id: str, body: OriginalRegister,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.call(bearer, "register", case_id=case_id, request_id=str(body.request_id),
                      data=body.model_dump(mode="json", exclude={"request_id"}))

    @router.post("/dev/live/matters/{case_id}/sources/{document_id}/{version_id}/upload")
    def upload(case_id: str, document_id: str, version_id: str, body: OriginalUpload,
               authorization: str | None = Header(default=None)) -> dict[str, object]:
        c, bearer = active(authorization)
        return c.upload(bearer, case_id, document_id, version_id, body.content_base64)

    @router.post("/dev/live/matters/{case_id}/sources/{document_id}/{version_id}/ingest")
    def ingest(case_id: str, document_id: str, version_id: str, request_id: UUID,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.ingest(bearer, case_id, document_id, version_id, str(request_id))

    @router.post("/dev/live/matters/{case_id}/briefs")
    def brief(case_id: str, body: AuthoredBrief,
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.call(bearer, "brief", case_id=case_id, request_id=str(body.request_id),
                      data=body.model_dump(mode="json", exclude={"request_id"}))

    @router.get("/dev/live/matters/{case_id}/manifest")
    def bundle_manifest(case_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.bundle_manifest(bearer, case_id)

    @router.get("/dev/live/matters/{case_id}/state")
    def state(case_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        c, bearer = active(authorization)
        return c.call(bearer, "state", case_id=case_id)

    @router.post("/dev/live/matters/{case_id}/briefs/{brief_version_id}/evidence/search")
    def signed_evidence_search(
        case_id: str, brief_version_id: str, body: SignedEvidenceSearch,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        c, bearer = active(authorization)
        data = c.call(bearer, "state", case_id=case_id)
        briefs, sources = data.get("briefs"), data.get("sources")
        if not isinstance(briefs, list) or not briefs or not isinstance(sources, list) or len(sources) != 1:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        # Do not hand a Word host a stale document or a guessed matter/source.
        if briefs[0].get("brief_version_id") != _uuid(brief_version_id):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        source = sources[0]
        if c.rights_gate is not None:
            c.rights_gate.require(
                bearer=bearer, case_id=case_id,
                document_id=str(source.get("document_id", "")),
                version_id=str(source.get("version_id", "")),
                action=Action.INDEX_FOR_SEARCH,
            )
        text = source.get("text")
        manifest = source.get("parse_manifest")
        if not isinstance(text, str) or not isinstance(source.get("original_sha"), str):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if manifest is not None and not isinstance(manifest, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        found: list[dict[str, object]] = []
        start = 0
        # Exact offsets in the persisted representation. No fuzzy matches,
        # unverified page numbers, or invented Stuk/Pièce citations.
        while len(found) < 12:
            at = text.find(body.query, start)
            if at < 0:
                break
            end = at + len(body.query)
            page = None
            locator = "unmapped"
            if manifest:
                for block in manifest.get("blocks", []):
                    if block["start"] <= at and end <= block["end"]:
                        locator = str(block["locator"])
                        if isinstance(block.get("page_index"), int):
                            page = block["page_index"] + 1
                        break
            found.append({
                "source_id": source["document_id"], "source_version_id": source["version_id"],
                "source_sha256": source["original_sha"], "representation_id": source["representation_sha"],
                "locator": locator, "page": page, "start": at, "end": end,
                "text": text[max(0, at - 100):min(len(text), end + 100)],
                "citation": None,
            })
            start = end
        coverage = "partial" if manifest and manifest.get("complete") is False else "complete"
        return {
            "schema": "caseproof-evidence-search-v1", "case_id": case_id,
            "brief_version_id": brief_version_id, "exhibit_revision": 1,
            "coverage": coverage, "omitted_sources": 1 if coverage == "partial" else 0,
            "source_media_type": source.get("media_type", "text/plain"),
            "source_manifest": manifest, "hits": found,
            "status": "unconfirmed_source_no_citation_authority",
        }

    @router.get("/dev/live/matters/{case_id}/briefs/{brief_version_id}/evidence/{document_id}/versions/{version_id}/original")
    def signed_evidence_original(
        case_id: str, brief_version_id: str, document_id: str, version_id: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        c, bearer = active(authorization)
        data = c.call(bearer, "state", case_id=case_id)
        briefs, sources = data.get("briefs"), data.get("sources")
        if (not isinstance(briefs, list) or not briefs or
            briefs[0].get("brief_version_id") != _uuid(brief_version_id) or
            not isinstance(sources, list) or len(sources) != 1):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        source = sources[0]
        if source.get("document_id") != _uuid(document_id) or source.get("version_id") != _uuid(version_id):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        try:
            original = c.library.read(bearer=bearer, case_id=case_id,
                document_id=document_id, version_id=version_id)
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        if hashlib.sha256(original).hexdigest() != source.get("original_sha"):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return Response(original, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename=caseproof-original",
            "X-CaseProof-Original-SHA256": source["original_sha"],
            "X-CaseProof-Original-Media-Type": source.get("media_type", "text/plain"),
        })

    @router.post("/dev/live/matters/{case_id}/sources/{document_id}/{version_id}/crop")
    def signed_source_crop(
        case_id: str, document_id: str, version_id: str, body: SignedCropRequest,
        authorization: str | None = Header(default=None),
    ) -> Response:
        c, bearer = active(authorization)
        # Signed state enforces the current matter grant before touching Storage.
        state = c.call(bearer, "state", case_id=_uuid(case_id))
        sources = state.get("sources")
        if not isinstance(sources, list):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        matching = [
            source for source in sources
            if source.get("document_id") == _uuid(document_id)
            and source.get("version_id") == _uuid(version_id)
        ]
        if len(matching) != 1 or matching[0].get("media_type") != "application/pdf":
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        source = matching[0]
        if c.rights_gate is not None:
            c.rights_gate.require(
                bearer=bearer, case_id=case_id,
                document_id=document_id, version_id=version_id,
                action=Action.PROCESS,
            )
        reference, geometry = c.read_geometry(bearer, version_id, body.page_number)
        if reference.original_sha256 != source.get("original_sha"):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        words = geometry.get("words")
        if not isinstance(words, list) or not any(
            isinstance(w, dict)
            and w.get("left") == body.left and w.get("top") == body.top
            and w.get("width") == body.width and w.get("height") == body.height
            for w in words
        ):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        try:
            original = c.library.read(
                bearer=bearer, case_id=case_id,
                document_id=document_id, version_id=version_id,
            )
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        if hashlib.sha256(original).hexdigest() != source.get("original_sha"):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            remote_rasterizer = getattr(c._ocr, "rasterize_page", None)
            png = crop_scanned_pdf(
                original, page_number=body.page_number,
                box=CropBox(body.left, body.top, body.width, body.height),
                rasterizer=(
                    (lambda data, page: remote_rasterizer(data, page_number=page))
                    if callable(remote_rasterizer)
                    else None
                ),
            )
        except OCRUnavailable:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        return Response(
            png, media_type="image/png",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "X-CaseProof-Original-SHA256": source["original_sha"]},
        )

    return router
