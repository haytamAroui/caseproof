"""Loopback workspace intake over installed signed journey/dossier authorities.

Variable multi-exhibit development contract: one DOCX brief, one UTF-8
inventory and 1-50 PDF exhibits (3-52 sources total). Supports both legacy
bundle upload and staged manifest + per-file raw byte upload with recovery.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, TypeVar
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from application.capacity_envelope import (
    MAX_BASE64_CHARS,
    MAX_EXHIBITS,
    MAX_INTAKE_BYTES,
    MAX_INVENTORY_BYTES,
    MAX_INVENTORY_IDENTITIES,
    MAX_PDF_PAGES,
    MAX_SOURCE_BYTES,
    MAX_SOURCE_COUNT,
    MAX_TOTAL_DOSSIER_PAGES,
    MIN_EXHIBITS,
    MIN_SOURCE_COUNT,
    refusal_reason,
)
from application.data_rights import Action
from application.documents.file_boundary import DOCX, validate_original_container
from application.extraction.contracts import ExtractionError
from application.litigation.inventory_matching import IntakeMatchingSummary, build_intake_matching
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, IdentityConfirmation, InventoryReviewException
from apps.api.intake_diagnostics import PreserveOutcome, PreserveStage, preserve_attempt, preserve_stage
from apps.api.litigation_evidence_app import _token
from apps.api.litigation_live_journey import HOST, JourneyClient, MatterCreate, safe_original_filename
from apps.api.signed_bundle_read import BundleReadRetryable, BundleReadUnavailable
from apps.api.signed_document_parse import parse_verified_original
from apps.api.signed_supabase_originals import (
    PrivateObjectNotVisible,
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageExists,
    PrivateStorageFailure,
    PrivateStorageOutcomeUnknown,
)
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from domains.disputes.reference_detection import detect_exhibit_references

_EXPECTED_MEDIA = {
    "draft": DOCX,
    "inventory": "text/plain",
    "exhibit": "application/pdf",
}
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_ReadT = TypeVar("_ReadT")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ManifestSourceItem(Contract):
    role: Literal["draft", "inventory", "exhibit"]
    filename: str = Field(min_length=1, max_length=128)
    media_type: Literal[
        "text/plain",
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_length: int = Field(ge=1, le=MAX_SOURCE_BYTES)


class IntakeFile(ManifestSourceItem):
    content_base64: str = Field(min_length=1, max_length=MAX_BASE64_CHARS)


def _validate_bundle_composition(files: list[ManifestSourceItem] | list[IntakeFile]) -> None:
    drafts = sum(1 for f in files if f.role == "draft")
    inventories = [f for f in files if f.role == "inventory"]
    exhibits = sum(1 for f in files if f.role == "exhibit")
    if (
        not MIN_SOURCE_COUNT <= len(files) <= MAX_SOURCE_COUNT
        or drafts != 1
        or len(inventories) != 1
        or not MIN_EXHIBITS <= exhibits <= MAX_EXHIBITS
        or len({f.filename for f in files}) != len(files)
        or sum(f.byte_length for f in files) > MAX_INTAKE_BYTES
        or inventories[0].byte_length > MAX_INVENTORY_BYTES
        or any(f.media_type != _EXPECTED_MEDIA[f.role] for f in files)
    ):
        raise ValueError(
            "one draft, one inventory (<=1 MiB) and 1 to 50 uniquely named PDFs required"
        )


class PreflightReceipt(Contract):
    pages: int = Field(ge=0, le=MAX_PDF_PAGES, strict=True)
    proof: str = Field(pattern=r"^[0-9a-f]{64}$")


def _binding(case: str, role: str, digest: str, size: int, pages: int) -> dict[str, Any]:
    return {"scope": "intake-preflight-v1", "case": case, "role": role,
            "sha256": digest, "size": size, "pages": pages}


class ManifestReservationCommand(Contract):
    checks: list[PreflightReceipt] = Field(default_factory=list, max_length=MAX_SOURCE_COUNT)
    request_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    files: list[ManifestSourceItem] = Field(min_length=MIN_SOURCE_COUNT, max_length=MAX_SOURCE_COUNT)

    @model_validator(mode="after")
    def coherent(self) -> ManifestReservationCommand:
        if str(UUID(self.request_id)) != self.request_id:
            raise ValueError("canonical request required")
        _validate_bundle_composition(self.files)
        return self


class IntakeCommand(Contract):
    request_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    files: list[IntakeFile] = Field(min_length=MIN_SOURCE_COUNT, max_length=MAX_SOURCE_COUNT)

    @model_validator(mode="after")
    def coherent(self) -> IntakeCommand:
        if str(UUID(self.request_id)) != self.request_id:
            raise ValueError("canonical request required")
        _validate_bundle_composition(self.files)
        return self


class Organization(Contract):
    org_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    name: str = Field(min_length=1, max_length=160)


class OrganizationView(Contract):
    schema_version: Literal["caseproof-workspace-create-orgs-v1"] = Field(alias="schema")
    organizations: list[Organization] = Field(max_length=100)


class CreatedMatter(Contract):
    schema_version: Literal["caseproof-workspace-created-v1"] = Field(alias="schema")
    case_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    request_id: str = Field(pattern=r"^[0-9a-f-]{36}$")


class SourceView(Contract):
    role: Literal["draft", "inventory", "exhibit"]
    filename: str = Field(min_length=1, max_length=128)
    document_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    version_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_length: int = Field(ge=1, le=MAX_SOURCE_BYTES)
    media_type: str = Field(max_length=100)
    page_count: int | None = Field(default=None, ge=0, le=MAX_PDF_PAGES)
    processing: Literal["preserved", "text_extracted", "partial", "unavailable"]
    readback: Literal["verified", "unknown", "integrity_mismatch"] = "unknown"


class IntakeView(Contract):
    schema_version: Literal["caseproof-workspace-intake-v1"] = Field(alias="schema")
    case_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    bundle_signature: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    brief_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")
    sources: list[SourceView] = Field(max_length=MAX_SOURCE_COUNT)
    entries: list[IdentityConfirmation] = Field(max_length=512)
    exceptions: list[InventoryReviewException] = Field(default_factory=list, max_length=64)
    confirmation_id: str | None = Field(default=None, max_length=128)
    inventory_complete: bool
    readback_complete: bool
    matching: IntakeMatchingSummary | None = None
    capacity_proof: str | None = Field(default=None, max_length=400)
    total_pdf_pages: int = Field(default=0, ge=0)
    max_total_dossier_pages: int = Field(default=MAX_TOTAL_DOSSIER_PAGES, ge=1)


class SourceUploadReceipt(Contract):
    schema_version: Literal["caseproof-workspace-source-upload-v1"] = Field(alias="schema")
    case_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    source: SourceView
    total_pdf_pages: int = Field(ge=0)
    readback_complete: bool


def _classify_file_error(exc: Exception, *, role: str) -> tuple[str, str]:
    text = str(exc).lower()
    if "encrypted" in text or "password" in text or "locked" in text:
        return "ENCRYPTED_OR_LOCKED", "File is encrypted or password-protected and cannot be verified."
    if "digest" in text or "size" in text:
        return "DIGEST_MISMATCH", "File size or SHA-256 digest did not match the submitted bytes."
    if "media" in text:
        return "MEDIA_TYPE_MISMATCH", "File media type does not match its declared role."
    if "filename" in text or "path" in text or "unsafe" in text:
        return "FILENAME_INVALID", "Filename contains disallowed characters or path segments."
    if "inventory" in text:
        return "INVALID_INVENTORY", "Inventory text is malformed or exceeds bounds."
    if role == "draft":
        return "CORRUPT_OR_UNREADABLE", "DOCX draft failed container or bounded parser verification."
    if role == "exhibit":
        return "CORRUPT_OR_UNREADABLE", "PDF exhibit failed container or bounded parser verification."
    return "CORRUPT_OR_UNREADABLE", "File failed container or format validation."


def _validate_inventory_bytes(raw: bytes) -> None:
    if len(raw) > MAX_INVENTORY_BYTES or "\x00" in raw.decode("utf-8"):
        raise ValueError("invalid inventory")
    candidates = detect_exhibit_references(raw.decode("utf-8"), region="inventory")
    identities = {
        ("stuk" if r.label.startswith("stuk") else "piece", r.number) for r in candidates
    }
    if len(identities) > MAX_INVENTORY_IDENTITIES:
        raise HTTPException(
            422,
            f"Inventory supports at most {MAX_INVENTORY_IDENTITIES} distinct Stuk/PiÃ¨ce identities; no files written.",
        )


def preflight(command: IntakeCommand) -> list[bytes]:
    originals: list[bytes] = []
    file_errors: list[dict[str, str]] = []
    valid_files: list[str] = []
    pdf_page_counts: list[int] = []
    inventory = next(f.byte_length for f in command.files if f.role == "inventory")
    reason = refusal_reason(
        source_count=len(command.files),
        byte_lengths=[f.byte_length for f in command.files],
        inventory_bytes=inventory,
        pdf_page_counts=[],
    )
    if reason:
        raise HTTPException(422, reason + "; no originals written")
    for source in command.files:
        try:
            safe_original_filename(source.filename)
            raw = base64.b64decode(source.content_base64, validate=True)
            if len(raw) != source.byte_length or hashlib.sha256(raw).hexdigest() != source.sha256:
                raise ValueError("digest/size mismatch")
            expected = _EXPECTED_MEDIA[source.role]
            if source.media_type != expected:
                raise ValueError("role/media mismatch")
            validate_original_container(raw, expected)
            if source.role == "inventory":
                _validate_inventory_bytes(raw)
            else:
                _, manifest = parse_verified_original(
                    document_id="preflight", version_id="preflight", data=raw, media_type=expected
                )
                if source.role == "exhibit":
                    pdf_page_counts.append(len(manifest["pages"]))
        except (ValueError, UnicodeError, binascii.Error, ExtractionError) as exc:
            code, msg = _classify_file_error(exc, role=source.role)
            file_errors.append(
                {
                    "filename": source.filename,
                    "role": source.role,
                    "code": code,
                    "message": msg,
                }
            )
            continue
        originals.append(raw)
        valid_files.append(source.filename)
    if file_errors:
        raise HTTPException(
            422,
            {
                "message": "An original failed size, digest, filename or format validation; no files written.",
                "files_written": False,
                "file_errors": file_errors,
                "valid_files": valid_files,
            },
        )
    page_reason = refusal_reason(
        source_count=len(command.files),
        byte_lengths=[f.byte_length for f in command.files],
        inventory_bytes=inventory,
        pdf_page_counts=pdf_page_counts,
    )
    if page_reason:
        raise HTTPException(422, page_reason + "; no originals written")
    return originals


class WorkspaceIntake:
    _MAX_VERIFIED_PAGE_ENTRIES = 4096
    _MAX_TRACKED_CASES = 128

    def __init__(self, client: JourneyClient, store: DossierStore):
        self.client, self.store = client, store
        self._state_lock = threading.Lock()
        self._verified_pages: dict[tuple[str, str, str, int], int] = {}
        self._known_absent: dict[str, set[str]] = {}
        # A local speed hint only; cold workers still enforce the same page ceiling.
        self._preflighted: dict[tuple[str, str], str] = {}

    _PROOF_TTL = 900

    @staticmethod
    def _session(bearer: str) -> str:
        # Bind to this exact currently-authenticated session without storing its credential.
        return hashlib.sha256(bearer.encode()).hexdigest()

    @staticmethod
    def _scope(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        fields = ("version_id", "document_id", "filename", "role", "media_type", "sha256", "byte_length")
        return sorted(tuple(r[k] for k in fields) for r in rows)

    def _capacity_binding(self, bearer: str, case: str, tenant: str, rows: list[dict[str, Any]],
                          counts: list[int], expires: int) -> dict[str, Any]:
        return {"scope": "intake-bundle-capacity-v1", "case": case, "tenant": tenant,
                "session_sha256": self._session(bearer), "sources": self._scope(rows),
                "counts": counts, "expires": expires}

    def _issue_capacity(self, bearer: str, case: str, rows: list[dict[str, Any]], command: ManifestReservationCommand) -> str:
        # Issue only AFTER every original preflight receipt passed and the signed
        # registry returned the exact requested manifest, with immutable server identities.
        by_name = {s.filename: (s, c) for s, c in zip(command.files, command.checks, strict=True)}
        if (len(rows) != len(by_name) or {r["filename"] for r in rows} != set(by_name)
                or len({r["version_id"] for r in rows}) != len(rows)
                or len({r["document_id"] for r in rows}) != len(rows)
                or any(any(r.get(k) != v for k, v in by_name[r["filename"]][0].model_dump().items()) for r in rows)):
            raise HTTPException(409, "bundle_manifest_changed")
        try:
            ref, _ = self.client.library.source(bearer=bearer, case_id=case, document_id=rows[0]["document_id"],
                                                version_id=rows[0]["version_id"])
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        counts = [by_name[r["filename"]][1].pages for r in sorted(rows, key=lambda x: x["version_id"])
                  if r["role"] == "exhibit"]
        if not all(1 <= n <= MAX_PDF_PAGES for n in counts) or sum(counts) > MAX_TOTAL_DOSSIER_PAGES:
            raise HTTPException(422, "CAPACITY_TOTAL_DOSSIER_PAGES")
        expires = int(time.time()) + self._PROOF_TTL
        stamp = self.store.receipt(self._capacity_binding(bearer, case, str(ref.org_id), rows, counts, expires))
        return f"{expires}:" + ",".join(map(str, counts)) + ":" + stamp

    def _verify_capacity(self, bearer: str, case: str, tenant: str, rows: list[dict[str, Any]],
                         target: str, actual_pages: int, proof: str | None) -> bool:
        if proof is None:
            with self._state_lock:
                proof = self._preflighted.get((case, self._session(bearer)))
        if proof is None:
            return False
        m = re.fullmatch(r"([0-9]{10}):([1-9][0-9]{0,2}(?:,[1-9][0-9]{0,2}){0,49}):([0-9a-f]{64})", proof) if len(proof) <= 400 else None
        if not m:
            raise HTTPException(422, "invalid_bundle_page_proofs")
        expires, counts = int(m[1]), list(map(int, m[2].split(",")))
        ids = sorted(r["version_id"] for r in rows if r["role"] == "exhibit")
        if (len(ids) != len(counts) or len(set(ids)) != len(ids) or target not in ids
                or any(n > MAX_PDF_PAGES for n in counts)
                or not self.store.verify_receipt(self._capacity_binding(bearer, case, tenant, rows, counts, expires), m[3])):
            raise HTTPException(422, "invalid_bundle_page_proofs")
        now = int(time.time())
        if not now < expires <= now + self._PROOF_TTL:
            raise HTTPException(409, "bundle_page_preflight_required")
        if counts[ids.index(target)] != actual_pages:
            raise HTTPException(422, "bundle_target_page_count_changed")
        if sum(counts) > MAX_TOTAL_DOSSIER_PAGES:
            raise HTTPException(422, "CAPACITY_TOTAL_DOSSIER_PAGES")
        return True

    def _observed_status(
        self, bearer: str, case: str, row: Mapping[str, Any]
    ) -> tuple[Literal["verified", "unknown", "integrity_mismatch"], bool]:
        try:
            raw = self.client.library.read(
                bearer=bearer, case_id=case, document_id=row["document_id"], version_id=row["version_id"]
            )
        except PrivateStorageDenied:
            return "unknown", True  # missing and masked are indistinguishable
        except PrivateStorageFailure:
            return "unknown", False  # an outage is not even a negative observation
        return ("verified" if len(raw) == row["byte_length"] and hashlib.sha256(raw).hexdigest() == row["sha256"]
                else "integrity_mismatch"), False

    def _read_one_status(
        self, bearer: str, case: str, row: Mapping[str, Any]
    ) -> Literal["verified", "unknown", "integrity_mismatch"]:
        return self._observed_status(bearer, case, row)[0]

    def _record_verified_pages(
        self, case: str, version_id: str, sha256: str, byte_length: int, pages: int
    ) -> None:
        key = (case, version_id, sha256, byte_length)
        with self._state_lock:
            if key not in self._verified_pages and len(self._verified_pages) >= self._MAX_VERIFIED_PAGE_ENTRIES:
                del self._verified_pages[next(iter(self._verified_pages))]
            self._verified_pages[key] = pages
            absent = self._known_absent.get(case)
            if absent is not None:
                absent.discard(version_id)

    def register(
        self, bearer: str, case: str, request: str, metadata: list[dict[str, Any]]
    ) -> dict[str, Any]:
        con = http.client.HTTPSConnection(HOST, timeout=30)
        try:
            con.request(
                "POST",
                "/rest/v1/rpc/caseproof_dev_register_bundle",
                json.dumps({"p_case": str(UUID(case)), "p_request": request, "p_sources": metadata}).encode(),
                {
                    "apikey": self.client._key,
                    "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            response = con.getresponse()
            status, raw = response.status, response.read(131073)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status == 409:
            raise HTTPException(409, "Registration conflicts with the current bundle; reopen sources.")
        if status in (400, 401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200 or len(raw) > 131072:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
            if result["case_id"] != case or len(result["sources"]) != len(metadata):
                raise ValueError("scope mismatch")
            docs, versions = set(), set()
            for row, supplied in zip(result["sources"], metadata, strict=True):
                if any(row[k] != v for k, v in supplied.items()):
                    raise ValueError("metadata mismatch")
                for key in ("document_id", "version_id"):
                    if str(UUID(row[key])) != row[key] or UUID(row[key]).int == 0:
                        raise ValueError("identity invalid")
                docs.add(row["document_id"])
                versions.add(row["version_id"])
            if len(docs) != len(metadata) or len(versions) != len(metadata):
                raise ValueError("duplicate identity")
        except (ValueError, TypeError, KeyError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        return dict(result)

    def reserve(self, bearer: str, case: str, command: IntakeCommand) -> IntakeView:
        self.client.call(bearer, "state", case_id=case)
        preflight(command)
        metadata = [f.model_dump(exclude={"content_base64"}) for f in command.files]
        request = str(uuid5(UUID(case), json.dumps(metadata, sort_keys=True, separators=(",", ":"))))
        rows = self.register(bearer, case, request, metadata)["sources"]
        return IntakeView(
            schema="caseproof-workspace-intake-v1",
            case_id=case,
            sources=[SourceView(**r, processing="unavailable") for r in rows],
            entries=[],
            inventory_complete=False,
            readback_complete=False,
        )

    def register_manifest(
        self, bearer: str, case: str, command: ManifestReservationCommand
    ) -> IntakeView:
        """Reserve 3-52 source metadata records without buffering file bytes in JSON."""
        self.client.call(bearer, "state", case_id=case)
        inventory = next(f.byte_length for f in command.files if f.role == "inventory")
        reason = refusal_reason(
            source_count=len(command.files),
            byte_lengths=[f.byte_length for f in command.files],
            inventory_bytes=inventory,
            pdf_page_counts=[],
        )
        if reason:
            raise HTTPException(422, reason + "; no originals written")
        file_errors: list[dict[str, str]] = []
        valid_files: list[str] = []
        for source in command.files:
            try:
                safe_original_filename(source.filename)
                if source.media_type != _EXPECTED_MEDIA[source.role]:
                    raise ValueError("role/media mismatch")
            except ValueError as exc:
                code, msg = _classify_file_error(exc, role=source.role)
                file_errors.append(
                    {"filename": source.filename, "role": source.role, "code": code, "message": msg}
                )
            else:
                valid_files.append(source.filename)
        if file_errors:
            raise HTTPException(
                422,
                {
                    "message": "An original failed filename or media-type validation; no files registered.",
                    "files_written": False,
                    "file_errors": file_errors,
                    "valid_files": valid_files,
                },
            )
        if len(command.checks) != len(command.files):
            raise HTTPException(422, "content_preflight_required")
        for source, check in zip(command.files, command.checks, strict=True):
            binding = _binding(case, source.role, source.sha256, source.byte_length, check.pages)
            if not self.store.verify_receipt(binding, check.proof):
                raise HTTPException(422, "content_preflight_mismatch")
        if sum(check.pages for check in command.checks) > MAX_TOTAL_DOSSIER_PAGES:
            raise HTTPException(422, "CAPACITY_TOTAL_DOSSIER_PAGES")
        metadata = [f.model_dump() for f in command.files]
        request = str(uuid5(UUID(case), json.dumps(metadata, sort_keys=True, separators=(",", ":"))))
        rows = self.register(bearer, case, request, metadata)["sources"]
        proof = self._issue_capacity(bearer, case, rows, command)
        cache_key = (case, self._session(bearer))
        with self._state_lock:
            if cache_key not in self._preflighted and len(self._preflighted) >= self._MAX_TRACKED_CASES:
                del self._preflighted[next(iter(self._preflighted))]
            self._preflighted[cache_key] = proof
        if len(rows) > 1:
            with ThreadPoolExecutor(max_workers=min(8, len(rows))) as pool:
                observations = list(pool.map(lambda r: self._observed_status(bearer, case, r), rows))
        else:
            observations = [self._observed_status(bearer, case, r) for r in rows]
        with self._state_lock:
            if case not in self._known_absent and len(self._known_absent) >= self._MAX_TRACKED_CASES:
                del self._known_absent[next(iter(self._known_absent))]
            self._known_absent[case] = {
                row["version_id"]
                for row, (_, absent_or_masked) in zip(rows, observations, strict=True)
                if absent_or_masked
            }
        source_views = [
            SourceView(**row, processing="unavailable", readback=readback)
            for row, (readback, _) in zip(rows, observations, strict=True)
        ]
        if source_views and all(s.readback == "verified" for s in source_views):
            return self.context(bearer, case)
        matching = build_intake_matching(
            inventory_text=None,
            sources=[s.model_dump() for s in source_views],
        )
        return IntakeView(
            schema="caseproof-workspace-intake-v1",
            case_id=case,
            sources=source_views,
            capacity_proof=proof,
            entries=[],
            inventory_complete=False,
            readback_complete=False,
            matching=matching,
            total_pdf_pages=matching.total_pdf_pages,
            max_total_dossier_pages=MAX_TOTAL_DOSSIER_PAGES,
        )

    @preserve_attempt
    def upload_source_bytes(
        self,
        bearer: str,
        case: str,
        document_id: str,
        version_id: str,
        raw: bytes,
        expected_sha256: str,
        media_type: str | None = None,
        page_proofs: str | None = None,
    ) -> SourceUploadReceipt:
        """Validate, idempotently store, and read back one registered original file."""
        if not _HEX64_RE.fullmatch(expected_sha256):
            raise HTTPException(422, "invalid X-CaseProof-SHA256 header")
        if not 1 <= len(raw) <= MAX_SOURCE_BYTES:
            raise HTTPException(422, "CAPACITY_SOURCE_BYTES")
        with preserve_stage(PreserveStage.STATE):
            self.client.call(bearer, "state", case_id=case)
        with preserve_stage(PreserveStage.MANIFEST):
            manifest = self.client.bundle_manifest(bearer, case)["sources"]
            row = next(
                (
                    item
                    for item in manifest
                    if item.get("document_id") == document_id and item.get("version_id") == version_id
                ),
                None,
            )
            if row is None:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        params = dict(bearer=bearer, case_id=case, document_id=document_id, version_id=version_id)
        gate = getattr(self.store, "rights_gate", None)
        recovered = False

        def reauthorize() -> None:
            # Recovery must not reuse a stale active revision, scope or rights
            # grant, even though Storage itself also enforces actor access.
            with preserve_stage(PreserveStage.REBIND):
                self.client.call(bearer, "state", case_id=case)
                current = self.client.bundle_manifest(bearer, case)["sources"]
                if self._scope(current) != self._scope(manifest):
                    raise HTTPException(409, "bundle_manifest_changed")
                if gate is not None:
                    gate.require(**params, action=Action.PROCESS)

        def recover_read() -> None:
            nonlocal recovered
            if recovered:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            recovered = True
            reauthorize()

        def read_once_more_if_transient(read: Callable[[], _ReadT], stage: PreserveStage) -> _ReadT:
            try:
                with preserve_stage(stage):
                    return read()
            except PrivateReadTemporarilyUnavailable:
                recover_read()
                with preserve_stage(stage):
                    return read()

        try:
            ref, length = read_once_more_if_transient(lambda: self.client.library.source(**params),
                                                       PreserveStage.SOURCE_METADATA)
        except PrivateStorageDenied:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if (
            ref.sha256_hex != row["sha256"]
            or length != row["byte_length"]
            or ref.content_type != row["media_type"]
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        clean_media = media_type.split(";", 1)[0].strip().lower() if media_type else None
        if clean_media is not None and clean_media != row["media_type"]:
            raise HTTPException(422, "MEDIA_TYPE_MISMATCH")
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) != row["byte_length"] or digest != expected_sha256 or digest != row["sha256"]:
            raise HTTPException(422, "DIGEST_MISMATCH")
        if gate is not None:
            with preserve_stage(PreserveStage.INITIAL_RIGHTS):
                gate.require(
                    bearer=bearer,
                    case_id=case,
                    document_id=document_id,
                    version_id=version_id,
                    action=Action.PROCESS,
                )
        page_count: int | None = None
        processing: Literal["preserved", "text_extracted", "partial", "unavailable"] = "preserved"
        try:
            with preserve_stage(PreserveStage.PARSE):
                validate_original_container(raw, row["media_type"])
                if row["role"] == "inventory":
                    _validate_inventory_bytes(raw)
                else:
                    _, parsed_manifest = parse_verified_original(
                        document_id=document_id,
                        version_id=version_id,
                        data=raw,
                        media_type=row["media_type"],
                    )
                    if row["role"] == "exhibit":
                        page_count = len(parsed_manifest["pages"])
                        if not 1 <= page_count <= MAX_PDF_PAGES:
                            raise HTTPException(422, "CAPACITY_PDF_PAGES")
                        image_only = [p["pdf_page"] for p in parsed_manifest["pages"] if p["status"] == "needs_ocr"]
                        processing = "partial" if image_only else "text_extracted"
        except (ValueError, UnicodeError, ExtractionError) as exc:
            code, msg = _classify_file_error(exc, role=row["role"])
            raise HTTPException(
                422,
                {
                    "message": msg,
                    "files_written": False,
                    "file_errors": [
                        {"filename": row["filename"], "role": row["role"], "code": code, "message": msg}
                    ],
                    "valid_files": [],
                },
            ) from None

        # "Unknown" includes revocation and transient failures; it is not proof
        # of absence. An idempotent upload always reads the target as this actor.
        try:
            existing = read_once_more_if_transient(lambda: self.client.library.read(**params), PreserveStage.EXISTING)
        except PrivateObjectNotVisible:
            # Absence and object-level masking look alike. A separately
            # authorized non-upsert create may be attempted, never an overwrite.
            existing = None
        except PrivateStorageDenied:
            # Explicit actor refusal or a filtered source-metadata row is not
            # evidence of a missing object. Do not enter the create path.
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None

        # Compute cumulative PDF pages across other already-preserved exhibits before writing.
        # Reuse verified immutable page counts and register_manifest-observed absences on this worker
        # to avoid O(N^2) remote Storage re-reads and PDF re-parses during 52-file staged intake.
        total_pages = page_count or 0
        unknown_pdfs = 0
        all_verified = True
        to_probe: list[dict[str, Any]] = []
        cached_siblings: list[dict[str, Any]] = []
        with self._state_lock:
            absent_for_case = self._known_absent.get(case)
            for other in manifest:
                if other["version_id"] == version_id:
                    continue
                cache_key = (case, other["version_id"], other["sha256"], int(other["byte_length"]))
                cached_pages = self._verified_pages.get(cache_key)
                if cached_pages is not None:
                    total_pages += cached_pages
                    cached_siblings.append(other)
                elif absent_for_case is not None and other["version_id"] in absent_for_case:
                    all_verified = False
                    unknown_pdfs += int(other["role"] == "exhibit")
                else:
                    to_probe.append(other)

        def _probe_other(other: dict[str, Any]) -> tuple[dict[str, Any], Literal["verified", "unknown", "absent_or_masked", "integrity_mismatch", "parse_error"], int]:
            try:
                other_raw = self.client.library.read(
                    bearer=bearer,
                    case_id=case,
                    document_id=other["document_id"],
                    version_id=other["version_id"],
                )
            except PrivateStorageDenied:
                return (other, "absent_or_masked", 0)
            except PrivateStorageFailure:
                return (other, "unknown", 0)
            if len(other_raw) != other["byte_length"] or hashlib.sha256(other_raw).hexdigest() != other["sha256"]:
                return (other, "integrity_mismatch", 0)
            if other["role"] == "exhibit":
                try:
                    _, other_manifest = parse_verified_original(
                        document_id=other["document_id"],
                        version_id=other["version_id"],
                        data=other_raw,
                        media_type=other["media_type"],
                    )
                    return (other, "verified", len(other_manifest["pages"]))
                except ExtractionError:
                    return (other, "parse_error", 0)
            return (other, "verified", 0)

        with preserve_stage(PreserveStage.SIBLINGS) as sibling_outcome:
            if len(to_probe) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(to_probe))) as pool:
                    probed = list(pool.map(_probe_other, to_probe))
            else:
                probed = [_probe_other(other) for other in to_probe]
            if not all_verified or any(status != "verified" for _, status, _ in probed):
                sibling_outcome(PreserveOutcome.INCOMPLETE)
        for other, status, other_pages in probed:
            if status == "verified":
                total_pages += other_pages
                self._record_verified_pages(
                    case, other["version_id"], other["sha256"], int(other["byte_length"]), other_pages
                )
            else:
                all_verified = False
                unknown_pdfs += int(other["role"] == "exhibit")
                if status == "absent_or_masked":
                    with self._state_lock:
                        absent = self._known_absent.get(case)
                        if absent is not None:
                            absent.add(other["version_id"])

        if total_pages > MAX_TOTAL_DOSSIER_PAGES:
            raise HTTPException(422, "CAPACITY_TOTAL_DOSSIER_PAGES")
        if existing is not None:
            if existing != raw:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        else:
            if row["role"] == "exhibit":
                # Future/concurrent writers can fill every unknown sibling. Never
                # spend the same free pages twice, even on different workers or
                # a metadata-only legacy registration.
                with preserve_stage(PreserveStage.CAPACITY):
                    checked = self._verify_capacity(bearer, case, str(ref.org_id), manifest, version_id, page_count or 0, page_proofs)
                    if not checked and total_pages + unknown_pdfs * MAX_PDF_PAGES > MAX_TOTAL_DOSSIER_PAGES:
                        raise HTTPException(409, "bundle_page_preflight_required")
            if gate is not None:
                with preserve_stage(PreserveStage.PREWRITE_RIGHTS):
                    gate.require(bearer=bearer, case_id=case, document_id=document_id,
                                 version_id=version_id, action=Action.PROCESS)
            try:
                put_verified_readback = False
                try:
                    with preserve_stage(PreserveStage.CREATE):
                        self.client.library.put_once(data=raw, **params)
                    put_verified_readback = type(self.client.library) is SignedSourceLibrary
                except PrivateReadTemporarilyUnavailable:
                    # put_once includes signed lookups and a post-create
                    # read. We cannot infer whether its POST was sent. Only
                    # verify bytes, never re-enter put_once.
                    recover_read()
                except (PrivateStorageExists, PrivateStorageOutcomeUnknown):
                    # An existing or uncertain create can only be reconciled
                    # by independently reading the same immutable bytes.
                    reauthorize()
                except PrivateObjectNotVisible:
                    # Only the post-create verified read can report this;
                    # never infer a permission failure or replay the create.
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
                except PrivateStorageDenied:
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
                if not put_verified_readback:
                    readback = read_once_more_if_transient(lambda: self.client.library.read(**params),
                                                            PreserveStage.RECONCILE)
                    if readback != raw:
                        raise ValueError("readback differs")
            except (PrivateStorageFailure, ValueError):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None

        # Immutable parse metadata suffices for capacity, not for current
        # availability/integrity under this signed actor. Only pay for the
        # additional readback if this receipt could otherwise declare the
        # WHOLE manifest verified. Missing, masked and drifted siblings never
        # downgrade the independently verified current source, only the bundle.
        if all_verified and cached_siblings:
            with preserve_stage(PreserveStage.FINAL_BUNDLE) as bundle_outcome:
                with ThreadPoolExecutor(max_workers=min(8, len(cached_siblings))) as pool:
                    statuses = pool.map(lambda s: self._read_one_status(bearer, case, s), cached_siblings)
                    all_verified = all(status == "verified" for status in statuses)
                if not all_verified:
                    bundle_outcome(PreserveOutcome.INCOMPLETE)

        if gate is not None:
            with preserve_stage(PreserveStage.FINAL_RIGHTS):
                gate.require(bearer=bearer, case_id=case, document_id=document_id,
                             version_id=version_id, action=Action.PROCESS)
        self._record_verified_pages(
            case, version_id, row["sha256"], int(row["byte_length"]), page_count or 0
        )

        source_view = SourceView(
            **{
                k: row[k]
                for k in (
                    "role",
                    "filename",
                    "document_id",
                    "version_id",
                    "sha256",
                    "byte_length",
                    "media_type",
                )
            },
            page_count=page_count,
            processing=processing,
            readback="verified",
        )
        return SourceUploadReceipt(
            schema="caseproof-workspace-source-upload-v1",
            case_id=case,
            source=source_view,
            total_pdf_pages=total_pages,
            readback_complete=all_verified,
        )

    def upload(self, bearer: str, case: str, command: IntakeCommand) -> IntakeView:
        # Permission read before expensive parsing; the SQL/Storage also reauthorize writes.
        self.client.call(bearer, "state", case_id=case)
        originals = preflight(command)
        metadata = [f.model_dump(exclude={"content_base64"}) for f in command.files]
        registered = self.register(
            bearer,
            case,
            str(uuid5(UUID(case), json.dumps(metadata, sort_keys=True, separators=(",", ":")))),
            metadata,
        )
        try:
            # Validate all server refs and organization bindings before the first object write.
            refs = [
                self.client.library.source(
                    bearer=bearer, case_id=case, document_id=r["document_id"], version_id=r["version_id"]
                )
                for r in registered["sources"]
            ]
            if len({ref.org_id for ref, _ in refs}) != 1:
                raise ValueError("cross organization bundle")
            for (ref, length), row in zip(refs, registered["sources"], strict=True):
                if (
                    ref.sha256_hex != row["sha256"]
                    or length != row["byte_length"]
                    or ref.content_type != row["media_type"]
                ):
                    raise ValueError("registered original differs")
            for row, raw in zip(registered["sources"], originals, strict=True):
                params = dict(
                    bearer=bearer, case_id=case, document_id=row["document_id"], version_id=row["version_id"]
                )
                try:
                    existing = self.client.library.read(**params)
                except PrivateStorageDenied:
                    # Missing and masked are deliberately indistinguishable.
                    # Only the signed write policy may authorize a new object.
                    existing = None
                if existing is not None:
                    if existing != raw:
                        raise ValueError("existing original differs")
                    continue
                try:
                    self.client.library.put_once(data=raw, **params)
                except (PrivateStorageDenied, PrivateStorageExists, PrivateStorageOutcomeUnknown):
                    pass  # Only fresh signed readback below establishes completion.
                readback = self.client.library.read(**params)
                if readback != raw:
                    raise ValueError("readback differs")
        except (PrivateStorageFailure, ValueError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        result = self.context(bearer, case)
        if not result.readback_complete:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def context(self, bearer: str, case: str) -> IntakeView:
        # State handles empty matters. Bundle context is read only once a bundle exists.
        self.client.call(bearer, "state", case_id=case)
        con = http.client.HTTPSConnection(HOST, timeout=15)
        try:
            con.request(
                "GET",
                "/rest/v1/caseproof_private_source_versions?select=version_id&case_id=eq."
                + str(UUID(case))
                + "&limit=1",
                headers={
                    "apikey": self.client._key,
                    "Authorization": "Bearer " + bearer,
                    "Cache-Control": "no-store",
                },
            )
            response = con.getresponse()
            status, raw = response.status, response.read(8193)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status != 200 or len(raw) > 8192:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            rows = json.loads(raw)
            if not isinstance(rows, list):
                raise ValueError("invalid source state")
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not rows:
            return IntakeView(
                schema="caseproof-workspace-intake-v1",
                case_id=case,
                sources=[],
                entries=[],
                inventory_complete=False,
                readback_complete=False,
            )
        context = self.store.rpc(bearer, case, "context")
        try:
            sources, originals = self.store.sources(bearer, case)
        except BundleReadRetryable:
            # Only positively identified temporary signed-read failures reach here.
            # Do not launch a second 52-source scan and misdescribe its result as
            # missing uploads. Emit no source identity/receipt on this response.
            if self.store.rpc(bearer, case, "context") != context:
                raise HTTPException(409, "Intake changed during readback; refresh sources.") from None
            raise HTTPException(
                503, "Final bundle read temporarily unavailable.",
                headers={"X-CaseProof-Readback": "temporary", "Cache-Control": "no-store"},
            ) from None
        except BundleReadUnavailable:
            # Unobserved rows, failed integrity or an unknown transport outcome:
            # no retry hint, no second fanout, and no fabricated partial receipt.
            raise HTTPException(503, "Final bundle read unavailable.",
                                headers={"Cache-Control": "no-store"}) from None
        except AccessRejected:
            # A partial transfer is not absence and must not be called complete.
            # Reauthorize the manifest after failure; this does not recover bytes.
            self.client.call(bearer, "state", case_id=case)
            pending = self.client.bundle_manifest(bearer, case)["sources"]
            # Each state is independently established through a fresh signed read.
            # Missing and masked Storage objects remain indistinguishable.
            if len(pending) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(pending))) as pool:
                    pending_statuses = list(pool.map(lambda r: self._read_one_status(bearer, case, r), pending))
            else:
                pending_statuses = [self._read_one_status(bearer, case, r) for r in pending]
            partial_sources = [
                SourceView(
                    **{
                        k: row[k]
                        for k in (
                            "role",
                            "filename",
                            "document_id",
                            "version_id",
                            "sha256",
                            "byte_length",
                            "media_type",
                        )
                    },
                    processing="unavailable",
                    readback=readback,
                )
                for row, readback in zip(pending, pending_statuses, strict=True)
            ]
            partial_matching = build_intake_matching(
                inventory_text=None,
                sources=[s.model_dump() for s in partial_sources],
            )
            return IntakeView(
                schema="caseproof-workspace-intake-v1",
                case_id=case,
                bundle_signature=context["bundle_signature"],
                sources=partial_sources,
                entries=[],
                inventory_complete=False,
                readback_complete=False,
                matching=partial_matching,
                total_pdf_pages=partial_matching.total_pdf_pages,
                max_total_dossier_pages=MAX_TOTAL_DOSSIER_PAGES,
            )
        inventory = next((s for s in sources if s["role"] == "inventory"), None)
        confirmation = context.get("confirmation")
        payload = confirmation["payload"] if confirmation else {}
        entries = payload.get("entries", [])
        inventory_text: str | None = None
        if inventory:
            try:
                inventory_text = originals[inventory["version_id"]].decode("utf-8")
            except UnicodeError:
                inventory_text = None
        if not confirmation and inventory_text is not None:
            refs = detect_exhibit_references(inventory_text, region="inventory")
            entries = [
                {
                    "label": "stuk" if r.label.startswith("stuk") else "piece",
                    "number": r.number,
                    "source_version_id": None,
                    "pages": [],
                }
                for r in refs
            ]
            entries = list({(e["label"], e["number"]): e for e in entries}.values())
        projected = []
        for row in sources:
            partial = bool(row.get("image_only_pages") or row.get("parse_error"))
            projected.append(
                SourceView(
                    **{
                        k: row[k]
                        for k in (
                            "role",
                            "filename",
                            "document_id",
                            "version_id",
                            "sha256",
                            "byte_length",
                            "media_type",
                        )
                    },
                    page_count=row.get("page_count"),
                    processing="unavailable"
                    if row.get("parse_error")
                    else "partial"
                    if partial
                    else "text_extracted"
                    if row["role"] == "exhibit"
                    else "preserved",
                    readback="verified",
                )
            )
        current = self.store.rpc(bearer, case, "context")
        if current != context:
            raise HTTPException(409, "Intake changed during readback; refresh sources.")
        matching = build_intake_matching(
            inventory_text=inventory_text,
            sources=[s.model_dump() for s in projected],
            confirmed_entries=entries if confirmation else None,
        )
        if matching.total_pdf_pages > MAX_TOTAL_DOSSIER_PAGES:
            raise HTTPException(422, "CAPACITY_TOTAL_DOSSIER_PAGES")
        return IntakeView(
            schema="caseproof-workspace-intake-v1",
            case_id=case,
            bundle_signature=context["bundle_signature"],
            brief_id=next((s["version_id"] for s in sources if s["role"] == "draft"), None),
            sources=projected,
            entries=entries,
            exceptions=payload.get("exceptions", []),
            confirmation_id=confirmation["request_id"] if confirmation else None,
            inventory_complete=bool(payload.get("inventory_complete") and not payload.get("exceptions")),
            readback_complete=True,
            matching=matching,
            total_pdf_pages=matching.total_pdf_pages,
            max_total_dossier_pages=MAX_TOTAL_DOSSIER_PAGES,
        )


def create_workspace_intake_router(service: WorkspaceIntake | None) -> APIRouter:
    router = APIRouter()

    def active(header: str | None) -> tuple[WorkspaceIntake, str]:
        if service is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return service, _token(header)

    @router.get("/v2/workspace/intake/organizations")
    def organizations(authorization: str | None = Header(default=None)) -> OrganizationView:
        s, bearer = active(authorization)
        result = s.client.call_create_organizations(bearer)
        return OrganizationView(
            schema="caseproof-workspace-create-orgs-v1",
            organizations=[Organization(**r) for r in result["organizations"]],
        )

    @router.post("/v2/workspace/intake/matters")
    def create(body: MatterCreate, authorization: str | None = Header(default=None)) -> CreatedMatter:
        s, bearer = active(authorization)
        result = s.client.call(
            bearer,
            "create",
            request_id=str(body.request_id),
            data={"org_id": str(body.org_id), "name": body.name},
        )
        return CreatedMatter(
            schema="caseproof-workspace-created-v1",
            case_id=result["case_id"],
            request_id=str(body.request_id),
        )

    @router.get("/v2/workspace/intake/matters/{case_id}")
    def context(case_id: UUID, authorization: str | None = Header(default=None)) -> IntakeView:
        s, bearer = active(authorization)
        return s.context(bearer, str(case_id))

    @router.post("/v2/workspace/intake/matters/{case_id}/preflight/{role}")
    async def preflight_bytes(
        case_id: UUID, role: Literal["draft", "inventory", "exhibit"], request: Request,
        authorization: str | None = Header(default=None), x_caseproof_sha256: str = Header(default=""),
        content_type: str | None = Header(default=None),
    ) -> PreflightReceipt:
        from starlette.concurrency import run_in_threadpool

        s, bearer = active(authorization)
        case = str(case_id)
        await run_in_threadpool(s.client.call, bearer, "state", case_id=case)
        limit = MAX_INVENTORY_BYTES if role == "inventory" else MAX_SOURCE_BYTES
        buf = bytearray()
        async for chunk in request.stream():
            if len(buf) + len(chunk) > limit:
                raise HTTPException(413, "intake_body_too_large")
            buf.extend(chunk)
        raw = bytes(buf)
        media = _EXPECTED_MEDIA[role]
        digest = hashlib.sha256(raw).hexdigest()
        if not raw or content_type != media or digest != x_caseproof_sha256:
            raise HTTPException(422, "invalid_preflight_binding")
        pages = 0
        try:
            await run_in_threadpool(validate_original_container, raw, media)
            if role == "inventory":
                await run_in_threadpool(_validate_inventory_bytes, raw)
            else:
                _, parsed = await run_in_threadpool(
                    parse_verified_original, document_id="preflight", version_id="preflight",
                    data=raw, media_type=media,
                )
                if role == "exhibit":
                    pages = len(parsed["pages"])
                    if not 1 <= pages <= MAX_PDF_PAGES:
                        raise ValueError("invalid page count")
        except (ValueError, ExtractionError) as exc:
            raise HTTPException(422, _classify_file_error(exc, role=role)[0]) from None
        return PreflightReceipt(pages=pages, proof=s.store.receipt(_binding(case, role, digest, len(raw), pages)))

    @router.post("/v2/workspace/intake/matters/{case_id}/manifests")
    def reserve_manifest(
        case_id: UUID,
        body: ManifestReservationCommand,
        authorization: str | None = Header(default=None),
    ) -> IntakeView:
        s, bearer = active(authorization)
        return s.register_manifest(bearer, str(case_id), body)

    @router.post("/v2/workspace/intake/matters/{case_id}/sources/{document_id}/{version_id}/bytes")
    async def upload_bytes(
        case_id: UUID,
        document_id: UUID,
        version_id: UUID,
        request: Request,
        authorization: str | None = Header(default=None),
        x_caseproof_sha256: str = Header(default=""),
        x_caseproof_page_proofs: str | None = Header(default=None),
        content_type: str | None = Header(default=None),
    ) -> SourceUploadReceipt:
        from starlette.concurrency import run_in_threadpool

        s, bearer = active(authorization)
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_SOURCE_BYTES:
                raise HTTPException(413, "intake_body_too_large")
            chunks.append(chunk)
        return await run_in_threadpool(
            s.upload_source_bytes,
            bearer,
            str(case_id),
            str(document_id),
            str(version_id),
            b"".join(chunks),
            x_caseproof_sha256.strip().lower(),
            content_type,
            x_caseproof_page_proofs,
        )

    @router.post("/v2/workspace/intake/matters/{case_id}/reservations")
    def reserve(
        case_id: UUID, body: IntakeCommand, authorization: str | None = Header(default=None)
    ) -> IntakeView:
        s, bearer = active(authorization)
        return s.reserve(bearer, str(case_id), body)

    @router.post("/v2/workspace/intake/matters/{case_id}/sources")
    def upload(
        case_id: UUID, body: IntakeCommand, authorization: str | None = Header(default=None)
    ) -> IntakeView:
        s, bearer = active(authorization)
        return s.upload(bearer, str(case_id), body)

    return router
