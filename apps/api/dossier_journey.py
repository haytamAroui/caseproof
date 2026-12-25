"""Signed dossier orchestration; original bytes and current grants on every request."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import inspect
import io
import json
import os
import re
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from time import perf_counter
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import UUID, uuid4

if TYPE_CHECKING:
    from apps.write_authorizer.client import WriteAuthorizerPort

from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pypdf import PdfReader, PdfWriter

from application.capacity_envelope import (
    CAPACITY_POLICY,
    MAX_EXHIBITS,
    MAX_PDF_PAGES,
    MAX_SNAPSHOT_VISUAL_CROP_BYTES,
    MAX_TOTAL_DOSSIER_PAGES,
    MAX_VISUAL_WORKERS,
    VISUAL_BATCH_SIZE,
)
from application.data_rights import Action
from application.extraction.contracts import ExtractionError
from application.litigation.argument_review import build_argument_pairs
from application.litigation.claim_exhibit_candidates import InvalidClaimPhrase
from application.litigation.content_release import ContentRelease
from application.litigation.cross_exhibit_reconciliation import (
    AuthorizedExhibitPage,
    build_cross_exhibit_reconciliation,
)
from application.litigation.dossier_contracts import add_report_contract, assess_fidelity, quotation_context
from application.litigation.dossier_evidence_status import evidence_status
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.exhibit_claim_review import run_exhibit_claim_decision1
from application.litigation.exhibit_milestone_gap import compare_exhibit_milestone
from application.litigation.exhibit_reconciliation import build_exhibit_reconciliation
from application.litigation.legal_claim_selection import LegalClaimSelection, select_next_claim
from application.litigation.legal_discovery import DiscoveryIndex, DiscoveryRecord
from application.litigation.legal_discovery_catalog import CatalogDocument, CatalogIndex
from application.litigation.legal_discovery_history import HistoricalResearchPort, HistoryDisplayPolicy
from application.litigation.legal_discovery_locators import LocatorDisplayPolicy, ResearchLocatorIndex
from application.litigation.legal_model_pipeline import EVIDENCE_POLICY_VERSION, run_legal_review
from application.litigation.legal_model_review import prepare_legal_review_input
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.ocr_cache import InMemoryOCRPageCache, OCRCacheKey, OCRPageCache
from application.litigation.ocr_quality_gate import assess_ocr_passage_quality
from application.litigation.paragraph_drift import compare_paragraphs
from application.litigation.paraphrase_guard import guard_paraphrase
from application.litigation.pleading_evidence import project_pleading_evidence
from application.litigation.regional_fidelity import select_visual_assessment
from application.litigation.report_projection import render_dossier_export
from application.litigation.review_source_binding import project_review_source_bindings
from application.litigation.workspace_contract import DraftExcerptView, ReviewLedgerView
from apps.api.access_control import AccessFailure, AccessRejected, IdentityServiceUnavailable, InvalidBearer
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.dossier_ai_consent import mount_native_consent
from apps.api.dossier_claim_exhibits import (
    ClaimExhibitPreviewBody,
    preview_verified_exhibit_selection,
    search_verified_exhibits,
)
from apps.api.dossier_draft_revisions import DraftRevisionClient, stale_snapshot_conflict
from apps.api.dossier_model_advisor import DossierModelAdvisor
from apps.api.dossier_selected_claim import (
    SelectionUnavailable,
    frozen_source,
    once_per_selection,
    rebound_quote,
)
from apps.api.litigation_evidence_app import _token
from apps.api.litigation_headless_verification import DecisionBody
from apps.api.litigation_live_journey import (
    HOST,
    MAX_GEOMETRY_BATCH_PAGES,
    GeometryBatchFailure,
    GeometryBatchTemporarilyUnavailable,
    GeometryReadTemporarilyUnavailable,
    JourneyClient,
)
from apps.api.luna_run_ledger import digest_key
from apps.api.requesty_legal_review import DECISION_MODEL
from apps.api.requesty_multipass_adapter import LunaMultipassAdvisor
from apps.api.signed_bundle_read import ADMISSION_SECONDS, SourceRead, read_signed_bundle
from apps.api.signed_bundle_read import BundleReadRetryable as BundleReadRetryable
from apps.api.signed_bundle_read import BundleReadTransientExhausted as BundleReadTransientExhausted
from apps.api.signed_bundle_read import BundleReadUnavailable as BundleReadUnavailable
from apps.api.signed_document_parse import parse_verified_original
from apps.api.signed_supabase_originals import (
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageExists,
    PrivateStorageFailure,
    PrivateStorageOutcomeUnknown,
)
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from domains.disputes.dossier_verification import build_findings
from domains.disputes.exhibit_identity import InventoryStatus
from domains.disputes.page_labels import PAGE_LABEL_PATTERN
from domains.disputes.reference_detection import detect_exhibit_references
from infrastructure.legal_sources.regional.signed_vlaamse import RegionalService
from infrastructure.legal_sources.reviewed_access import ReviewedLawLibrary
from infrastructure.parsers.docx_claim_discovery import discover_docx_claim_candidates
from infrastructure.parsers.docx_correction_anchor import bound_locator, correction_anchor
from infrastructure.parsers.docx_paragraph_review_anchor import comparable_main_paragraphs, inspect_paragraph
from infrastructure.parsers.docx_reference_discovery import discover_docx_references
from infrastructure.parsers.docx_text_regions import MAX_PARAGRAPH_ROWS, extract_docx_text_regions
from infrastructure.parsers.dossier_docx_export import annotated_docx, corrected_docx_preview
from infrastructure.parsers.pdf_ocr import OCRUnavailable
from infrastructure.parsers.pdf_visual_fidelity import PDFVisualFidelity


def _dev_load_meter() -> Callable[[str], None]:
    """Opt-in fixed numeric timings for the protected DEV harness, never source metadata."""
    if (
        os.environ.get("CASEPROOF_DEV_SCALE_PHASE_TRACE") != "YES"
        or os.environ.get("CASEPROOF_SUPABASE_PROFILE") != "development"
    ):
        return lambda _: None
    start = perf_counter()

    def mark(phase: str) -> None:
        print(f"DEV_SCALE_LOAD {phase} {min(600_000, int((perf_counter() - start) * 1000))}", flush=True)

    return mark


MAX_GEOMETRY_READ_WORKERS = 8
MAX_GEOMETRY_BATCH_WORKERS = 4
GeometryPlan = list[tuple[str, str, int]]
GeometryProjection = dict[tuple[str, int], dict[str, Any] | None]


def _read_batched_geometry(
    client: JourneyClient, bearer: str, case_id: str, plan: GeometryPlan,
) -> dict[str, dict[str, Any]]:
    """Complete bounded batches, retaining only the exact requested crop projection.

    SQL explicitly distinguishes an authorized missing sidecar from a failed
    batch. A split is a size-control response, never an excuse to retry writes,
    ignore an upstream denial, or fall back to the old one-request-per-page RPC.
    """
    expected = {(version, page) for version, _, page in plan}
    if len(expected) != len(plan) or len(plan) > MAX_TOTAL_DOSSIER_PAGES:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    if not plan:
        return {}
    started = perf_counter()
    meter = _dev_load_meter()
    meter("GEOMETRY_START")
    meter("GEOMETRY_BATCH")
    complete: GeometryProjection = {}
    failed: list[tuple[GeometryPlan, AccessRejected]] = []

    def read(chunk: GeometryPlan) -> tuple[GeometryProjection | None, AccessRejected | None]:
        try:
            data = client.read_geometry_batch(bearer, case_id, chunk)
            if data is None:
                if len(chunk) <= 1:
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                return None, None
            if set(data) != {(version, page) for version, _, page in chunk}:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            result: GeometryProjection = {}
            for version, digest, page in chunk:
                value = data[(version, page)]
                if value is None:
                    result[(version, page)] = None
                    continue
                ref, payload = value
                if ref.original_sha256 != digest or ref.page_number != page:
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                words = payload.get("words")
                if not isinstance(words, list):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                if not words:
                    result[(version, page)] = None
                    continue
                word = words[0]
                if not isinstance(word, dict) or any(
                    type(word.get(k)) is not int or word[k] < minimum
                    for k, minimum in (("left", 0), ("top", 0), ("width", 1), ("height", 1))
                ):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                result[(version, page)] = {"crop": {
                    "page_number": page,
                    **{k: word[k] for k in ("left", "top", "width", "height")},
                    "geometry_sha256": ref.geometry_sha256,
                }}
            return result, None
        except AccessRejected as error:
            if isinstance(error, (GeometryBatchFailure, GeometryBatchTemporarilyUnavailable)):
                meter(error.category.value)
            return None, error

    def abort(error: AccessRejected) -> None:
        meter("GEOMETRY_UNAVAILABLE")
        raise error

    def halves(chunk: GeometryPlan) -> tuple[GeometryPlan, GeometryPlan]:
        meter("GEOMETRY_SPLIT")
        if len(chunk) <= 1 or perf_counter() - started >= 120.0:
            abort(AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
        mid = len(chunk) // 2
        return chunk[:mid], chunk[mid:]

    pending = [plan[start:start + MAX_GEOMETRY_BATCH_PAGES]
               for start in range(0, len(plan), MAX_GEOMETRY_BATCH_PAGES)]
    cap = 4 if len(plan) >= 16 else 1
    split_wave = False

    def read_wave(chunk: GeometryPlan) -> tuple[GeometryProjection | None, AccessRejected | None]:
        # A queued split may start later than its parent response. Recheck at
        # actual dispatch, not just when constructing the next wave.
        if split_wave and perf_counter() - started >= 120.0:
            return None, AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return read(chunk)

    while pending:
        # Bounded concurrent first wave / explicit splits only. Never dispatch
        # a split after the server has already established a definitive failure.
        with ThreadPoolExecutor(max_workers=min(MAX_GEOMETRY_BATCH_WORKERS, len(pending))) as pool:
            outcomes = list(pool.map(read_wave, pending))
        split: list[GeometryPlan] = []
        for chunk, (result, error) in zip(pending, outcomes, strict=True):
            if error is not None:
                failed.append((chunk, error))
            elif result is None:
                split.append(chunk)
            else:
                complete.update(result)
        definitive = next((error for _, error in failed
                           if not isinstance(error, GeometryReadTemporarilyUnavailable)), None)
        if definitive is not None:
            abort(definitive)
        if len(failed) > cap:
            abort(failed[0][1])
        pending = [part for chunk in split for part in halves(chunk)]
        split_wave = True

    def recover(chunk: GeometryPlan) -> None:
        if perf_counter() - started >= 120.0:
            abort(AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
        result, error = read(chunk)
        if error is not None:
            abort(error)
        if result is None:
            # A size split on the single recovery attempt is still explicit;
            # no child gets an additional retry in this sequential recovery.
            for part in halves(chunk):
                recover(part)
        else:
            complete.update(result)

    for chunk, _ in failed:
        meter("GEOMETRY_RETRY")
        recover(chunk)
    if set(complete) != expected:
        abort(AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
    geometry: dict[str, dict[str, Any]] = {}
    for version, _, page in plan:
        projection = complete[(version, page)]
        if projection is not None:
            geometry.setdefault(version, {})[str(page)] = projection
    return geometry


def _load_signed_geometry(
    client: JourneyClient, bearer: str, plan: GeometryPlan, *, case_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Read each unique mapped page under the same signed-user authorization.

    A missing/denied sidecar remains absent. Recover only a bounded subset of
    explicit transient failures of this read-only RPC; all remaining service
    failures abort. Build no projection until the ordered reads finish.
    """
    # Real signed dossier generation supplies the case and uses the batch RPC.
    # Only alternate/local source ports (or isolated read tests) retain the
    # single-read contract; there is no fallback after any signed batch failure.
    if case_id is not None and callable(getattr(client, "read_geometry_batch", None)):
        return _read_batched_geometry(client, bearer, case_id, plan)

    def read(entry: tuple[str, str, int]) -> tuple[dict[str, Any] | None, AccessRejected | None]:
        version, original_sha256, page = entry
        try:
            ref, payload = client.read_geometry(bearer, version, page)
        except AccessRejected as error:
            if error.http_status == 503:
                return None, error
            return None, None
        words = payload.get("words", [])
        if (
            ref.original_sha256 != original_sha256
            or not isinstance(words, list)
            or not words
            or not isinstance(words[0], dict)
        ):
            return None, None
        word = words[0]
        return ({
            "crop": {
                "page_number": page,
                **{k: word[k] for k in ("left", "top", "width", "height")},
                "geometry_sha256": ref.geometry_sha256,
            },
        }, None)

    started = perf_counter()
    meter = _dev_load_meter()
    meter("GEOMETRY_START")
    if len(plan) > 1:
        with ThreadPoolExecutor(max_workers=min(MAX_GEOMETRY_READ_WORKERS, len(plan))) as pool:
            outcomes = list(pool.map(read, plan))
    else:
        outcomes = [read(entry) for entry in plan]
    failed = [i for i, (_, error) in enumerate(outcomes) if error is not None]
    cap = 4 if len(plan) >= 16 else 1
    if 0 < len(failed) <= cap and all(
        isinstance(outcomes[i][1], GeometryReadTemporarilyUnavailable) for i in failed
    ):
        for i in failed:
            if perf_counter() - started >= 120.0:
                break
            meter("GEOMETRY_RETRY")
            outcomes[i] = read(plan[i])
            if outcomes[i][1] is not None:
                break
    geometry: dict[str, dict[str, Any]] = {}
    for (version, _, page), (outcome, error) in zip(plan, outcomes, strict=True):
        if error is not None:
            meter("GEOMETRY_UNAVAILABLE")
            raise error
        if outcome is not None:
            geometry.setdefault(version, {})[str(page)] = outcome
    return geometry


def _budget_snapshot_crops(report: dict[str, Any]) -> None:
    """Charge each serialized occurrence, even if findings share a region object."""
    groups: dict[str, list[dict[str, Any]]] = {}

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("crop_base64"), str):
                identity = str(value.get("region_id") or id(value))
                groups.setdefault(identity, []).append(value)
            for child in value.values():
                visit(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child)

    visit(report["visual_pages"])
    visit(report["findings"])
    remaining = MAX_SNAPSHOT_VISUAL_CROP_BYTES
    for copies in groups.values():
        cost = sum(len(region["crop_base64"]) for region in copies)
        if cost <= remaining:
            remaining -= cost
            continue
        for region in copies:
            region.pop("crop_base64", None)
            region["crop_omitted_for_snapshot_budget"] = True


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ExhibitSourceBinding(BaseModel):
    """Explicit ordered PDF part (and optional sub-PDF page span) for an exhibit."""

    model_config = ConfigDict(extra="forbid", strict=True)
    source_version_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    part_order: int = Field(default=1, ge=1, le=MAX_EXHIBITS)
    pdf_page_start: int | None = Field(default=None, ge=1, le=MAX_PDF_PAGES)
    pdf_page_end: int | None = Field(default=None, ge=1, le=MAX_PDF_PAGES)

    @model_validator(mode="after")
    def check_range(self) -> ExhibitSourceBinding:
        if (self.pdf_page_start is None) != (self.pdf_page_end is None):
            raise ValueError("pdf_page_start and pdf_page_end must be set together")
        if (
            self.pdf_page_start is not None
            and self.pdf_page_end is not None
            and self.pdf_page_start > self.pdf_page_end
        ):
            raise ValueError("pdf_page_start must be <= pdf_page_end")
        return self


class PageConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    space: Literal["printed", "bundle"]
    label: str = Field(min_length=1, max_length=12, pattern=PAGE_LABEL_PATTERN)
    pdf_page: int = Field(ge=1, le=MAX_PDF_PAGES)
    rationale: str = Field(min_length=3, max_length=500)
    source_version_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")


class IdentityConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: Literal["stuk", "piece"]
    number: str = Field(pattern=r"^\d{1,4}(?:bis|ter)?$")
    source_version_id: str | None = None
    source_bindings: list[ExhibitSourceBinding] = Field(default_factory=list, max_length=MAX_EXHIBITS)
    pages: list[PageConfirmation] = Field(default_factory=list, max_length=512)

    @model_validator(mode="after")
    def check_bindings(self) -> IdentityConfirmation:
        if not self.source_bindings:
            return self
        orders = [b.part_order for b in self.source_bindings]
        if sorted(orders) != list(range(1, len(orders) + 1)):
            raise ValueError("source_bindings part_order must be unique and contiguous from 1")
        if (
            len(self.source_bindings) == 1
            and self.source_version_id is not None
            and self.source_version_id != self.source_bindings[0].source_version_id
        ):
            raise ValueError("source_version_id conflicts with source_bindings")
        spans_by_source: dict[str, list[tuple[int | None, int | None]]] = {}
        for binding in self.source_bindings:
            span = (binding.pdf_page_start, binding.pdf_page_end)
            prior = spans_by_source.setdefault(binding.source_version_id, [])
            for prev_start, prev_end in prior:
                if prev_start is None or span[0] is None:
                    raise ValueError("duplicate whole-source binding for same PDF")
                if prev_end is not None and span[1] is not None and span[0] <= prev_end and prev_start <= span[1]:
                    raise ValueError("overlapping page spans for same PDF")
            prior.append(span)
        return self


class InventoryReviewException(BaseModel):
    """Versioned, source-anchored human observation, not a verified identity."""

    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    kind: Literal["detector_miss", "unsupported_notation"]
    citation: str = Field(min_length=3, max_length=200)
    rationale: str = Field(min_length=5, max_length=500)
    review_state: Literal["review_needed"] = "review_needed"


class InventoryConfirmation(BaseModel):
    # Generated JSON Schema must reject the same unsafe complete+pending state
    # as the Python model validator. Unique human citation pairs still need
    # application validation; JSON Schema cannot express composite uniqueness.
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        json_schema_extra={
            "allOf": [
                {
                    "if": {"properties": {"inventory_complete": {"const": True}}},
                    "then": {"properties": {"exceptions": {"maxItems": 0}}},
                }
            ]
        },
    )
    bundle_signature: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: str
    inventory_complete: bool
    entries: list[IdentityConfirmation] = Field(max_length=512)
    exceptions: list[InventoryReviewException] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def guard_exceptions(self) -> InventoryConfirmation:
        if self.exceptions and self.inventory_complete:
            raise ValueError("pending inventory exceptions cannot be declared complete")
        if len({(e.kind, e.citation) for e in self.exceptions}) != len(self.exceptions):
            raise ValueError("duplicate pending inventory exception")
        return self


class VerificationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    draft_language: Literal["nl", "fr", "en", "de"] | None = None
    source_languages: dict[str, Literal["nl", "fr", "en", "de"]] = Field(default_factory=dict, max_length=MAX_EXHIBITS)
    require_confirmed_inventory: bool = False


class DocxLocatorIdentity(BaseModel):
    """Version-bound identity for an exact editable DOCX paragraph."""

    model_config = ConfigDict(extra="forbid", strict=True)
    exact_text: str = Field(min_length=1, max_length=4000)
    prefix: str = Field(max_length=4000)
    suffix: str = Field(max_length=4000)
    occurrence_index: int = Field(ge=0, le=100000)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    paragraph_id: str | None = Field(default=None, pattern=r"^[0-9A-Fa-f]{8}$")
    source_version_id: str = Field(min_length=1, max_length=256)


class CorrectionPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    locator_identity: DocxLocatorIdentity | None = None

    @model_validator(mode="after")
    def check_locator_correspondence(self) -> CorrectionPreviewBody:
        if self.locator_identity is not None and self.locator_identity.exact_text != self.before:
            raise ValueError("locator exact text differs from correction before text")
        return self

    snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reference_id: str = Field(min_length=1, max_length=256)
    paragraph_index: int = Field(ge=0, le=100000)
    before: str = Field(min_length=1, max_length=4000)
    after: str = Field(max_length=4000)


class SelectedClaimBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    selection_id: str = Field(pattern=r"^law-[a-f0-9]{64}$")


class LunaMultipassBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enable_pass2: bool = True
    max_calls: int | None = Field(default=None, ge=0, le=40)


class QueueSelectionBody(BaseModel):
    """All selection coordinates are resolved on the server."""

    model_config = ConfigDict(extra="forbid", strict=True)


class ExhibitAdvisoryBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    queue_item_id: str = Field(pattern=r"^lclaim-[a-f0-9]{32}$")
    exhibit_reference_id: str = Field(pattern=r"^ref-[0-9]{4,5}$")
    paragraph_ordinal: int = Field(ge=1, le=256)


class StaleDossierConflict(HTTPException):
    def __init__(self) -> None:
        super().__init__(409, "snapshot is stale")


def reopen_for_mutation(
    store: DossierStore, bearer: str, case: str, brief: str, snapshot: str
) -> tuple[dict[str, Any], bytes]:
    try:
        report, original = store.reopen(bearer, case, brief, snapshot)
        gate = getattr(store, "rights_gate", None)
        if gate is not None:
            gate.require_bundle(
                bearer=bearer, case_id=case,
                sources=report.get("sources", []), action=Action.PROCESS,
            )
        return report, original
    except HTTPException as exc:
        if exc.status_code == 409:
            raise HTTPException(412, "snapshot is stale") from None
        raise


def validate_correction_target(
    original: bytes, finding: dict[str, Any], brief: str, command: CorrectionPreviewBody
) -> None:
    identity = command.locator_identity
    if command.before != finding.get("literal") or (
        identity is not None and identity.source_version_id != brief
    ):
        raise ValueError("correction does not match reference anchor")
    target = {**finding, "locator_identity": identity.model_dump() if identity is not None else None}
    if correction_anchor(original, target) != command.paragraph_index:
        raise ValueError("correction does not match reference anchor")


class CorrectionCommitBody(CorrectionPreviewBody):
    request_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


class CropBatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    region_ids: list[str] = Field(min_length=1, max_length=96)


class VisualDecisionBody(DecisionBody):
    reviewed_region_ids: list[str] = Field(default_factory=list, max_length=96)


def _derive_receipt_key(secret: str | None, *, allow_supabase_secret: bool = False) -> bytes | None:
    if (
        type(secret) is not str
        or len(secret) < 32
        or secret.startswith(("sb_publishable_", "eyJ"))
        or (not allow_supabase_secret and secret.startswith("sb_"))
    ):
        return None
    return hmac.digest(secret.encode(), b"caseproof:dossier-receipt:v1", "sha256")


class VisualInspector(Protocol):
    def inspect(self, raw: bytes, *, original_sha256: str, page_number: int) -> dict[str, Any]: ...


class _ParsedOriginals(dict[str, bytes]):
    """Per-load artifacts, separate from the metadata persisted in the report."""

    def __init__(self) -> None:
        super().__init__()
        self.pdf: dict[str, tuple[str, dict[str, Any]]] = {}


def _read_bound_original(
    read: Callable[..., bytes], resolve: Callable[[], dict[str, Any]], *, bearer: str, case_id: str,
) -> tuple[dict[str, Any], bytes]:
    """One verified original; recover a typed transient only through fresh signed scope."""
    source = resolve()
    document, version, digest, length = (
        source.get(key) for key in ("document_id", "version_id", "sha256", "byte_length")
    )
    if (not isinstance(document, str) or not document or not isinstance(version, str) or not version
            or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or type(length) is not int or length <= 0):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)

    def fetch() -> bytes:
        # The signed library performs fresh invoker metadata, a private GET
        # with a new nonce, and a final metadata recheck on EVERY attempt.
        return read(bearer=bearer, case_id=case_id, document_id=document, version_id=version)

    try:
        try:
            raw = fetch()
        except PrivateReadTemporarilyUnavailable:
            # Never retry against a stale active manifest. A historical
            # selection is instead rebound to its exact authenticated snapshot.
            if resolve() != source:
                raise HTTPException(409, "source snapshot changed") from None
            raw = fetch()
    except PrivateStorageDenied:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
    except PrivateStorageFailure:
        # The caller already resolved this exact source in its signed scope.
        # An unavailable transport/integrity result is not an access denial.
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
    if not isinstance(raw, bytes) or len(raw) != length or hashlib.sha256(raw).hexdigest() != digest:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    return source, raw


class DossierStore:
    def __init__(
        self,
        key: str,
        receipt_secret: str | None = None,
        *,
        rights_gate: SignedRightsGate | None = None,
        hmac_secret: str | None = None,
        previous_hmac_secrets: tuple[str, ...] | list[str] = (),
        legal_corpus_for: Callable[[str], LegalCorpusConfig | None] | None = None,
        reviewed_law_library: ReviewedLawLibrary | None = None,
        regional_law: RegionalService | None = None,
        write_authorizer: WriteAuthorizerPort | None = None,
        ocr_cache: OCRPageCache | None = None,
    ):
        self.key = key
        self.client = JourneyClient(key, rights_gate=rights_gate)
        self.rights_gate = rights_gate
        self.write_authorizer = write_authorizer
        self.revisions = DraftRevisionClient(key, receipt_secret, write_authorizer=write_authorizer)
        self.visual: VisualInspector | None = PDFVisualFidelity()
        self.ocr_cache: OCRPageCache = ocr_cache if ocr_cache is not None else InMemoryOCRPageCache()
        self.legal_corpus_for = legal_corpus_for
        self.regional_law = regional_law
        self.reviewed_law_library = reviewed_law_library
        # Domain-separated receipt key, never the public client key. When a
        # dedicated hmac_secret is provided (P1-7 custody separation), it is
        # strictly separated from the Supabase admin/service key and rejects
        # sb_* / JWT secrets fail-closed. No key is serialized, logged,
        # persisted in source, or accepted from HTTP.
        if hmac_secret is not None:
            self.receipt_key = _derive_receipt_key(hmac_secret, allow_supabase_secret=False)
            self.receipt_key_separated = True
        else:
            self.receipt_key = _derive_receipt_key(receipt_secret, allow_supabase_secret=True)
            self.receipt_key_separated = False
        rotated: list[bytes] = []
        for prior in previous_hmac_secrets:
            derived = _derive_receipt_key(prior, allow_supabase_secret=False)
            if derived is None:
                raise ValueError("previous HMAC receipt secret must be a dedicated >=32-char secret")
            rotated.append(derived)
        self.previous_receipt_keys: tuple[bytes, ...] = tuple(rotated)

    def rpc(self, bearer: str, case: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        con = http.client.HTTPSConnection(HOST, timeout=30)
        try:
            function = {
                "read": "caseproof_dossier_snapshot_read",
                "historical_read": "caseproof_dossier_historical_read",
                "edition_authorize": "caseproof_edition_review_authorize",
            }.get(action, "caseproof_dossier")
            params = (
                {"p_case": case, "p_snapshot": (data or {}).get("snapshot_hash")}
                if action in {"read", "historical_read"}
                else {"p_case": case} if action == "edition_authorize"
                else {"p_case": case, "p_action": action, "p_data": data or {}}
            )
            con.request(
                "POST",
                "/rest/v1/rpc/" + function,
                canonical(params).encode(),
                {
                    "apikey": self.key,
                    "Authorization": "Bearer " + bearer,
                    "Content-Type": "application/json",
                    "Cache-Control": "no-store",
                },
            )
            res = con.getresponse()
            status, raw = res.status, res.read(8_500_001)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status == 409:
            if stale_snapshot_conflict(raw):
                if action == "review":
                    raise HTTPException(412, "snapshot is stale")
                raise StaleDossierConflict()
            raise HTTPException(409, "stale dossier or idempotency conflict")
        if status != 200 or len(raw) > 8_500_000:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def release_actor(self, bearer: str) -> dict[str, str]:
        """Server-verified release identity; never trust browser-supplied names.

        A confirmed Auth email is an account label, not an attested legal name
        or a claim that this actor reviewed any particular finding.
        """
        try:
            verified = self.revisions.verifier.verify_bearer(bearer)
            user = self.revisions.verifier.user_lookup.get_verified_user(bearer)
        except InvalidBearer:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED) from None
        except IdentityServiceUnavailable:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        except Exception:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(user, dict) or user.get("id") != verified.subject_id:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        email = user.get("email")
        confirmed = user.get("email_confirmed_at")
        usable = (
            isinstance(email, str)
            and 3 <= len(email) <= 254
            and "@" in email
            and not any(ord(char) < 32 for char in email)
            and isinstance(confirmed, str)
            and bool(confirmed)
        )
        return {
            "actor_id": verified.subject_id,
            "actor_label": str(email) if usable else f"Account {verified.subject_id}",
            "actor_label_type": "confirmed_email" if usable else "account_id",
        }

    def export_rpc(
        self,
        bearer: str,
        case: str,
        action: str,
        release_id: str | None,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        """Signed reads; only trusted backend may persist a signed release."""
        if action not in {"authorize", "release", "status", "list", "artifact"}:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        payload: dict[str, Any] = {
            "p_case": case,
            "p_action": action,
            "p_export": release_id,
            "p_data": data,
        }
        if action == "release":
            if self.write_authorizer is not None:
                manifest = data.get("manifest")
                human_decisions = data.get("human_decisions")
                contents = data.get("contents")
                if (
                    not isinstance(release_id, str)
                    or not isinstance(manifest, dict)
                    or not isinstance(human_decisions, list)
                    or not isinstance(contents, dict)
                ):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                return self.write_authorizer.export_release(
                    bearer=bearer,
                    case_id=case,
                    release_id=release_id,
                    manifest=manifest,
                    human_decisions=human_decisions,
                    contents=contents,
                )
            # The API has already checked the signed report. A separate fresh
            # Auth /user lookup pins the actor before trusted PostgreSQL write.
            # No browser may invoke release RPC as service_role.
            key = self.revisions.trusted_key
            if not key:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            try:
                actor = self.revisions.verifier.verify_bearer(bearer)
            except InvalidBearer:
                raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED) from None
            except IdentityServiceUnavailable:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            payload["p_actor"] = actor.subject_id
            headers = {
                "apikey": key,
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            }
            if key.startswith("eyJ"):
                headers["Authorization"] = "Bearer " + key
        else:
            headers = {
                "apikey": self.key,
                "Authorization": "Bearer " + bearer,
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            }
        con = http.client.HTTPSConnection(HOST, timeout=60)
        try:
            con.request(
                "POST",
                "/rest/v1/rpc/caseproof_dossier_export_release",
                canonical(payload).encode(),
                headers,
            )
            response = con.getresponse()
            status, raw = response.status, response.read(16_000_001)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (400, 401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status == 409:
            raise HTTPException(409, "stale release or idempotency conflict")
        if status != 200 or len(raw) > 16_000_000:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(result, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return result

    def correction_status(
        self, bearer: str, case: str, brief: str, command: CorrectionCommitBody
    ) -> dict[str, Any]:
        """Read durable operation status without repeating a consequential write."""
        values = command.model_dump(exclude={"request_id"})
        if command.locator_identity is None:
            values.pop("locator_identity")
        digest = hashlib.sha256(canonical({"case": case, "brief": brief, **values}).encode()).hexdigest()
        status = self.revisions.reserve(
            bearer, case, command.request_id, "status", {"command_sha256": digest}
        )
        state = status.get("state")
        if state not in ("absent", "reserved", "active"):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if state in ("reserved", "active") and (
            status.get("parent_snapshot_hash") != command.snapshot_hash
            or status.get("reference_id") != command.reference_id
            or status.get("parent_version_id") != brief
        ):
            raise HTTPException(409, "correction operation differs from command")
        if state == "active":
            return {
                "state": "active",
                "version_id": status["version_id"],
                "committed": True,
                "requires_recheck": True,
            }
        return {"state": state, "committed": False, "requires_recheck": state == "reserved"}

    def correction_review_receipt(
        self, bearer: str, case: str, brief: str, snapshot: str, reference: str
    ) -> dict[str, Any]:
        """Signed read of an actor-specific persisted review; never trust a browser claim."""
        report = self.frozen_report(bearer, case, brief, snapshot)
        if not any(f.get("reference_id") == reference for f in report.get("findings", [])):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        try:
            actor = self.revisions.verifier.verify_bearer(bearer).subject_id
        except InvalidBearer:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED) from None
        except IdentityServiceUnavailable:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        ledger = self.rpc(bearer, case, "decisions", {"snapshot_hash": snapshot})
        rows = ledger.get("decisions")
        if not isinstance(rows, list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        matching = [
            row
            for row in rows
            if isinstance(row, dict)
            and row.get("reference_id") == reference
            and row.get("reviewer_id") == actor
            and isinstance(row.get("request_id"), str)
            and isinstance(row.get("timestamp"), str)
        ]
        if not matching:
            raise HTTPException(409, "persisted actor review required before correction")
        receipt = matching[-1]
        return {
            "schema": "caseproof-correction-review-receipt-v1",
            "brief_version_id": brief,
            "snapshot_hash": snapshot,
            "reference_id": reference,
            "reviewer_id": actor,
            "review_request_id": receipt["request_id"],
        }

    def commit_correction(
        self, bearer: str, case: str, brief: str, command: CorrectionCommitBody
    ) -> dict[str, Any]:
        values = command.model_dump(exclude={"request_id"})
        if command.locator_identity is None:
            values.pop("locator_identity")
        command_sha = hashlib.sha256(canonical({"case": case, "brief": brief, **values}).encode()).hexdigest()
        existing = self.revisions.reserve(
            bearer, case, command.request_id, "status", {"command_sha256": command_sha}
        )
        if existing.get("state") in ("reserved", "active") and (
            existing.get("parent_snapshot_hash") != command.snapshot_hash
            or existing.get("reference_id") != command.reference_id
            or existing.get("parent_version_id") != brief
        ):
            raise HTTPException(409, "correction reservation differs from command")
        if existing.get("state") == "active":
            return {**existing, "committed": True, "requires_recheck": True}
        if existing.get("state") == "absent":
            # The reserve RPC independently enforces the same actor/snapshot/reference
            # predicate transactionally. This API gate prevents bypassing the review
            # receipt even if the browser sends a direct commit.
            try:
                self.correction_review_receipt(
                    bearer, case, brief, command.snapshot_hash, command.reference_id
                )
            except StaleDossierConflict:
                raise HTTPException(412, "snapshot is stale") from None
        elif existing.get("state") != "reserved":
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        # A reservation preserves the command and actor's review, not current
        # source authority. Resume against the exact frozen snapshot and every
        # current signed original, just as on the initial attempt. Large
        # bundles use the same bounded all-source read path as the preview.
        report, original = reopen_for_mutation(self, bearer, case, brief, command.snapshot_hash)
        if report["snapshot_hash"] != command.snapshot_hash:
            raise HTTPException(412, "snapshot is stale")
        finding = next((f for f in report["findings"] if f["reference_id"] == command.reference_id), None)
        if finding is None:
            raise HTTPException(422, "unknown correction reference")
        # reopen_for_mutation already checked PROCESS rights on these originals.
        gate = getattr(self, "rights_gate", None)
        try:
            validate_correction_target(original, finding, brief, command)
            derivative = corrected_docx_preview(
                original,
                expected_sha256=command.original_sha256,
                paragraph_index=command.paragraph_index,
                before=command.before,
                after=command.after,
            )
        except ValueError:
            raise HTTPException(422, "unsupported or stale correction range") from None
        digest = hashlib.sha256(derivative).hexdigest()
        reserved = self.revisions.reserve(
            bearer,
            case,
            command.request_id,
            "reserve",
            {
                "command_sha256": command_sha,
                "snapshot_hash": command.snapshot_hash,
                "parent_version_id": brief,
                "parent_sha256": command.original_sha256,
                "reference_id": command.reference_id,
                "sha256": digest,
                "byte_length": len(derivative),
            },
        )
        if (
            reserved.get("state") not in ("reserved", "active")
            or reserved.get("parent_version_id") != brief
            or reserved.get("parent_snapshot_hash") != command.snapshot_hash
            or reserved.get("reference_id") != command.reference_id
            or reserved.get("original_sha256") != digest
            or reserved.get("byte_length") != len(derivative)
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        # Another request may have finished this same operation during the
        # fresh source reads. Honor the durable receipt rather than writing again.
        if reserved["state"] == "active":
            return {**reserved, "committed": True, "requires_recheck": True}
        if gate is not None:
            gate.require_bundle(
                bearer=bearer, case_id=case,
                sources=report.get("sources", []), action=Action.PROCESS,
            )
        params = {
            "bearer": bearer,
            "case_id": case,
            "document_id": reserved["document_id"],
            "version_id": reserved["version_id"],
        }
        try:
            try:
                self.client.library.put_once(data=derivative, **params)
            except (PrivateStorageExists, PrivateStorageOutcomeUnknown):
                pass  # Never repeat a PUT on an uncertain or existing write.
            try:
                readback = self.client.library.read(**params)
            except PrivateReadTemporarilyUnavailable:
                # Only this immutable, independently signed read is retryable.
                # A denial, corruption or untyped unknown outcome is not.
                readback = self.client.library.read(**params)
        except PrivateStorageDenied:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if len(readback) != len(derivative) or hashlib.sha256(readback).hexdigest() != digest:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if gate is not None:
            gate.require_bundle(
                bearer=bearer, case_id=case,
                sources=report.get("sources", []), action=Action.PROCESS,
            )
        if getattr(self, "write_authorizer", None) is not None:
            activated = self.revisions.activate(
                bearer, case, command.request_id, digest, len(readback), command_sha256=command_sha
            )
        else:
            activated = self.revisions.activate(bearer, case, command.request_id, digest, len(readback))
        if activated.get("state") != "active" or activated.get("version_id") != reserved["version_id"]:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return {**activated, "committed": True, "requires_recheck": True}

    def current_draft_version(self, bearer: str, case: str) -> str:
        """Authoritative currently active draft from the signed, scoped manifest."""
        manifest = self.client.bundle_manifest(bearer, case)
        entries = manifest.get("sources") if isinstance(manifest, dict) else None
        if not isinstance(entries, list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        drafts = [
            row.get("version_id") for row in entries if isinstance(row, dict) and row.get("role") == "draft"
        ]
        if len(drafts) != 1 or not isinstance(drafts[0], str):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return drafts[0]

    def require_deep_review_issuer(
        self, bearer: str, case_id: str, *, verify_identity: bool = True,
    ) -> datetime | None:
        """Prove current reviewer authority using the deployed read-only status action."""
        expires_at = None
        if verify_identity:
            try:
                expires_at = self.revisions.verifier.verify_bearer(bearer).expires_at
            except InvalidBearer:
                raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED) from None
            except IdentityServiceUnavailable:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        # The installed signed status RPC checks current active org permissions
        # and a matter reviewer grant. A fresh request id cannot select or mutate
        # a real reservation; status on an absent id writes no row.
        status = self.revisions.reserve(
            bearer, case_id, str(uuid4()), "status",
            {"command_sha256": hashlib.sha256(b"caseproof-native-reviewer-status-v1").hexdigest()},
        )
        if status != {"state": "absent"}:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return expires_at

    def require_current_model_scope(self, bearer: str, report: dict[str, Any]) -> None:
        self.require_current_processing_scope(bearer, report)

    def require_active_bundle_processing_rights(
        self, bearer: str, case_id: str, brief_id: str,
    ) -> None:
        """Fail closed unless the active draft matches brief_id and all bundle sources allow PROCESS."""
        entries = self.client.bundle_manifest(bearer, case_id).get("sources")
        if not isinstance(entries, list) or not entries:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        drafts = [
            row.get("version_id")
            for row in entries
            if isinstance(row, dict) and row.get("role") == "draft"
        ]
        if drafts != [brief_id]:
            raise HTTPException(412, "draft superseded")
        gate = getattr(self, "rights_gate", None)
        if gate is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        gate.require_bundle(bearer=bearer, case_id=case_id, sources=entries, action=Action.PROCESS)

    def require_current_processing_scope(self, bearer: str, report: dict[str, Any]) -> None:
        """Recheck signed bundle identities and processing rights before returning data."""
        case = report["case_id"]
        entries = self.client.bundle_manifest(bearer, case).get("sources")
        recorded = report.get("sources")

        def signatures(rows: object) -> set[tuple[str, ...]]:
            keys = ("document_id", "version_id", "sha256", "role")
            if not isinstance(rows, list) or not rows:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            seen: set[str] = set()
            result: set[tuple[str, ...]] = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                values: list[str] = []
                for key in keys:
                    value = row.get(key)
                    if not isinstance(value, str) or not value:
                        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                    values.append(value)
                if values[1] in seen:
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                seen.add(values[1])
                result.add(tuple(values))
            return result

        active, baseline = signatures(entries), signatures(recorded)
        if active != baseline or {row[1] for row in active if row[3] == "draft"} != {report["brief_id"]}:
            raise HTTPException(412, "source snapshot changed")
        gate = getattr(self, "rights_gate", None)
        if gate is not None:
            gate.require_bundle(bearer=bearer, case_id=case, sources=entries, action=Action.PROCESS)

    def receipt(self, payload: dict[str, Any]) -> str:
        key = getattr(self, "receipt_key", None)
        if not key:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return hmac.new(key, canonical(payload).encode(), hashlib.sha256).hexdigest()

    def verify_receipt(self, payload: dict[str, Any], attestation: object) -> bool:
        """Constant-time verification against active and rotated previous HMAC keys."""
        key = getattr(self, "receipt_key", None)
        if not key:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if (
            not isinstance(attestation, str)
            or len(attestation) != 64
            or any(c not in "0123456789abcdef" for c in attestation)
        ):
            return False
        raw = canonical(payload).encode()
        keys = (key, *getattr(self, "previous_receipt_keys", ()))
        return any(
            hmac.compare_digest(hmac.new(candidate, raw, hashlib.sha256).hexdigest(), attestation)
            for candidate in keys
        )

    def frozen_report(
        self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False
    ) -> dict[str, Any]:
        stored = self.rpc(
            bearer, case, "historical_read" if historical else "read", {"snapshot_hash": snapshot}
        )
        serialized = stored.get("serialized")
        if not isinstance(serialized, str) or hashlib.sha256(serialized.encode()).hexdigest() != snapshot:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            report = json.loads(serialized)
        except (ValueError, UnicodeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if not isinstance(report, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        attestation = report.pop("server_receipt", None)
        if not self.verify_receipt(report, attestation):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if not historical and report.get("legal_edition_bindings"):
            from apps.api.dossier_edition_choice import require_fresh_choices

            require_fresh_choices(report, self.legal_corpus_for(case) if self.legal_corpus_for else None)
        report["server_receipt"] = attestation
        if report.get("case_id") != case or report.get("brief_id") != brief:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        report["snapshot_hash"] = snapshot
        return report

    def reopen(self, bearer: str, case: str, brief: str, snapshot: str) -> tuple[dict[str, Any], bytes]:
        report, originals = self.reopen_originals(bearer, case, brief, snapshot)
        return report, originals[brief]

    def reopen_originals(
        self, bearer: str, case: str, brief: str, snapshot: str
    ) -> tuple[dict[str, Any], dict[str, bytes]]:
        """Request-local verified originals; never a cross-request source cache."""
        meter = _dev_load_meter()
        meter("SNAP_READ")
        report = self.frozen_report(bearer, case, brief, snapshot)
        meter("SNAP_BOUND")
        sources, originals = self.sources(bearer, case, inspect_pdf=False)
        meter("BYTES_BOUND")
        recorded = report.get("sources")
        if not self._snapshot_sources_match(recorded, sources):
            raise HTTPException(409, "source snapshot changed")
        report["snapshot_hash"] = snapshot
        return report, originals

    def sources(
        self, bearer: str, case: str, *, inspect_pdf: bool = True
    ) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        manifest = self.client.bundle_manifest(bearer, case).get("sources")
        if not isinstance(manifest, list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        library = self.client.library
        if isinstance(library, SignedSourceLibrary) and len(manifest) >= 16:
            baseline = self._source_bindings(manifest)
            meter = _dev_load_meter()
            try:
                deadline = perf_counter() + ADMISSION_SECONDS
                meter("BUNDLE_PRE")
                with library.authorized_bundle(bearer=bearer, case_id=case, sources=manifest) as read_row:
                    meter("BUNDLE_OBJECTS")
                    verified = self._fetch_sources(
                        manifest, read_row, inspect_pdf,
                        signed_budget=(deadline, library.storage.timeout_seconds),
                    )
                    meter("BUNDLE_POST")
            except PrivateStorageDenied:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
            except PrivateStorageFailure:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            # Re-resolve the active draft, roles and exact inventory, not merely
            # the old version rows (which can remain readable after a replacement).
            current = self.client.bundle_manifest(bearer, case).get("sources")
            if baseline != self._source_bindings(current):
                raise HTTPException(409, "source snapshot changed")
            return verified

        def read_one(row: Mapping[str, Any]) -> bytes:
            return library.read(
                bearer=bearer, case_id=case, document_id=row["document_id"], version_id=row["version_id"]
            )

        return self._fetch_sources(manifest, read_one, inspect_pdf)

    @staticmethod
    def _snapshot_sources_match(recorded: object, current: object) -> bool:
        """Check every frozen source binding without requiring today's manifest schema.

        Older reports may contain only version/digest and some identity fields.
        Compare all identity fields actually recorded, never infer an omitted
        field from current data into the signed historical report. Live originals
        and (for large bundles) full manifest fences were verified separately.
        """
        text_fields = ("document_id", "role", "media_type")
        metadata = (*text_fields, "byte_length", "version_number", "filename")

        def by_version(rows: object) -> dict[str, dict[str, Any]]:
            if not isinstance(rows, list) or not rows:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            result: dict[str, dict[str, Any]] = {}
            for row in rows:
                if not isinstance(row, dict):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                version, digest = row.get("version_id"), row.get("sha256")
                if (not isinstance(version, str) or not version or version in result
                        or not isinstance(digest, str) or not digest):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                if any(k in row and (not isinstance(row[k], str) or not row[k]) for k in text_fields):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                if "byte_length" in row and (type(row["byte_length"]) is not int or row["byte_length"] <= 0):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                if row.get("version_number") is not None and type(row["version_number"]) is not int:
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                if row.get("filename") is not None and not isinstance(row["filename"], str):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                result[version] = row
            return result

        if not isinstance(recorded, list) or not recorded:
            return False
        baseline, active = by_version(recorded), by_version(current)
        if baseline.keys() != active.keys():
            return False
        return all(
            row["sha256"] == active[version]["sha256"]
            and all(key in active[version] and row[key] == active[version][key]
                    for key in metadata if key in row)
            for version, row in baseline.items()
        )

    @staticmethod
    def _source_bindings(rows: object) -> list[tuple[Any, ...]]:
        # Full live manifest fence; unlike a frozen report this has a strict schema.
        # Ignore derived parse fields only. An order-only change preserves identity.
        if not isinstance(rows, list) or not rows:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        values: list[tuple[Any, ...]] = []
        seen: set[str] = set()
        keys = ("version_id", "document_id", "role", "sha256", "media_type")
        for row in rows:
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k] for k in keys):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            version, length, number, name = (row.get(k) for k in
                                             ("version_id", "byte_length", "version_number", "filename"))
            if (not isinstance(version, str) or version in seen or type(length) is not int or length <= 0
                    or (number is not None and type(number) is not int)
                    or (name is not None and not isinstance(name, str))):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            seen.add(version)
            values.append((*[row[k] for k in keys], length, number, name))
        return sorted(values, key=lambda value: value[0])

    @staticmethod
    def _fetch_sources(
        manifest: list[dict[str, Any]], read_row: Callable[[Mapping[str, Any]], bytes], inspect_pdf: bool,
        *, signed_budget: tuple[float, float] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        originals = _ParsedOriginals()

        def _fetch_one(item: Mapping[str, Any]) -> SourceRead:
            row = dict(item)
            try:
                raw = read_row(row)
            except PrivateReadTemporarilyUnavailable as exc:
                return (None, None, None, exc)
            except PrivateStorageDenied:
                return (None, None, None, AccessRejected(AccessFailure.RESOURCE_MASKED))
            except PrivateStorageFailure:
                # A failed integrity check or an unverified backend response is
                # not proof that the signed actor cannot see this source.
                return (None, None, None, AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
            if len(raw) != row["byte_length"] or hashlib.sha256(raw).hexdigest() != row["sha256"]:
                return (None, None, None, AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
            parsed_entry: tuple[Any, Any] | None = None
            if inspect_pdf and row["media_type"] == "application/pdf":
                try:
                    parsed_text, parsed_manifest = parse_verified_original(
                        document_id=row["document_id"],
                        version_id=row["version_id"],
                        data=raw,
                        media_type=row["media_type"],
                    )
                    parsed_entry = (parsed_text, parsed_manifest)
                    row["page_count"] = len(parsed_manifest["pages"])
                    row["image_only_pages"] = [
                        p["pdf_page"] for p in parsed_manifest["pages"] if p["status"] == "needs_ocr"
                    ]
                    row["image_only"] = len(row["image_only_pages"]) == row["page_count"]
                except ExtractionError:
                    row["page_count"] = 0
                    row["parse_error"] = "unreadable_or_unsupported_pdf"
            return (row, raw, parsed_entry, None)

        meter = _dev_load_meter()
        if signed_budget is not None:
            deadline, socket_seconds = signed_budget
            outcomes = read_signed_bundle(
                manifest, _fetch_one, deadline=deadline, socket_seconds=socket_seconds, meter=meter,
            )
        else:
            # Small dossiers and legacy per-object transports keep their previous policy.
            started = perf_counter()
            if len(manifest) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(manifest))) as pool:
                    outcomes = list(pool.map(_fetch_one, manifest))
            else:
                outcomes = [_fetch_one(item) for item in manifest]
            # Large bundles may experience more than one interrupted independent GET.
            # Recover only a small all-transient subset, once per failed object,
            # sequentially, with a limit on when another recovery may start.
            failed = [i for i, outcome in enumerate(outcomes) if outcome[3] is not None]
            cap = 4 if len(manifest) >= 16 else 1
            if 0 < len(failed) <= cap and all(
                isinstance(outcomes[i][3], PrivateReadTemporarilyUnavailable) for i in failed
            ):
                for i in failed:
                    if perf_counter() - started >= 120.0:
                        break
                    meter("BYTES_RETRY")
                    outcomes[i] = _fetch_one(manifest[i])
                    if outcomes[i][3] is not None:
                        break
        if any(isinstance(err, AccessRejected) and err.code == AccessFailure.RESOURCE_MASKED
               for *_, err in outcomes):
            meter("BYTES_MASKED")
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        sources: list[dict[str, Any]] = []
        for row, raw, parsed_entry, exc in outcomes:
            if isinstance(exc, PrivateReadTemporarilyUnavailable):
                meter("BYTES_TRANSIENT")
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            if exc is not None:
                meter("BYTES_MASKED" if isinstance(exc, AccessRejected)
                      and exc.code == AccessFailure.RESOURCE_MASKED else "BYTES_INVALID")
                raise exc
            assert row is not None and raw is not None
            originals[row["version_id"]] = raw
            if parsed_entry is not None:
                originals.pdf[row["version_id"]] = parsed_entry
            sources.append(row)
        return sources, originals

    def source_original(
        self, bearer: str, case: str, brief_id: str, version_id: str
    ) -> tuple[dict[str, Any], bytes]:
        """Fetch and verify a single authorized original without downloading the whole bundle."""
        client = getattr(self, "client", None)
        if (
            type(self).sources is DossierStore.sources
            and client is not None
            and hasattr(client, "bundle_manifest")
            and hasattr(client, "library")
        ):
            def resolve() -> dict[str, Any]:
                manifest = client.bundle_manifest(bearer, case)["sources"]
                if not any(x["role"] == "draft" and x["version_id"] == brief_id for x in manifest):
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                matches = [x for x in manifest if x["version_id"] == version_id]
                if len(matches) != 1:
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                return dict(matches[0])

            return _read_bound_original(client.library.read, resolve, bearer=bearer, case_id=case)
        params = inspect.signature(self.sources).parameters
        sources, files = (
            self.sources(bearer, case, inspect_pdf=False)
            if "inspect_pdf" in params
            else self.sources(bearer, case)
        )
        if not any(x["role"] == "draft" and x["version_id"] == brief_id for x in sources):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        match = next((x for x in sources if x["version_id"] == version_id), None)
        if match is None:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return match, files[version_id]

    def load(
        self,
        bearer: str,
        case: str,
        brief: str,
        *,
        language_context: dict[str, Any] | None = None,
        require_confirmed_inventory: bool = False,
    ) -> tuple[dict[str, Any], bytes]:
        meter = _dev_load_meter()
        meter("START")
        context = self.rpc(bearer, case, "context")
        meter("CONTEXT")
        if require_confirmed_inventory and not context.get("confirmation"):
            raise HTTPException(409, "inventory_confirmation_required")
        rights_gate = getattr(self, "rights_gate", None)
        if rights_gate is not None:
            signed_manifest = self.client.bundle_manifest(bearer, case)["sources"]
            rights_gate.require_bundle(
                bearer=bearer, case_id=case, sources=signed_manifest, action=Action.PROCESS,
            )
        meter("FIRST_RIGHTS")
        head = context.get("edition_selection_head")
        if isinstance(head, dict) and head.get("brief_id") == brief:
            selected, draft = self.reopen(bearer, case, brief, head["snapshot_hash"])
            if language_context and language_context != selected.get("verification_contract", {}).get("language_context"):
                raise HTTPException(409, "language context changed; new review scope required")
            return selected, draft
        sources, originals = self.sources(bearer, case)
        meter("FETCH_PARSE")
        total_pdf_pages = sum(
            int(s.get("page_count") or 0) for s in sources if s["role"] == "exhibit"
        )
        if total_pdf_pages > MAX_TOTAL_DOSSIER_PAGES:
            raise HTTPException(422, "CAPACITY_TOTAL_DOSSIER_PAGES")
        drafts = [s for s in sources if s["role"] == "draft" and s["version_id"] == brief]
        if len(drafts) != 1:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        languages = language_context or {"draft_language": None, "source_languages": {}}
        if set(languages.get("source_languages", {})) - {
            s["version_id"] for s in sources if s["role"] == "exhibit"
        }:
            raise HTTPException(422, "language source outside authorized bundle")
        raw = originals[brief]
        discovery = discover_docx_references(raw)
        extraction = extract_docx_text_regions(raw, count_paragraphs=True)
        regions = {r.part: r.text for r in extraction.regions}
        confirmation = context.get("confirmation")
        inventory = next((x for x in sources if x["role"] == "inventory"), None)
        inventory_readable = False
        inventory_identities: set[tuple[str, str]] = set()
        if inventory is not None:
            try:
                inventory_text = originals[inventory["version_id"]].decode("utf-8")
                inventory_identities = {
                    ("stuk" if r.label.startswith("stuk") else "piece", r.number)
                    for r in detect_exhibit_references(inventory_text, region="inventory")
                }
                inventory_readable = True
            except UnicodeError:
                inventory["parse_error"] = "unreadable_utf8_inventory"
        if confirmation:
            supplied = confirmation["payload"]["entries"]
            supplied_identities = {(e["label"], e["number"]) for e in supplied}
            # Never infer absence from an omitted confirmation row. Inventory
            # bytes, not client JSON, establish known inventory membership.
            normalized = [e for e in supplied if (e["label"], e["number"]) in inventory_identities]
            normalized += [
                {"label": label, "number": number, "source_version_id": None, "pages": []}
                for label, number in sorted(inventory_identities - supplied_identities)
            ]
            confirmation = {
                **confirmation,
                "payload": {
                    **confirmation["payload"],
                    "entries": normalized,
                    "inventory_complete": bool(
                        inventory_readable
                        and confirmation["payload"]["inventory_complete"]
                        and supplied_identities == inventory_identities
                        and not confirmation["payload"].get("exceptions")
                    ),
                },
            }
        inventory_status = (
            InventoryStatus.MISSING
            if inventory is None
            else InventoryStatus.UNPARSEABLE
            if not inventory_readable
            else InventoryStatus.UNCONFIRMED
            if not confirmation
            else InventoryStatus.CONFIRMED_COMPLETE
            if confirmation["payload"]["inventory_complete"]
            else InventoryStatus.INCOMPLETE
        )
        if confirmation:
            initial = build_findings(
                discovery, regions, sources, confirmation, inventory_status=inventory_status
            )
            # Only retrieve stored geometry for explicitly mapped physical pages.
            geometry_plan: list[tuple[str, str, int]] = []
            for source in sources:
                pages: set[int] = set()
                for e in confirmation["payload"]["entries"]:
                    binding_ids = [
                        b["source_version_id"]
                        for b in (e.get("source_bindings") or [])
                        if isinstance(b, dict) and isinstance(b.get("source_version_id"), str)
                    ]
                    entry_primary = e.get("source_version_id")
                    for p in e["pages"]:
                        p_ver = p.get("source_version_id")
                        if p_ver == source["version_id"] or (
                            p_ver is None
                            and (
                                entry_primary == source["version_id"]
                                or binding_ids == [source["version_id"]]
                            )
                        ):
                            pages.add(p["pdf_page"])
                # Resolve actual referenced physical pages independently of the
                # whole-file text status, including scanned pages in mixed PDFs.
                pages.update(
                    f["pdf_page"]
                    for f in initial["findings"]
                    if f["version_id"] == source["version_id"] and f["pdf_page"] is not None
                )
                # When the current verified parser provides a reliable count,
                # impossible physical mappings remain unresolved in findings,
                # not network work. Keep uncertain/historical mappings rather
                # than assume an older sidecar cannot exist.
                page_count = source.get("page_count")
                if type(page_count) is int and page_count > 0 and not source.get("parse_error"):
                    pages = {page for page in pages if 1 <= page <= page_count}
                geometry_plan.extend(
                    (source["version_id"], source["sha256"], page) for page in sorted(pages)
                )
            geometry = _load_signed_geometry(
                self.client, bearer, geometry_plan, case_id=case,
            ) if geometry_plan else {}
            for source in sources:
                source["geometry"] = geometry.get(source["version_id"], {})
        meter("MAPPED_GEOMETRY")
        found = build_findings(discovery, regions, sources, confirmation, inventory_status=inventory_status)
        # Both text-layer PDFs and scans take the visual path in prioritized batches.
        # Inputs come only from verified private originals; unavailable engines never count as pass.
        source_by_version = {s["version_id"]: s for s in sources if s["role"] == "exhibit"}
        for finding in found["findings"]:
            version = finding["version_id"]
            tail = regions.get(finding["region"], "")[finding["offsets"]["end"] :]
            finding.update(
                quotation_context(
                    tail,
                    draft_language=languages.get("draft_language"),
                    source_language=languages.get("source_languages", {}).get(version),
                )
            )
        prioritized_map: dict[tuple[str, int], int] = {}
        for finding in found["findings"]:
            version, page_number = finding["version_id"], finding["pdf_page"]
            if version is None or page_number is None or version not in source_by_version:
                continue
            source = source_by_version[version]
            is_scan_page = page_number in source.get("image_only_pages", [])
            priority = 0 if (finding.get("quoted_text") or is_scan_page) else 1
            key = (version, page_number)
            if key not in prioritized_map or priority < prioritized_map[key]:
                prioritized_map[key] = priority
        ordered_keys = [
            key
            for key, _priority in sorted(prioritized_map.items(), key=lambda item: (item[1], item[0][0], item[0][1]))
        ]
        visual_budget = int(CAPACITY_POLICY["max_visual_pages_per_snapshot"])
        visual_pages: dict[tuple[str, int], dict[str, Any]] = {}
        inspector = getattr(self, "visual", PDFVisualFidelity())
        ocr_cache: OCRPageCache | None = getattr(self, "ocr_cache", None)
        tenant_scope = str(context.get("org_id") or context.get("bundle_signature") or case)
        engine_version = str(getattr(inspector, "engine", None) or "pdf-visual-fidelity-v2")[:512]
        cache_hits = 0
        cache_misses = 0
        budgeted_keys = ordered_keys[:visual_budget]
        overflow_keys = ordered_keys[visual_budget:]
        if budgeted_keys and ocr_cache is not None and rights_gate is not None:
            rights_gate.require_bundle(
                bearer=bearer, case_id=case, sources=sources, action=Action.PROCESS,
            )
        cache_keys: dict[tuple[str, int], OCRCacheKey] = {}
        miss_keys: list[tuple[str, int]] = []
        for key in budgeted_keys:
            version, page_number = key
            source = source_by_version[version]
            if ocr_cache is not None and source.get("document_id") and source.get("sha256"):
                ckey = OCRCacheKey(
                    tenant_scope=tenant_scope,
                    case_id=case,
                    document_id=str(source["document_id"]),
                    source_version_id=version,
                    original_sha256=source["sha256"],
                    page_number=page_number,
                    engine_version=engine_version,
                    languages="nl+fr",
                    cache_kind="visual_page",
                )
                cache_keys[key] = ckey
                cached_page = ocr_cache.get(ckey, bearer=bearer)
                if cached_page is not None and not cached_page.get("error"):
                    visual_pages[key] = cached_page
                    cache_hits += 1
                    continue
            miss_keys.append(key)

        def _inspect_one(key: tuple[str, int]) -> tuple[tuple[str, int], dict[str, Any], bool]:
            version, page_number = key
            source = source_by_version[version]
            try:
                if inspector is None:
                    raise OCRUnavailable("visual_disabled")
                data = inspector.inspect(
                    originals[version], original_sha256=source["sha256"], page_number=page_number
                )
                return key, data, True
            except OCRUnavailable as error:
                return key, {"error": str(error)}, False

        for start in range(0, len(miss_keys), VISUAL_BATCH_SIZE):
            batch = miss_keys[start : start + VISUAL_BATCH_SIZE]
            if MAX_VISUAL_WORKERS > 1 and len(batch) > 1:
                with ThreadPoolExecutor(max_workers=min(MAX_VISUAL_WORKERS, len(batch))) as pool:
                    batch_results = list(pool.map(_inspect_one, batch))
            else:
                batch_results = [_inspect_one(item) for item in batch]
            for key, data, succeeded in batch_results:
                cache_misses += 1
                if succeeded and ocr_cache is not None and key in cache_keys:
                    ocr_cache.put(cache_keys[key], data, bearer=bearer)
                visual_pages[key] = json.loads(canonical(data))

        meter("VISUAL")
        for key in overflow_keys:
            visual_pages[key] = {"error": "visual_page_budget_exceeded"}

        # Enforce inline snapshot crop budget while preserving text, hashes, and geometry.
        inline_crop_bytes = 0
        for key in ordered_keys:
            page_data = visual_pages.get(key)
            if not isinstance(page_data, dict) or page_data.get("error"):
                continue
            for region in page_data.get("regions", []):
                if not isinstance(region, dict):
                    continue
                b64 = region.get("crop_base64")
                if not isinstance(b64, str):
                    continue
                if inline_crop_bytes + len(b64) <= MAX_SNAPSHOT_VISUAL_CROP_BYTES:
                    inline_crop_bytes += len(b64)
                else:
                    region.pop("crop_base64", None)
                    region["crop_omitted_for_snapshot_budget"] = True
            page_context = page_data.get("page_context")
            if isinstance(page_context, dict) and isinstance(page_context.get("crop_base64"), str):
                b64 = page_context["crop_base64"]
                if inline_crop_bytes + len(b64) <= MAX_SNAPSHOT_VISUAL_CROP_BYTES:
                    inline_crop_bytes += len(b64)
                else:
                    page_context.pop("crop_base64", None)
                    page_context["crop_omitted_for_snapshot_budget"] = True

        for finding in found["findings"]:
            version, page_number = finding["version_id"], finding["pdf_page"]
            if version is None or page_number is None:
                finding["visual_assessment"] = select_visual_assessment(None, finding["quoted_text"])
                assess_fidelity(finding, None)
                continue
            page_data = visual_pages.get((version, page_number))
            assessment = select_visual_assessment(page_data, finding["quoted_text"])
            finding["visual_assessment"] = assessment
            assess_fidelity(finding, page_data)
            # Identity/pinpoint remain independently checked; visual conflict
            # never changes exhibit identity or claims human semantic support.
        # P0 snapshot-bound warning layer. Derived text is NOT a verified PDF
        # passage: absence of a token is never a contradiction, and a matching
        # token never authorizes semantic support.
        for finding in found["findings"]:
            offset = finding["offsets"]
            finding["paraphrase_guard"] = guard_paraphrase(
                draft_region=regions.get(finding["region"], ""),
                reference_start=offset["start"],
                reference_end=offset["end"],
                quoted_text=finding.get("quoted_text"),
                source_text_context=finding.get("source_text_context"),
                source_version_id=finding.get("version_id"),
                source_sha256=finding.get("source_sha256"),
                pdf_page=finding.get("pdf_page"),
                ocr_uncertain=(
                    finding.get("fidelity") in {"ocr_unreliable", "representation_conflict"}
                    or finding.get("ocr_uncertainty") == "requires_human_confirmation"
                ),
                source_text_partial=finding.get("source_text_context_partial") is not False,
                draft_language=finding.get("draft_language"),
                source_language=finding.get("source_language"),
            )
            finding["evidence_status"] = evidence_status(finding)
        found["coverage"]["guarded_term_warning_findings"] = sum(
            bool(f["paraphrase_guard"]["warnings"]) for f in found["findings"]
        )
        found["coverage"]["guard_unassessed_findings"] = sum(
            f["paraphrase_guard"]["state"] == "needs_manual_review"
            for f in found["findings"]
        )
        found["coverage"]["visual_pages_attempted"] = len(visual_pages)
        found["coverage"]["visual_pages_completed"] = sum(not p.get("error") for p in visual_pages.values())
        budgeted_key_set = set(budgeted_keys)
        cited_pages_total = len(ordered_keys)
        cited_pages_processed = sum(
            not p.get("error") for k, p in visual_pages.items() if k in budgeted_key_set
        )
        cited_pages_failed = sum(
            bool(p.get("error")) for k, p in visual_pages.items() if k in budgeted_key_set
        )
        cited_pages_remaining = max(0, len(overflow_keys))
        uncited_pages_not_processed = max(0, total_pdf_pages - cited_pages_total)
        reliable_ocr_pages = 0
        unreliable_ocr_pages = 0
        for pdata in visual_pages.values():
            if pdata.get("error"):
                continue
            basis = assess_ocr_passage_quality(pdata)["basis"]
            if basis == "reliable_ocr_scan":
                reliable_ocr_pages += 1
            elif basis == "unreliable_ocr_scan":
                unreliable_ocr_pages += 1
        found["coverage"]["processing_progress"] = {
            "total_dossier_pages": total_pdf_pages,
            "cited_pages_total": cited_pages_total,
            "cited_pages_processed": cited_pages_processed,
            "cited_pages_remaining": cited_pages_remaining,
            "cited_pages_failed": cited_pages_failed,
            "uncited_pages_not_processed": uncited_pages_not_processed,
            "ocr_cache_hits": cache_hits,
            "ocr_cache_misses": cache_misses,
            "reliable_ocr_pages": reliable_ocr_pages,
            "unreliable_ocr_pages": unreliable_ocr_pages,
            "visual_batch_size": VISUAL_BATCH_SIZE,
            "visual_workers": MAX_VISUAL_WORKERS,
            "coverage_complete": (
                cited_pages_failed == 0
                and cited_pages_remaining == 0
                and uncited_pages_not_processed == 0
            ),
        }
        found["coverage"]["inventory_confirmation_mode"] = (
            "confirmed"
            if confirmation
            else "progressive_unconfirmed"
            if inventory_status == InventoryStatus.UNCONFIRMED
            else "unconfirmed"
        )
        found["coverage"]["exhibit_reconciliation"] = build_exhibit_reconciliation(
            discovery.references,
            inventory_identities=inventory_identities,
            inventory_readable=inventory_readable,
            main_body_scanned="word/document.xml" in regions,
            confirmed_entries=confirmation["payload"]["entries"] if confirmation else None,
            sources=sources,
            draft_regions=regions,
        )
        found["coverage"]["visual_findings_not_assessed"] = sum(
            f["visual_assessment"]["state"] == "not_assessed" for f in found["findings"]
        )
        report = {
            "schema": "caseproof-dossier-v1",
            "case_id": case,
            "brief_id": brief,
            "bundle_signature": context["bundle_signature"],
            "confirmation_id": confirmation["request_id"] if confirmation else None,
            "inventory_confirmation": {
                k: confirmation.get(k) for k in ("request_id", "reviewer_id", "timestamp")
            }
            if confirmation
            else None,
            "sources": sources,
            "visual_pages": {v + ":" + str(p): data for (v, p), data in visual_pages.items()},
            **found,
            "professional_certificate": False,
            "filing_status": "not_assessed",
        }
        report["coverage"]["unprocessed_sources"] = sum(bool(s.get("parse_error")) for s in sources)
        report["coverage"]["inventory_exceptions_pending"] = (
            len(confirmation["payload"].get("exceptions", [])) if confirmation else 0
        )
        add_report_contract(report, discovery.region_manifest, languages)
        # Freeze metadata only. Paragraph text, candidate IDs and any disposition
        # belong to their own authorized review surfaces, not this observation.
        if "word/document.xml" in regions:
            report["coverage"]["word_paragraph_scan"] = {
                "paragraphs_encountered": extraction.paragraphs_encountered,
                "partial": not extraction.coverage_complete,
            }
        corpus_provider = getattr(self, "legal_corpus_for", None)
        selection = corpus_provider(case) if corpus_provider is not None else None

        def corpus_identity(config: LegalCorpusConfig | None) -> tuple[str | None, ...]:
            return (config.pack_sha256 if config is not None else None,
                    getattr(getattr(config, "edition_catalog", None), "sha256", None),
                    getattr(config, "reviewed_manifest_sha256", None),
                    "synthetic" if getattr(config, "synthetic_test_dataset", False) else None,
                    getattr(getattr(config, "reviewed_provisions", None), "release_sha256", None))

        regional = getattr(self, "regional_law", None)
        regional_pin = regional.freeze_for_dossier(case) if regional else None
        if regional_pin is not None:
            report["coverage"]["reviewed_vlaamse_codex"] = regional_pin
        edition_at_check = corpus_identity(selection)
        report["legal_check"] = build_dossier_legal_check(regions, selection)
        legal_findings = reviewable_legal_findings(report["legal_check"], regions)
        report["coverage"]["legal_findings_for_review"] = len(legal_findings)
        report["coverage"]["legal_check_scope"] = report["legal_check"]["status"]
        if len(report["findings"]) + len(legal_findings) > 10_000:
            raise HTTPException(422, "dossier finding budget exceeded")
        # Keep exhibit coverage denominators unchanged. The signed ledger and
        # release completeness now include both kinds of findings.
        report["findings"].extend(legal_findings)
        exhibit_labels: dict[str, str] = {}
        spans: dict[str, list[tuple[int, int, str]]] = {}
        if confirmation:
            for entry in confirmation["payload"]["entries"]:
                lbl = f"{'Stuk' if entry['label'] == 'stuk' else 'Pièce'} {entry['number']}"
                bound_vers: list[str] = []
                for binding in entry.get("source_bindings") or []:
                    if isinstance(binding, dict) and isinstance(binding.get("source_version_id"), str):
                        bver = binding["source_version_id"]
                        bound_vers.append(bver)
                        spans.setdefault(bver, []).append((
                            binding.get("pdf_page_start") or 1,
                            binding.get("pdf_page_end") or MAX_PDF_PAGES, lbl,
                        ))
                if not bound_vers and isinstance(entry.get("source_version_id"), str):
                    bound_vers.append(entry["source_version_id"])
                for bver in bound_vers:
                    exhibit_labels.setdefault(bver, lbl)
        for ver, src in source_by_version.items():
            exhibit_labels.setdefault(ver, str(src.get("filename") or ver[:8]))

        def label_for(version_id: str, physical: int) -> str:
            if version_id not in spans:
                return exhibit_labels[version_id]
            labels = {name for lo, hi, name in spans[version_id] if lo <= physical <= hi}
            if len(labels) == 1:
                return next(iter(labels))
            return str(source_by_version[version_id].get("filename") or version_id[:8])

        cross_pages: list[AuthorizedExhibitPage] = []
        excluded_cross_sources: list[dict[str, Any]] = []
        seen_cross_pages: set[tuple[str, int]] = set()
        flagged_pages = {
            (f["version_id"], f["pdf_page"])
            for f in found["findings"]
            if f.get("version_id") is not None
            and f.get("pdf_page") is not None
            and (
                f.get("translation_review_required")
                or f.get("fidelity") == "representation_conflict"
            )
        }
        for (ver, pg), pdata in sorted(visual_pages.items()):
            exhibit_src = source_by_version.get(ver)
            if exhibit_src is None:
                continue
            label = label_for(ver, pg)
            seen_cross_pages.add((ver, pg))
            if pdata.get("error"):
                excluded_cross_sources.append({
                    "version_id": ver, "exhibit_label": label, "pdf_page": pg,
                    "reason": str(pdata["error"])[:80],
                })
                continue
            if (ver, pg) in flagged_pages:
                excluded_cross_sources.append({
                    "version_id": ver, "exhibit_label": label, "pdf_page": pg,
                    "reason": "conflict_or_translation_review_required",
                })
                continue
            layer_text = pdata.get("layer_text")
            if isinstance(layer_text, str) and layer_text.strip():
                cross_pages.append(
                    AuthorizedExhibitPage(
                        exhibit_label=label,
                        source_id=str(exhibit_src.get("document_id") or ver),
                        version_id=ver,
                        source_sha256=str(exhibit_src["sha256"]),
                        pdf_page=pg,
                        text=layer_text,
                        text_origin="pdf_text_layer",
                    )
                )
            else:
                quality = assess_ocr_passage_quality(pdata)
                visual_text = pdata.get("visual_text")
                if quality["basis"] == "reliable_ocr_scan" and isinstance(visual_text, str) and visual_text.strip():
                    cross_pages.append(
                        AuthorizedExhibitPage(
                            exhibit_label=label,
                            source_id=str(exhibit_src.get("document_id") or ver),
                            version_id=ver,
                            source_sha256=str(exhibit_src["sha256"]),
                            pdf_page=pg,
                            text=visual_text,
                            text_origin="reliable_ocr_scan",
                        )
                    )
                else:
                    excluded_cross_sources.append({
                        "version_id": ver, "exhibit_label": label, "pdf_page": pg,
                        "reason": "unreliable_ocr_scan",
                    })
        for ver in sorted(source_by_version):
            src = source_by_version[ver]
            label = exhibit_labels[ver]
            raw_pdf = originals.get(ver, b"")
            if src.get("parse_error") or not raw_pdf.startswith(b"%PDF-"):
                if src.get("parse_error") or not any(v == ver for v, _ in seen_cross_pages):
                    excluded_cross_sources.append({
                        "version_id": ver, "exhibit_label": label, "pdf_page": None,
                        "reason": "text_layer_unavailable",
                    })
                continue
            try:
                if isinstance(originals, _ParsedOriginals):
                    full_text, parsed_pdf = originals.pdf[ver]
                else:
                    # Alternate source adapters must use the same isolated parser.
                    full_text, parsed_pdf = parse_verified_original(
                        document_id=str(src.get("document_id") or ver), version_id=ver,
                        data=raw_pdf, media_type="application/pdf",
                    )
            except (ExtractionError, ValueError, KeyError):
                excluded_cross_sources.append({
                    "version_id": ver, "exhibit_label": label, "pdf_page": None,
                    "reason": "text_layer_unavailable",
                })
                continue
            page_texts: dict[int, list[str]] = {}
            for block in parsed_pdf["blocks"]:
                if block["kind"] == "pdf_page":
                    page_texts.setdefault(block["page_index"] + 1, []).append(
                        full_text[block["start"]:block["end"]]
                    )
            # Physical page coverage includes scans with zero text blocks.
            for physical_page in parsed_pdf["pages"]:
                pg = int(physical_page["pdf_page"])
                if (ver, pg) in seen_cross_pages:
                    continue
                seen_cross_pages.add((ver, pg))
                label = label_for(ver, pg)
                seg = "\n\n".join(page_texts.get(pg, []))
                if not seg.strip() or physical_page["status"] == "needs_ocr":
                    excluded_cross_sources.append({
                        "version_id": ver, "exhibit_label": label, "pdf_page": pg,
                        "reason": "unprocessed_scan_requires_ocr",
                    })
                else:
                    cross_pages.append(
                        AuthorizedExhibitPage(
                            exhibit_label=label,
                            source_id=str(src.get("document_id") or ver),
                            version_id=ver,
                            source_sha256=str(src["sha256"]),
                            pdf_page=pg,
                            text=seg,
                            text_origin="pdf_text_layer",
                        )
                    )
        report["cross_exhibit_reconciliation"] = build_cross_exhibit_reconciliation(
            cross_pages,
            excluded_sources=excluded_cross_sources,
            findings=report["findings"],
        )
        meter("RECONCILE")
        _budget_snapshot_crops(report)
        report["server_receipt"] = self.receipt(report)
        serialized = canonical(report)
        if len(serialized.encode()) > 7_500_000:
            raise HTTPException(422, "visual snapshot budget exceeded; reduce assessed pages")
        report["snapshot_hash"] = hashlib.sha256(serialized.encode()).hexdigest()
        if rights_gate is not None:
            rights_gate.require_bundle(
                bearer=bearer, case_id=case, sources=sources, action=Action.PROCESS,
            )
        if regional is not None and regional.freeze_for_dossier(case) != regional_pin:
            raise HTTPException(412, "regional sources changed during verification; recheck")
        if corpus_provider is not None and corpus_identity(corpus_provider(case)) != edition_at_check:
            raise HTTPException(412, "statutory sources changed during verification; recheck")
        meter("FINAL_RIGHTS")
        self.rpc(
            bearer, case, "snapshot", {"serialized": serialized, "snapshot_hash": report["snapshot_hash"]}
        )
        meter("SNAPSHOT")
        return report, raw


def read_dossier_report(
    store: DossierStore,
    bearer: str,
    case: str,
    brief: str,
    snapshot: str | None = None,
    *,
    decisions: bool = False,
) -> tuple[dict[str, Any], bytes]:
    report, original = (
        store.reopen(bearer, case, brief, snapshot) if snapshot else store.load(bearer, case, brief)
    )
    if (
        report.get("schema") != "caseproof-dossier-v1"
        or not report.get("snapshot_hash")
        or (snapshot is not None and report["snapshot_hash"] != snapshot)
    ):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    if decisions:
        meter = _dev_load_meter()
        meter("DECISIONS_READ")
        rows = store.rpc(bearer, case, "decisions", {"snapshot_hash": report["snapshot_hash"]})
        if not isinstance(rows.get("decisions"), list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        report = {**report, "human_decisions": rows["decisions"]}
        meter("DECISIONS_BOUND")
    return report, original


def create_dossier_router(
    store: DossierStore | None,
    *,
    model_advisor: DossierModelAdvisor | None = None,
    luna_multipass_advisor: LunaMultipassAdvisor | None = None,
    legal_discovery_index: DiscoveryIndex | None = None,
    legal_discovery_may_display: Callable[[DiscoveryRecord], bool] | None = None,
    legal_discovery_catalog: CatalogIndex | None = None,
    legal_discovery_catalog_may_display: Callable[[CatalogDocument], bool] | None = None,
    legal_discovery_history: HistoricalResearchPort | None = None,
    legal_discovery_history_may_display: HistoryDisplayPolicy | None = None,
    legal_discovery_locators: ResearchLocatorIndex | None = None,
    legal_discovery_locator_may_display: LocatorDisplayPolicy | None = None,
) -> APIRouter:
    if (legal_discovery_history is None) != (legal_discovery_history_may_display is None) or (
        legal_discovery_history is not None
        and (legal_discovery_catalog is None or legal_discovery_catalog_may_display is None)
    ):
        raise ValueError("Historical discovery requires a catalog and both display policies")
    if (legal_discovery_locators is None) != (legal_discovery_locator_may_display is None) or (
        legal_discovery_locators is not None
        and (legal_discovery_catalog is None or legal_discovery_catalog_may_display is None)
    ):
        raise ValueError("Research locators require a catalog and both display policies")
    router = APIRouter()
    base = "/v2/matters/{case_id}/briefs/{brief_id}/dossier"

    def active(header: str | None) -> tuple[DossierStore, str]:
        if store is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return store, _token(header)

    from apps.api.dossier_statutory_sources import bind_statutory_source_reads

    bind_statutory_source_reads(router, base, active)

    def frozen_draft_bytes(
        s: DossierStore, bearer: str, case_id: str, version: str, report: dict[str, Any],
    ) -> bytes:
        drafts = [
            row for row in report.get("sources", [])
            if row.get("role") == "draft" and row.get("version_id") == version
        ]
        if len(drafts) != 1:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        draft = drafts[0]
        gate = getattr(s, "rights_gate", None)
        if gate is not None:
            gate.require_bundle(bearer=bearer, case_id=case_id, sources=drafts, action=Action.PROCESS)
        try:
            raw = s.client.library.read(
                bearer=bearer, case_id=case_id, document_id=draft["document_id"], version_id=version,
            )
        except PrivateStorageFailure:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        if (
            not isinstance(raw, bytes) or len(raw) != draft.get("byte_length")
            or hashlib.sha256(raw).hexdigest() != draft["sha256"]
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if gate is not None:
            gate.require_bundle(bearer=bearer, case_id=case_id, sources=drafts, action=Action.PROCESS)
        return raw

    if ((legal_discovery_index is not None and legal_discovery_may_display is not None)
            or (legal_discovery_catalog is not None and legal_discovery_catalog_may_display is not None)):
        from apps.api.dossier_legal_discovery import bind_legal_discovery

        bind_legal_discovery(
            router, base, active, frozen_draft_bytes, legal_discovery_index, legal_discovery_may_display,
            catalog_index=legal_discovery_catalog, may_display_catalog=legal_discovery_catalog_may_display,
            history=legal_discovery_history, may_display_history=legal_discovery_history_may_display,
            research_locators=legal_discovery_locators, may_display_locator=legal_discovery_locator_may_display,
        )

    if model_advisor is not None:
        advisor = model_advisor

        model_path = base + "/snapshots/{snapshot_hash}/references/{reference_id}/model-advisory"

        def current_legal_scope(
            s: DossierStore, bearer: str, case_id: str, brief_id: str,
            snapshot_hash: str, reference_id: str,
        ) -> tuple[dict[str, Any], bytes]:
            if not re.fullmatch(r"[a-f0-9]{64}", snapshot_hash):
                raise HTTPException(422, "invalid snapshot")
            if not re.fullmatch(r"law-[a-f0-9]{64}", reference_id):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            report, original = reopen_for_mutation(s, bearer, case_id, brief_id, snapshot_hash)
            if (report.get("snapshot_hash") != snapshot_hash
                    or s.current_draft_version(bearer, case_id) != brief_id):
                raise HTTPException(412, "draft superseded")
            if not any(
                f.get("finding_kind") == "legal" and f.get("reference_id") == reference_id
                for f in report.get("findings", [])
            ):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            return report, original

        def model_response(data: dict[str, Any]) -> Response:
            return Response(
                canonical(data),
                media_type="application/json",
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
            )

        @router.get(model_path)
        def model_advisory_capability(
            case_id: str, brief_id: str, snapshot_hash: str, reference_id: str,
            authorization: str | None = Header(default=None),
        ) -> Response:
            s, bearer = active(authorization)
            report, _ = current_legal_scope(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            return model_response({
                "schema": "caseproof-dossier-model-capability-v1",
                "snapshot_hash": snapshot_hash,
                "reference_id": reference_id,
                **advisor.capability(report=report, bearer=bearer, reference_id=reference_id),
            })

        @router.post(model_path)
        def legal_model_advisory(
            case_id: str, brief_id: str, snapshot_hash: str, reference_id: str,
            authorization: str | None = Header(default=None),
            if_match: str | None = Header(default=None),
        ) -> Response:
            s, bearer = active(authorization)
            if if_match != "snapshot_id:" + snapshot_hash:
                raise HTTPException(412, "snapshot precondition required")
            report, _ = current_legal_scope(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            result = advisor.review(
                report=report,
                bearer=bearer,
                reference_id=reference_id,
                require_current_scope=lambda: s.require_current_model_scope(bearer, report),
            )
            current_legal_scope(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            return model_response({
                "schema": "caseproof-dossier-model-advisory-response-v1",
                "snapshot_hash": snapshot_hash,
                "reference_id": reference_id,
                **result,
            })

        claim_path = model_path + "/selected-claim"

        def current_claim(
            s: DossierStore, bearer: str, case_id: str, brief_id: str,
            snapshot_hash: str, reference_id: str,
        ) -> LegalClaimSelection | None:
            report, original = current_legal_scope(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            digest = hashlib.sha256(original).hexdigest()
            drafts = [r for r in report.get("sources", []) if r.get("role") == "draft"]
            if (report.get("case_id") != case_id or report.get("brief_id") != brief_id
                    or len(drafts) != 1 or drafts[0].get("version_id") != brief_id
                    or drafts[0].get("sha256") != digest):
                raise HTTPException(412, "draft binding changed")
            main = next(
                (r.text for r in extract_docx_text_regions(original).regions if r.part == "word/document.xml"),
                None,
            )
            s.require_current_model_scope(bearer, report)
            return select_next_claim(report, reference_id, main, digest) if main is not None else None

        @router.get(claim_path)
        def preview_selected_claim(
            case_id: str, brief_id: str, snapshot_hash: str, reference_id: str,
            authorization: str | None = Header(default=None),
        ) -> Response:
            s, bearer = active(authorization)
            candidate = current_claim(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            data: dict[str, Any] = {
                "schema": "caseproof-dossier-model-claim-preview-v1",
                "snapshot_hash": snapshot_hash,
                "reference_id": reference_id,
                "candidate": None,
            }
            if candidate is not None:
                try:
                    consent = advisor.capability(
                        report=candidate.report, bearer=bearer, reference_id=candidate.selection_id,
                    )
                except AccessRejected as exc:
                    if exc.code != AccessFailure.RESOURCE_MASKED:
                        raise
                    consent = {"available": False}
                data["candidate"] = {
                    "selection_id": candidate.selection_id,
                    "text": candidate.text,
                    "destination": consent.get("destination") if consent.get("available") is True else None,
                }
            return model_response(data)

        @router.post(claim_path)
        def check_selected_claim(
            case_id: str, brief_id: str, snapshot_hash: str, reference_id: str, body: SelectedClaimBody,
            authorization: str | None = Header(default=None),
            if_match: str | None = Header(default=None),
        ) -> Response:
            s, bearer = active(authorization)
            if if_match != "snapshot_id:" + snapshot_hash:
                raise HTTPException(412, "snapshot precondition required")
            candidate = current_claim(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            if candidate is None or not hmac.compare_digest(candidate.selection_id, body.selection_id):
                raise HTTPException(412, "claim selection changed")
            result = advisor.review(
                report=candidate.report,
                bearer=bearer,
                reference_id=candidate.selection_id,
                require_current_scope=lambda: s.require_current_model_scope(bearer, candidate.report),
            )
            confirmed = current_claim(s, bearer, case_id, brief_id, snapshot_hash, reference_id)
            if confirmed is None or confirmed.selection_id != candidate.selection_id:
                raise HTTPException(412, "claim selection changed")
            return model_response({
                "schema": "caseproof-dossier-model-advisory-response-v1",
                "snapshot_hash": snapshot_hash,
                "reference_id": candidate.selection_id,
                **result,
            })

    if luna_multipass_advisor is not None:
        multipass = luna_multipass_advisor
        deep_base = base + "/snapshots/{snapshot_hash}/deep-review"

        def current_deep_review_scope(
            s: DossierStore,
            bearer: str,
            case_id: str,
            brief_id: str,
            snapshot_hash: str,
        ) -> tuple[dict[str, Any], bytes]:
            if not re.fullmatch(r"[a-f0-9]{64}", snapshot_hash):
                raise HTTPException(422, "invalid snapshot")
            report, original = reopen_for_mutation(s, bearer, case_id, brief_id, snapshot_hash)
            if (
                report.get("snapshot_hash") != snapshot_hash
                or s.current_draft_version(bearer, case_id) != brief_id
            ):
                raise HTTPException(412, "draft superseded")
            digest = hashlib.sha256(original).hexdigest()
            drafts = [r for r in report.get("sources", []) if r.get("role") == "draft"]
            if (
                report.get("case_id") != case_id
                or report.get("brief_id") != brief_id
                or len(drafts) != 1
                or drafts[0].get("version_id") != brief_id
                or drafts[0].get("sha256") != digest
            ):
                raise HTTPException(412, "draft binding changed")
            return report, original

        def deep_review_response(data: dict[str, Any]) -> Response:
            return Response(
                canonical(data),
                media_type="application/json",
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        mount_native_consent(
            router=router, dossier_base=base, active=active, current_scope=current_deep_review_scope,
            respond=deep_review_response, multipass=multipass,
            decision_destination=model_advisor.destination if model_advisor is not None else None,
        )

        @router.get(deep_base + "/capability")
        def luna_multipass_capability(
            case_id: str,
            brief_id: str,
            snapshot_hash: str,
            authorization: str | None = Header(default=None),
        ) -> Response:
            s, bearer = active(authorization)
            if (
                multipass.native_consent is not None
                and not multipass.native_consent.allows_case(case_id)
            ):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            report, original = current_deep_review_scope(s, bearer, case_id, brief_id, snapshot_hash)
            return deep_review_response({
                "schema": "caseproof-luna-multipass-capability-v1",
                "snapshot_hash": snapshot_hash,
                "brief_id": brief_id,
                **multipass.capability(report=report, original=original, bearer=bearer),
            })

        @router.post(deep_base + "/luna-queue")
        def luna_multipass_queue(
            case_id: str,
            brief_id: str,
            snapshot_hash: str,
            body: LunaMultipassBody,
            authorization: str | None = Header(default=None),
            if_match: str | None = Header(default=None),
        ) -> Response:
            s, bearer = active(authorization)
            if if_match != "snapshot_id:" + snapshot_hash:
                raise HTTPException(412, "snapshot precondition required")
            if (
                multipass.native_consent is not None
                and not multipass.native_consent.allows_case(case_id)
            ):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            report, original = current_deep_review_scope(s, bearer, case_id, brief_id, snapshot_hash)

            def require_current() -> None:
                if (
                    multipass.native_consent is not None
                    and not multipass.native_consent.allows_case(case_id)
                ):
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                s.require_current_model_scope(bearer, report)
                if multipass.native_consent is not None:
                    s.require_deep_review_issuer(bearer, case_id, verify_identity=False)

            result = multipass.run_queue(
                report=report,
                original=original,
                bearer=bearer,
                enable_pass2=body.enable_pass2,
                max_calls=body.max_calls,
                require_current_scope=require_current,
            )
            # Re-verify draft currency before returning so a Word revision never receives stale leads.
            current_deep_review_scope(s, bearer, case_id, brief_id, snapshot_hash)
            return deep_review_response(result)

        if model_advisor is not None:
            decision_advisor = model_advisor

            def selected_advice(
                s: DossierStore, bearer: str, case_id: str, brief_id: str, snapshot_hash: str,
                queue_item_id: str, if_match: str | None, legacy: ExhibitAdvisoryBody | None = None,
            ) -> dict[str, Any]:
                if if_match != "snapshot_id:" + snapshot_hash:
                    raise HTTPException(412, "snapshot precondition required")
                if not re.fullmatch(r"lclaim-[a-f0-9]{32}", queue_item_id):
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                report, original = current_deep_review_scope(s, bearer, case_id, brief_id, snapshot_hash)
                current = multipass.resolve_queue_item(report, bearer, queue_item_id)
                if not isinstance(current, dict):
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                try:
                    quote = rebound_quote(current, original, report, queue_item_id)
                except SelectionUnavailable:
                    raise HTTPException(412, "claim anchor changed") from None
                context = current.get("tier1_context")
                if not isinstance(context, dict) or context.get("finding_kind") not in {"legal", "exhibit"}:
                    raise HTTPException(409, "no unique pinned reference")
                reference = context.get("reference_id")
                if not isinstance(reference, str) or not reference:
                    raise HTTPException(409, "no unique pinned reference")
                kind = "law" if context["finding_kind"] == "legal" else "exhibit"
                if legacy is not None and (
                    kind != "exhibit" or legacy.paragraph_ordinal != current.get("paragraph_ordinal")
                    or legacy.exhibit_reference_id != reference
                ):
                    raise HTTPException(412, "selection does not match the queue")
                envelope = {
                    "schema": "caseproof-selected-claim-advisory-v1",
                    "case_id": case_id, "brief_id": brief_id, "snapshot_hash": snapshot_hash,
                    "queue_item_id": queue_item_id, "reference_id": reference, "source_kind": kind,
                    "tier1_override_permitted": False,
                }
                common = {
                    "schema": ("caseproof-dossier-model-advisory-response-v1" if kind == "law"
                               else "caseproof-exhibit-decision1-advisory-v1"),
                    "queue_item_id": queue_item_id, "reference_id": queue_item_id, "brief_id": brief_id,
                    "snapshot_hash": snapshot_hash, "tier1_override_permitted": False,
                    "legal_support_verified": False, "release_authorized": False,
                }
                rubric = getattr(decision_advisor, "decision_rubric", None)
                if rubric is not None:
                    common["decision_rubric"] = rubric
                if kind == "exhibit":
                    common.update(source_kind="verified_exhibit_page", exhibit_reference_id=reference)
                # Hash before the call; a store returning a shared mutable object cannot
                # invalidate this baseline by mutating both sides of the comparison.
                initial_binding = hashlib.sha256(canonical([current, report]).encode()).digest()

                def authorized() -> tuple[ContentRelease, ContentRelease]:
                    if (
                        multipass.native_consent is not None
                        and not multipass.native_consent.allows_case(case_id)
                    ):
                        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                    s.require_current_model_scope(bearer, report)
                    if multipass.native_consent is not None:
                        s.require_deep_review_issuer(bearer, case_id, verify_identity=False)
                    # Consent for one endpoint never authorizes egress to another.
                    base_release = multipass.authorize_destination(report, bearer, decision_advisor.destination)
                    if multipass.destination != decision_advisor.destination or base_release is None:
                        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                    return base_release, decision_advisor._authorize(report, bearer, queue_item_id)

                initial_base_release, release = authorized()

                def confirm_current() -> ContentRelease:
                    fresh, _ = current_deep_review_scope(s, bearer, case_id, brief_id, snapshot_hash)
                    row = multipass.resolve_queue_item(fresh, bearer, queue_item_id)
                    if row is None:
                        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                    if hashlib.sha256(canonical([row, fresh]).encode()).digest() != initial_binding:
                        raise HTTPException(412, "claim or evidence changed")
                    fresh_base_release, fresh_release = authorized()
                    if (fresh_base_release.grant_id != initial_base_release.grant_id
                            or fresh_release.grant_id != release.grant_id):
                        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                    return fresh_release

                def abstain(reason: str) -> dict[str, Any]:
                    confirm_current()
                    return {**envelope, "advisory": {**common, "state": "not_evaluated",
                            "reason": reason, "ui_status": "insufficient_source"}}

                if current.get("decision1_eligibility") != "eligible_on_selection":
                    return abstain("not_eligible_for_advisory")
                if current.get("quote_omits_paragraph_qualifier") is not False:
                    return abstain("incomplete_qualified_claim")
                try:
                    source = frozen_source(current, report, kind, reference)
                except SelectionUnavailable:
                    return abstain("unavailable_pinned_source")

                def before_dispatch(stage: Literal["extraction", "verification"]) -> None:
                    # Luna already selected a unique, server-anchored span. No second
                    # extraction call, charge or disclosure for this same selection.
                    if stage == "extraction":
                        return
                    active_release = confirm_current()
                    if not multipass.reserve_selected_decision(report, stage, decision_advisor.reserve_call, active_release):
                        raise HTTPException(429, "selected advisory reservation unavailable")
                    confirm_current()

                def exact_quote(_: dict[str, Any]) -> dict[str, str]:
                    return {"claim_quote": quote.strip()}

                def compute() -> dict[str, Any]:
                    if kind == "law":
                        # Preserve the frozen source, pack and its deterministic verdict.
                        # Only the advisory projection is bound to the exact selected span.
                        selected_law = {**source, "reference_id": queue_item_id, "draft_context": quote}
                        scoped = {**report, "legal_check": {**report["legal_check"], "rows": [selected_law]}}
                        try:
                            law_input = prepare_legal_review_input(
                                report=scoped, reference_id=queue_item_id, bearer=bearer, release=release,
                                destination=decision_advisor.destination, now=datetime.now(UTC),
                            )
                        except ValueError:
                            return {"state": "not_evaluated", "reason": "unavailable_pinned_source"}
                        return run_legal_review(
                            law_input, extract=exact_quote, decide=decision_advisor.decide, before_call=before_dispatch,
                        )
                    else:
                        return run_exhibit_claim_decision1(
                            report=report, queue_item_id=queue_item_id, exhibit_reference_id=reference,
                            draft_context=quote, exhibit_page_text=source["source_text_context"],
                            expected_page_text_sha256=context["source_text_sha256"],
                            bearer=bearer, release=release, destination=decision_advisor.destination,
                            now=datetime.now(UTC), extract=exact_quote, decide=decision_advisor.decide,
                            before_call=before_dispatch,
                        )

                key = digest_key("selected-decision-v1", case_id, brief_id, snapshot_hash, queue_item_id)
                # A spent selection from an older rubric is not silently relabelled
                # or repeated. Same key + changed policy is a settings conflict.
                policy_parts = [decision_advisor.destination, DECISION_MODEL, EVIDENCE_POLICY_VERSION, initial_binding.hex()]
                if rubric is not None:
                    policy_parts.append(rubric)
                policy = digest_key(*policy_parts)
                result = once_per_selection(
                    ledger=multipass.run_ledger, key=key, policy=policy, confirm=confirm_current, compute=compute,
                )
                # Revalidate both issuers and immutable inputs after the last provider call.
                confirm_current()
                return {**envelope, "advisory": {**common, **result}}

            @router.post(deep_base + "/claims/{queue_item_id}/model-advisory")
            def luna_selected_claim_advisory(
                case_id: str, brief_id: str, snapshot_hash: str, queue_item_id: str, body: QueueSelectionBody,
                authorization: str | None = Header(default=None), if_match: str | None = Header(default=None),
            ) -> Response:
                s, bearer = active(authorization)
                return deep_review_response(
                    selected_advice(s, bearer, case_id, brief_id, snapshot_hash, queue_item_id, if_match)
                )

            @router.post(deep_base + "/exhibit-advisory")
            def luna_exhibit_decision1_advisory(
                case_id: str, brief_id: str, snapshot_hash: str, body: ExhibitAdvisoryBody,
                authorization: str | None = Header(default=None), if_match: str | None = Header(default=None),
            ) -> Response:
                # Legacy coordinates are assertions, never selectors. Keep the old response shape.
                s, bearer = active(authorization)
                data = selected_advice(s, bearer, case_id, brief_id, snapshot_hash, body.queue_item_id, if_match, body)
                return deep_review_response(data["advisory"])

    @router.get(base + "/claim-candidates")
    def claim_candidates(
        case_id: str,
        brief_id: str,
        snapshot_hash: str = Query(pattern=r"^[0-9a-f]{64}$"),
        authorization: str | None = Header(default=None),
    ) -> Response:
        """Read claim candidates from a frozen, current, signed dossier snapshot.

        GET never calls the snapshot-creating load() operation. It validates
        document rights and exact original bytes without promoting candidates
        to factual or semantic findings.
        """
        s, bearer = active(authorization)
        if s.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(409, "draft superseded")
        frozen = s.frozen_report(bearer, case_id, brief_id, snapshot_hash)
        gate = getattr(s, "rights_gate", None)
        if gate is not None:
            gate.require_bundle(
                bearer=bearer, case_id=case_id,
                sources=frozen.get("sources", []), action=Action.PROCESS,
            )
        report, original = s.reopen(bearer, case_id, brief_id, snapshot_hash)
        digest = hashlib.sha256(original).hexdigest()
        drafts = [
            row for row in report.get("sources", [])
            if row.get("role") == "draft" and row.get("version_id") == brief_id
        ]
        if (len(drafts) != 1 or drafts[0].get("sha256") != digest
                or report.get("case_id") != case_id or report.get("brief_id") != brief_id
                or report.get("snapshot_hash") != snapshot_hash):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        discovery = discover_docx_claim_candidates(original, include_paragraphs=True)
        if discovery.original_sha256 != digest:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        argument_pairs = build_argument_pairs(discovery.candidates, report)
        evidence_links = project_pleading_evidence(discovery.candidates, report)
        if evidence_links:
            s.require_current_processing_scope(bearer, report)
            # The signed snapshot also binds the current inventory confirmation.
            s.frozen_report(bearer, case_id, brief_id, snapshot_hash)
        elif gate is not None:
            gate.require_bundle(
                bearer=bearer, case_id=case_id,
                sources=report.get("sources", []), action=Action.PROCESS,
            )
        if s.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(409, "draft superseded during read")
        response_data = {
            **discovery.response(),
            "argument_pairs": argument_pairs,
            "evidence_links": evidence_links,
            "case_id": case_id,
            "brief_id": brief_id,
            "snapshot_hash": snapshot_hash,
        }
        serialized = canonical(response_data)
        if len(serialized.encode()) > 750_000:
            # Do not make an otherwise valid candidate response unavailable
            # just to add paragraph previews. Keep their omission visible.
            roster = discovery.coverage["paragraph_inventory"]
            roster["rows"] = []
            roster["not_listed"] = roster["encountered"]
            serialized = canonical(response_data)
        if len(serialized.encode()) > 750_000:
            # Preserve the remaining coverage when optional evidence links
            # alone would push a valid response over its existing size budget.
            response_data["evidence_links"] = [
                {"claim_id": row["claim_id"], "links": [], "omitted_links": len(row["links"]) + row["omitted_links"]}
                for row in evidence_links
            ]
            serialized = canonical(response_data)
        if len(serialized.encode()) > 750_000:
            raise HTTPException(422, "claim-candidate output budget exceeded")
        return Response(
            serialized,
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer",
            },
        )

    @router.get(base + "/paragraphs/inspection")
    def paragraph_inspection(
        case_id: str, brief_id: UUID,
        ordinal: int = Query(ge=1, le=MAX_PARAGRAPH_ROWS),
        snapshot_hash: str = Query(pattern=r"^[0-9a-f]{64}$"),
        authorization: str | None = Header(default=None),
    ) -> Response:
        """Read just one bounded derived paragraph from the authorized original."""
        s, bearer = active(authorization)
        version = str(brief_id)
        report = s.frozen_report(bearer, case_id, version, snapshot_hash)
        s.require_current_processing_scope(bearer, report)
        raw = frozen_draft_bytes(s, bearer, case_id, version, report)
        # frozen_draft_bytes has already matched these bytes to the signed draft.
        digest = hashlib.sha256(raw).hexdigest()
        try:
            anchor, content = inspect_paragraph(
                raw, snapshot_sha256=snapshot_hash, draft_version_id=brief_id,
                expected_draft_sha256=digest, ordinal=ordinal,
            )
        except ValueError:
            raise HTTPException(422, "paragraph inspection unavailable") from None
        # Both source changes and a new confirmation make the selection stale.
        s.require_current_processing_scope(bearer, report)
        s.frozen_report(bearer, case_id, version, snapshot_hash)
        return Response(
            canonical({
                "schema": "caseproof-paragraph-inspection-v1",
                "case_id": case_id, "brief_id": version, "snapshot_hash": snapshot_hash,
                "original_sha256": anchor.draft_sha256, "part": anchor.part,
                "ordinal": anchor.ordinal, "text": content, "review_recorded": False,
            }),
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer",
            },
        )

    @router.get(base + "/claim-candidates/{claim_id}/exhibit-passages")
    def claim_exhibit_passages(
        case_id: str,
        brief_id: str,
        claim_id: str,
        snapshot_hash: str = Query(pattern=r"^[0-9a-f]{64}$"),
        authorization: str | None = Header(default=None),
        claim_phrase_start: int | None = Query(default=None, ge=0, le=1200),
        claim_phrase_end: int | None = Query(default=None, ge=0, le=1200),
    ) -> Response:
        """Advisory text leads in the current signed bundle; no review write."""
        if not re.fullmatch(r"claim-[0-9a-f]{24}", claim_id):
            raise HTTPException(422, "invalid claim candidate")
        s, bearer = active(authorization)
        frozen = s.frozen_report(bearer, case_id, brief_id, snapshot_hash)
        s.require_current_processing_scope(bearer, frozen)
        report, originals = s.reopen_originals(bearer, case_id, brief_id, snapshot_hash)
        discovery = discover_docx_claim_candidates(originals[brief_id])
        claim = next((item for item in discovery.candidates if item.claim_id == claim_id), None)
        if claim is None:
            raise HTTPException(404, "claim candidate not found")
        span = None
        if claim_phrase_start is not None or claim_phrase_end is not None:
            if claim_phrase_start is None or claim_phrase_end is None:
                raise HTTPException(422, "invalid claim phrase")
            span = (claim_phrase_start, claim_phrase_end)
        try:
            result = search_verified_exhibits(claim.text, report["sources"], originals, phrase_span=span)
        except InvalidClaimPhrase:
            raise HTTPException(422, "invalid claim phrase") from None
        s.require_current_processing_scope(bearer, report)
        # Source confirmation may have changed without changing original bytes.
        s.frozen_report(bearer, case_id, brief_id, snapshot_hash)
        filenames = {row["version_id"]: row["filename"] for row in report["sources"] if row["role"] == "exhibit"}
        return Response(
            canonical({
                "schema": "caseproof-claim-exhibit-leads-v1",
                "snapshot_hash": snapshot_hash,
                "claim_id": claim_id,
                **({"claim_phrase": span} if span is not None else {}),
                **asdict(result),
                "leads": [{**asdict(lead), "source_byte_length": len(originals[lead.version_id]),
                           "source_filename": filenames[lead.version_id],
                           "milestone_gap": compare_exhibit_milestone(claim.text, lead.excerpt)}
                          for lead in result.leads],
            }),
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )


    @router.post(base + "/claim-candidates/{claim_id}/exhibit-passages/preview")
    def claim_exhibit_preview(
        case_id: str, brief_id: str, claim_id: str, body: ClaimExhibitPreviewBody,
        authorization: str | None = Header(default=None), if_match: str | None = Header(default=None),
    ) -> Response:
        """Validate one evidence input for future review; never write a decision."""
        s, bearer = active(authorization)
        if not re.fullmatch(r"claim-[0-9a-f]{24}", claim_id):
            raise HTTPException(422, "invalid claim candidate")
        if if_match != f"snapshot_id:{body.snapshot_hash}":
            raise HTTPException(412, "snapshot precondition required")
        report = s.frozen_report(bearer, case_id, brief_id, body.snapshot_hash)
        s.require_current_processing_scope(bearer, report)
        sources = {row["version_id"]: row for row in report["sources"]}
        exhibit = sources.get(body.version_id)
        draft = sources.get(brief_id)
        if exhibit is None or exhibit["role"] != "exhibit" or draft is None or draft["role"] != "draft":
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)

        def exact_original(row: dict[str, Any]) -> bytes:
            try:
                raw = s.client.library.read(
                    bearer=bearer, case_id=case_id, document_id=row["document_id"], version_id=row["version_id"],
                )
            except PrivateStorageFailure:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
            if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            return raw

        discovery = discover_docx_claim_candidates(exact_original(draft))
        claim = next((item for item in discovery.candidates if item.claim_id == claim_id), None)
        if claim is None:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        raw = exact_original(exhibit)
        try:
            binding, lead = preview_verified_exhibit_selection(
                selection=body, draft_sha256=discovery.original_sha256, claim_id=claim_id, claim_text=claim.text,
                source=exhibit, raw=raw,
            )
        except ValueError:
            raise HTTPException(412, "exhibit passage changed or is unavailable") from None
        s.require_current_processing_scope(bearer, report)
        # The snapshot RPC also checks the latest inventory confirmation;
        # changing only confirmation can stale a preview without new source bytes.
        s.frozen_report(bearer, case_id, brief_id, body.snapshot_hash)
        coordinates = asdict(binding)
        del coordinates["snapshot"]
        return Response(
            canonical({
                "schema": "caseproof-claim-exhibit-preview-v1",
                "case_id": case_id,
                "brief_id": brief_id,
                "snapshot_hash": binding.snapshot,
                **coordinates,
                "fingerprint": binding.fingerprint,
                **({"claim_phrase": body.claim_phrase} if body.claim_phrase is not None else {}),
                "excerpt": lead.excerpt,
                "milestone_gap": compare_exhibit_milestone(claim.text, lead.excerpt),
                "review_recorded": False,
            }),
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )

    @router.get(base)
    def dossier(
        case_id: str,
        brief_id: str,
        snapshot_hash: str | None = None,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        return read_dossier_report(s, bearer, case_id, brief_id, snapshot_hash)[0]

    @router.get(base + "/history/{snapshot_hash}")
    def historical_dossier(
        case_id: str, brief_id: str, snapshot_hash: str, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        if len(snapshot_hash) != 64 or any(c not in "0123456789abcdef" for c in snapshot_hash):
            raise HTTPException(422, "invalid snapshot identity")
        report = s.frozen_report(bearer, case_id, brief_id, snapshot_hash, historical=True)
        return {
            "mode": "historical_read_only",
            "currentness": "not_asserted",
            "source_availability": "not_assessed",
            "report": report,
        }

    @router.get(base + "/history/{snapshot_hash}/comparison")
    def compare_frozen_findings(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        current_brief_id: str,
        current_snapshot_hash: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        from application.litigation.finding_drift import explain_finding_drift

        s, bearer = active(authorization)
        for digest in (snapshot_hash, current_snapshot_hash):
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise HTTPException(422, "invalid snapshot identity")
        for version in (brief_id, current_brief_id):
            try:
                if str(UUID(version)) != version:
                    raise ValueError
            except ValueError:
                raise HTTPException(422, "invalid draft version") from None
        old = s.frozen_report(bearer, case_id, brief_id, snapshot_hash, historical=True)
        new = s.frozen_report(bearer, case_id, current_brief_id, current_snapshot_hash, historical=True)
        if (
            old.get("brief_id") != brief_id
            or old.get("snapshot_hash") != snapshot_hash
            or new.get("brief_id") != current_brief_id
            or new.get("snapshot_hash") != current_snapshot_hash
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            return explain_finding_drift(old, new)
        except ValueError:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None

    @router.get(base + "/history/{snapshot_hash}/paragraph-comparison")
    def compare_frozen_paragraphs(
        case_id: str, brief_id: UUID, snapshot_hash: str, current_brief_id: UUID,
        current_snapshot_hash: str = Query(pattern=r"^[0-9a-f]{64}$"),
        authorization: str | None = Header(default=None),
    ) -> Response:
        """Compare authorized current and archived drafts on explicit request."""
        s, bearer = active(authorization)
        if not re.fullmatch(r"[a-f0-9]{64}", snapshot_hash):
            raise HTTPException(422, "invalid snapshot identity")
        prior_version, next_version = str(brief_id), str(current_brief_id)
        old = s.frozen_report(bearer, case_id, prior_version, snapshot_hash, historical=True)
        new = s.frozen_report(bearer, case_id, next_version, current_snapshot_hash)
        s.require_current_processing_scope(bearer, new)
        before = frozen_draft_bytes(s, bearer, case_id, prior_version, old)
        after = frozen_draft_bytes(s, bearer, case_id, next_version, new)
        try:
            diff = compare_paragraphs(comparable_main_paragraphs(before), comparable_main_paragraphs(after))
        except ValueError:
            raise HTTPException(422, "paragraph comparison unavailable") from None
        s.frozen_report(bearer, case_id, prior_version, snapshot_hash, historical=True)
        gate = getattr(s, "rights_gate", None)
        if gate is not None:
            for frozen, version in ((old, prior_version), (new, next_version)):
                selected = [row for row in frozen["sources"] if row["version_id"] == version]
                gate.require_bundle(bearer=bearer, case_id=case_id, sources=selected, action=Action.PROCESS)
        s.require_current_processing_scope(bearer, new)
        s.frozen_report(bearer, case_id, next_version, current_snapshot_hash)
        return Response(canonical({
            "schema": "caseproof-paragraph-drift-v1", "case_id": case_id,
            "previous_brief_id": prior_version, "previous_snapshot_hash": snapshot_hash,
            "current_brief_id": next_version, "current_snapshot_hash": current_snapshot_hash,
            "scope": "exact_main_body_text_only", "review_transfer": "never", **diff,
        }), media_type="application/json", headers={
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
        })

    @router.get(base + "/history/{snapshot_hash}/sources/{version_id}/original")
    def historical_original(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        version_id: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        s, bearer = active(authorization)
        if len(snapshot_hash) != 64 or any(c not in "0123456789abcdef" for c in snapshot_hash):
            raise HTTPException(422, "invalid snapshot identity")
        def resolve() -> dict[str, Any]:
            report = s.frozen_report(bearer, case_id, brief_id, snapshot_hash, historical=True)
            matches = [row for row in report.get("sources", []) if row.get("version_id") == version_id]
            if len(matches) != 1:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            return dict(matches[0])

        row, raw = _read_bound_original(s.client.library.read, resolve, bearer=bearer, case_id=case_id)
        return Response(
            raw,
            media_type="application/octet-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": "attachment; filename=caseproof-historical-original",
                "X-CaseProof-Snapshot": snapshot_hash,
                "X-CaseProof-Original-SHA256": row["sha256"],
            },
        )

    @router.post(base + "/checks")
    def check_with_languages(
        case_id: str,
        brief_id: str,
        body: VerificationOptions,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        return s.load(
            bearer,
            case_id,
            brief_id,
            language_context={
                "draft_language": body.draft_language,
                "source_languages": body.source_languages,
            },
            require_confirmed_inventory=body.require_confirmed_inventory,
        )[0]

    @router.get(base + "/snapshots/{snapshot_hash}/references/{reference_id}/correction-anchor")
    def correction_anchor_route(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        reference_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        report, original = s.reopen(bearer, case_id, brief_id, snapshot_hash)
        finding = next((f for f in report["findings"] if f["reference_id"] == reference_id), None)
        if finding is None:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        try:
            index = correction_anchor(original, finding)
            locator = bound_locator(original, finding, brief_id)
        except ValueError:
            raise HTTPException(422, "unsupported or ambiguous correction anchor") from None
        return {
            "snapshot_hash": snapshot_hash,
            "brief_version_id": brief_id,
            "reference_id": reference_id,
            "original_sha256": hashlib.sha256(original).hexdigest(),
            "paragraph_index": index,
            "before": finding["literal"],
            "locator_identity": locator,
        }

    @router.get(base + "/snapshots/{snapshot_hash}/references/{reference_id}/correction-operations")
    def correction_operations(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        reference_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        report = s.frozen_report(bearer, case_id, brief_id, snapshot_hash, historical=True)
        if not any(f["reference_id"] == reference_id for f in report["findings"]):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        result = s.revisions.recovery(bearer, case_id, brief_id, snapshot_hash, reference_id)
        if not isinstance(result.get("operations"), list) or len(result["operations"]) > 20:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return {**result, "current_draft_version_id": s.current_draft_version(bearer, case_id)}

    @router.get(base + "/corrections/review-receipt")
    def correction_review_receipt(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        reference_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        if len(snapshot_hash) != 64 or any(c not in "0123456789abcdef" for c in snapshot_hash):
            raise HTTPException(422, "invalid snapshot")
        if not 1 <= len(reference_id) <= 256:
            raise HTTPException(422, "invalid reference")
        return s.correction_review_receipt(bearer, case_id, brief_id, snapshot_hash, reference_id)

    @router.post(base + "/corrections/preview")
    def correction_preview(
        case_id: str,
        brief_id: str,
        body: CorrectionPreviewBody,
        authorization: str | None = Header(default=None),
        if_match: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        if if_match != "snapshot_id:" + body.snapshot_hash:
            raise HTTPException(412, "snapshot precondition required")
        report, original = reopen_for_mutation(s, bearer, case_id, brief_id, body.snapshot_hash)
        if report["snapshot_hash"] != body.snapshot_hash:
            raise HTTPException(412, "snapshot is stale")
        finding = next((f for f in report["findings"] if f["reference_id"] == body.reference_id), None)
        if finding is None:
            raise HTTPException(422, "unknown correction reference")
        try:
            validate_correction_target(original, finding, brief_id, body)
            derivative = corrected_docx_preview(
                original,
                expected_sha256=body.original_sha256,
                paragraph_index=body.paragraph_index,
                before=body.before,
                after=body.after,
            )
        except ValueError:
            raise HTTPException(422, "unsupported or stale correction range") from None
        return {
            "schema": "caseproof-docx-correction-preview-v1",
            "reference_id": body.reference_id,
            "paragraph_index": body.paragraph_index,
            "before": body.before,
            "after": body.after,
            "brief_version_id": brief_id,
            "snapshot_hash": body.snapshot_hash,
            "committed": False,
            "requires_new_draft_version": True,
            "requires_recheck": True,
            "invalidates_snapshot_hash": body.snapshot_hash,
            "original_sha256": body.original_sha256,
            "derivative_sha256": hashlib.sha256(derivative).hexdigest(),
            "derivative_byte_length": len(derivative),
        }

    @router.post(base + "/corrections/status")
    def correction_status(
        case_id: str,
        brief_id: str,
        body: CorrectionCommitBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        return s.correction_status(bearer, case_id, brief_id, body)

    @router.post(base + "/corrections/commit")
    def correction_commit(
        case_id: str,
        brief_id: str,
        body: CorrectionCommitBody,
        authorization: str | None = Header(default=None),
        if_match: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        if if_match != "snapshot_id:" + body.snapshot_hash:
            raise HTTPException(412, "snapshot precondition required")
        if idempotency_key != body.request_id:
            raise HTTPException(422, "idempotency key must match durable correction request")
        return s.commit_correction(bearer, case_id, brief_id, body)

    @router.post(base + "/recheck")
    def recheck(
        case_id: str, brief_id: str, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        # The requested version must be current, not merely an accessible historical
        # derivative. Check again after processing to fence concurrent activation.
        if s.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(409, "superseded draft cannot be rechecked")
        report = s.load(bearer, case_id, brief_id)[0]
        if report.get("brief_id") != brief_id or s.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(409, "draft superseded during recheck")
        return report

    @router.post(base + "/confirmation")
    def confirm(
        case_id: str,
        brief_id: str,
        body: InventoryConfirmation,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        try:
            UUID(body.request_id)
            sources, originals = s.sources(bearer, case_id)
            if not any(x["role"] == "draft" and x["version_id"] == brief_id for x in sources):
                raise ValueError("draft outside preserved matter")
            inventory = [x for x in sources if x["role"] == "inventory"]
            if len(inventory) != 1:
                raise ValueError("missing inventory")
            inventory_text = originals[inventory[0]["version_id"]].decode("utf-8")
            refs = detect_exhibit_references(inventory_text, region="inventory")
            for exception in body.exceptions:
                if exception.citation not in inventory_text:
                    raise ValueError("inventory exception not anchored in original")
            identities = {("stuk" if r.label.startswith("stuk") else "piece", r.number) for r in refs}
            source_by_id = {x["version_id"]: x for x in sources if x["role"] == "exhibit"}
            for entry in body.entries:
                if (entry.label, entry.number) not in identities:
                    raise ValueError("identity absent from preserved inventory")
                if entry.source_version_id is not None and entry.source_version_id not in source_by_id:
                    raise ValueError("source outside bundle")
                if entry.source_bindings:
                    effective_bindings = list(entry.source_bindings)
                    for binding in effective_bindings:
                        src = source_by_id.get(binding.source_version_id)
                        if src is None:
                            raise ValueError("source outside bundle")
                        if (
                            binding.pdf_page_end is not None
                            and binding.pdf_page_end > src.get("page_count", 0)
                        ):
                            raise ValueError("binding page range outside preserved source")
                elif entry.source_version_id is not None:
                    effective_bindings = [
                        ExhibitSourceBinding(source_version_id=entry.source_version_id, part_order=1)
                    ]
                else:
                    effective_bindings = []
                for page in entry.pages:
                    if not effective_bindings:
                        raise ValueError("page mapping without bound source")
                    if page.source_version_id is not None:
                        if page.source_version_id not in source_by_id:
                            raise ValueError("page mapping source outside bundle")
                        matching_bindings = [
                            b for b in effective_bindings if b.source_version_id == page.source_version_id
                        ]
                        if not matching_bindings:
                            raise ValueError("page mapping source not bound to exhibit")
                    else:
                        if len(effective_bindings) != 1:
                            raise ValueError("multi-PDF exhibit requires explicit page source_version_id")
                        matching_bindings = effective_bindings
                    if not any(
                        page.pdf_page <= source_by_id[b.source_version_id].get("page_count", 0)
                        and (
                            b.pdf_page_start is None
                            or b.pdf_page_end is None
                            or b.pdf_page_start <= page.pdf_page <= b.pdf_page_end
                        )
                        for b in matching_bindings
                    ):
                        raise ValueError("page outside preserved source or confirmed exhibit range")
        except (ValueError, UnicodeError):
            raise HTTPException(422, "invalid inventory/source/page confirmation") from None
        if body.inventory_complete and {(e.label, e.number) for e in body.entries} != identities:
            raise HTTPException(
                422, "complete inventory confirmation must include every discovered inventory identity"
            )
        payload = body.model_dump(exclude={"bundle_signature", "request_id"})
        return s.rpc(
            bearer,
            case_id,
            "confirm",
            {"bundle_signature": body.bundle_signature, "request_id": body.request_id, "payload": payload},
        )

    @router.get(base + "/snapshots/{snapshot_hash}/review-source-bindings")
    def review_source_bindings(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Optional authorized view; never changes canonical signed export bytes."""
        if not re.fullmatch(r"[0-9a-f]{64}", snapshot_hash):
            raise HTTPException(422, "invalid snapshot")
        s, bearer = active(authorization)
        report, _ = read_dossier_report(s, bearer, case_id, brief_id, snapshot_hash, decisions=True)
        try:
            bindings = project_review_source_bindings(report, report["human_decisions"])
        except (ValueError, KeyError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        return {
            "schema": "caseproof-review-source-bindings-view-v1",
            "snapshot_hash": report["snapshot_hash"],
            "bindings": bindings,
            "signed_as_one_record": False,
            "notice": "Read-only correspondence, not a newly signed human review receipt.",
        }

    @router.get(base + "/reviews", response_model=ReviewLedgerView, response_model_by_alias=True)
    def review_ledger(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        authorization: str | None = Header(default=None),
    ) -> ReviewLedgerView:
        s, bearer = active(authorization)
        # A current review is never authorized by a historical snapshot alone.
        report, _ = s.reopen(bearer, case_id, brief_id, snapshot_hash)
        rows = s.rpc(bearer, case_id, "decisions", {"snapshot_hash": snapshot_hash})
        if not isinstance(rows.get("decisions"), list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            result = ReviewLedgerView.model_validate(
                {
                    "schema": "caseproof-review-ledger-v1",
                    "case_id": case_id,
                    "brief_id": brief_id,
                    "snapshot_hash": report["snapshot_hash"],
                    "decisions": rows["decisions"],
                }
            )
            references = {f["reference_id"] for f in report["findings"]}
            if any(decision.reference_id not in references for decision in result.decisions):
                raise ValueError("Orphan review")
        except (ValidationError, ValueError, KeyError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        return result

    @router.get(
        base + "/snapshots/{snapshot_hash}/references/{reference_id}/draft-context",
        response_model=DraftExcerptView,
        response_model_by_alias=True,
    )
    def draft_context(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        reference_id: str,
        authorization: str | None = Header(default=None),
    ) -> DraftExcerptView:
        s, bearer = active(authorization)
        report, original = s.reopen(bearer, case_id, brief_id, snapshot_hash)
        finding = next((f for f in report["findings"] if f["reference_id"] == reference_id), None)
        if finding is None:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        text_by_part = {r.part: r.text for r in extract_docx_text_regions(original).regions}
        region = finding.get("region")
        offsets = finding.get("offsets")
        literal = finding.get("literal")
        excerpt = ""
        start = end = 0
        available = False
        if (
            isinstance(region, str)
            and region in text_by_part
            and isinstance(offsets, dict)
            and type(offsets.get("start")) is int
            and type(offsets.get("end")) is int
            and isinstance(literal, str)
        ):
            source_text = text_by_part[region]
            a, b = offsets["start"], offsets["end"]
            if 0 <= a < b <= len(source_text) and source_text[a:b] == literal:
                left = max(0, a - 750)
                right = min(len(source_text), b + 750)
                if right - left <= 2400:
                    excerpt = source_text[left:right]
                    start, end = a - left, b - left
                    available = True
        return DraftExcerptView(
            schema="caseproof-draft-excerpt-v1",
            case_id=case_id,
            brief_id=brief_id,
            snapshot_hash=snapshot_hash,
            reference_id=reference_id,
            original_sha256=hashlib.sha256(original).hexdigest(),
            available=available,
            region=region if available else None,
            excerpt=excerpt,
            selection_start=start,
            selection_end=end,
            reason=None if available else "unsupported_or_ambiguous_anchor",
        )

    @router.post(base + "/reviews")
    def review(
        case_id: str,
        brief_id: str,
        body: VisualDecisionBody,
        authorization: str | None = Header(default=None),
        if_match: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        if if_match != "snapshot_id:" + body.snapshot_hash:
            raise HTTPException(412, "snapshot precondition required")
        if idempotency_key != str(body.request_id):
            raise HTTPException(422, "idempotency key must match durable review request")
        report, _ = reopen_for_mutation(s, bearer, case_id, brief_id, body.snapshot_hash)
        finding = next((f for f in report["findings"] if f["reference_id"] == body.reference_id), None)
        if report["snapshot_hash"] != body.snapshot_hash:
            raise HTTPException(412, "snapshot is stale")
        if finding is None:
            raise HTTPException(409, "stale or unknown finding")
        if finding.get("finding_kind") == "legal":
            if s.current_draft_version(bearer, case_id) != brief_id:
                raise HTTPException(412, "legal finding belongs to a superseded draft")
            if body.decision == "CONFIRMED_SUPPORTED":
                raise HTTPException(409, "legal findings do not authorize a support certification")
        if body.decision == "CONFIRMED_SUPPORTED" and finding["technical_check"] != "checked":
            raise HTTPException(409, "resolve identity and pinpoint before confirming support")
        required = {r["region_id"] for r in finding.get("visual_assessment", {}).get("regions", [])}
        if set(body.reviewed_region_ids) != required:
            raise HTTPException(409, "inspect and explicitly confirm every selected visual region")
        payload = body.model_dump(mode="json")
        return s.rpc(bearer, case_id, "review", payload)

    @router.get(base + "/export")
    def export(
        case_id: str,
        brief_id: str,
        format: Literal["json", "markdown", "docx"] = "json",
        snapshot_hash: str | None = None,
        authorization: str | None = Header(default=None),
    ) -> Response:
        s, bearer = active(authorization)
        meter = _dev_load_meter()
        meter("EXPORT_REPORT_READ")
        report, original = read_dossier_report(s, bearer, case_id, brief_id, snapshot_hash, decisions=True)
        meter("EXPORT_REPORT_BOUND")
        gate = getattr(s, "rights_gate", None)
        if gate is not None:
            meter("EXPORT_RIGHTS_READ")
            gate.require_bundle(
                bearer=bearer, case_id=case_id,
                sources=report.get("sources", []), action=Action.EXPORT,
            )
            meter("EXPORT_RIGHTS_BOUND")
        from apps.api.dossier_export_release import require_citation_export

        meter("EXPORT_CITATION_CHECK")
        require_citation_export(s, case_id, report.get("legal_check"))
        meter("EXPORT_CITATION_DONE")
        headers = {"X-CaseProof-Snapshot": report["snapshot_hash"], "Cache-Control": "no-store"}
        if format == "docx":
            try:
                data = annotated_docx(original, report)
            except ValueError:
                raise HTTPException(422, "draft cannot be annotated") from None
            meter("EXPORT_RENDERED")
            return Response(
                data,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={
                    **headers,
                    "X-CaseProof-Export-SHA256": hashlib.sha256(data).hexdigest(),
                    "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": "attachment; filename=caseproof-annotated.docx",
                },
            )
        content = render_dossier_export(report, format)
        meter("EXPORT_RENDERED")
        headers.update(
            {
                "X-CaseProof-Export-SHA256": hashlib.sha256(content.encode()).hexdigest(),
                "X-Content-Type-Options": "nosniff",
            }
        )
        return Response(
            content,
            media_type=("text/markdown" if format == "markdown" else "application/json"),
            headers=headers,
        )

    def frozen_regions(
        s: DossierStore, bearer: str, case: str, brief: str, snapshot: str
    ) -> list[dict[str, Any]]:
        # The guarded read RPC checks current membership/grants, retention,
        # bundle and inventory freshness in one transaction. A frozen PNG does
        # not require re-downloading/re-parsing every original on every request.
        report = s.frozen_report(bearer, case, brief, snapshot)
        return [
            r
            for page in report.get("visual_pages", {}).values()
            for r in [*page.get("regions", []), *([page["page_context"]] if page.get("page_context") else [])]
        ]

    @router.post(base + "/snapshots/{snapshot_hash}/crops")
    def visual_crop_batch(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        body: CropBatchBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        s, bearer = active(authorization)
        if len(set(body.region_ids)) != len(body.region_ids) or any(
            len(r) != 64 or any(c not in "0123456789abcdef" for c in r) for r in body.region_ids
        ):
            raise HTTPException(422, "bounded unique crop identities required")
        regions = frozen_regions(s, bearer, case_id, brief_id, snapshot_hash)
        crops = []
        for identity in body.region_ids:
            selected = [r for r in regions if r["region_id"] == identity]
            if len(selected) != 1:
                raise HTTPException(404, "visual region unavailable")
            region = selected[0]
            if "crop_base64" not in region or region.get("crop_omitted_for_snapshot_budget") is True:
                raise HTTPException(422, "visual crop omitted for snapshot budget; inspect original PDF")
            png = base64.b64decode(region["crop_base64"], validate=True)
            if hashlib.sha256(png).hexdigest() != region["crop_sha256"]:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            crops.append(
                {k: region[k] for k in ("region_id", "crop_sha256", "original_sha256", "crop_base64")}
            )
        return {
            "snapshot_hash": snapshot_hash,
            "crops": crops,
            "source_availability": "verified_at_snapshot_creation",
        }

    @router.get(base + "/snapshots/{snapshot_hash}/regions/{region_id}/crop")
    def visual_crop(
        case_id: str,
        brief_id: str,
        snapshot_hash: str,
        region_id: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        s, bearer = active(authorization)
        matches = [
            r
            for r in frozen_regions(s, bearer, case_id, brief_id, snapshot_hash)
            if r["region_id"] == region_id
        ]
        if len(matches) != 1:
            raise HTTPException(404, "visual region unavailable")
        region = matches[0]
        if "crop_base64" not in region or region.get("crop_omitted_for_snapshot_budget") is True:
            raise HTTPException(422, "visual crop omitted for snapshot budget; inspect original PDF")
        try:
            png = base64.b64decode(region["crop_base64"], validate=True)
        except (ValueError, KeyError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if hashlib.sha256(png).hexdigest() != region["crop_sha256"]:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return Response(
            png,
            media_type="image/png",
            headers={
                "Cache-Control": "no-store",
                "X-CaseProof-Crop-SHA256": region["crop_sha256"],
                "X-CaseProof-Original-SHA256": region["original_sha256"],
                "X-CaseProof-Snapshot": snapshot_hash,
                "X-CaseProof-Original-Availability": "verified_at_snapshot_creation",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get(base + "/sources/{version_id}/original")
    def original(
        case_id: str,
        brief_id: str,
        version_id: str,
        authorization: str | None = Header(default=None),
        snapshot_hash: str | None = None,
    ) -> Response:
        s, bearer = active(authorization)
        if snapshot_hash is not None:
            if len(snapshot_hash) != 64 or any(c not in "0123456789abcdef" for c in snapshot_hash):
                raise HTTPException(422, "invalid snapshot identity")
            report, files = s.reopen_originals(bearer, case_id, brief_id, snapshot_hash)
            matches = [row for row in report.get("sources", []) if row.get("version_id") == version_id]
            if len(matches) != 1:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            source = matches[0]
            raw = files.get(version_id)
            if (
                not isinstance(raw, bytes)
                or len(raw) != source.get("byte_length")
                or hashlib.sha256(raw).hexdigest() != source.get("sha256")
            ):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            return Response(
                raw,
                media_type="application/octet-stream",
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": "attachment; filename=caseproof-original",
                    "X-CaseProof-Snapshot": snapshot_hash,
                    "X-CaseProof-Original-SHA256": source["sha256"],
                },
            )
        source, raw = s.source_original(bearer, case_id, brief_id, version_id)
        return Response(
            raw,
            media_type="application/octet-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": "attachment; filename=caseproof-original",
                "X-CaseProof-Original-SHA256": source["sha256"],
            },
        )

    @router.get(base + "/sources/{version_id}/pages/{page_number}")
    def page(
        case_id: str,
        brief_id: str,
        version_id: str,
        page_number: int,
        authorization: str | None = Header(default=None),
    ) -> Response:
        s, bearer = active(authorization)
        source, raw = s.source_original(bearer, case_id, brief_id, version_id)
        gate = getattr(s, "rights_gate", None)
        if gate is not None:
            gate.require(
                bearer=bearer, case_id=case_id,
                document_id=source["document_id"], version_id=version_id,
                action=Action.PROCESS,
            )
        if source.get("media_type") not in (None, "application/pdf"):
            raise HTTPException(404, "source page unavailable")
        try:
            reader = PdfReader(io.BytesIO(raw))
            total_pages = len(reader.pages)
        except Exception:
            raise HTTPException(404, "source page unavailable") from None
        if not 1 <= page_number <= total_pages:
            raise HTTPException(404, "source page unavailable")
        writer = PdfWriter()
        writer.add_page(reader.pages[page_number - 1])
        out = io.BytesIO()
        writer.write(out)
        return Response(
            out.getvalue(),
            media_type="application/pdf",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-CaseProof-Original-SHA256": source["sha256"],
                "X-CaseProof-PDF-Page": str(page_number),
            },
        )

    from apps.api.docx_editor_api import create_document_editor_router
    from apps.api.dossier_export_release import create_release_router

    router.include_router(create_release_router(store))
    router.include_router(create_document_editor_router(store))
    from apps.api.dossier_edition_choice import create_edition_choice_router

    router.include_router(create_edition_choice_router(store))
    return router
