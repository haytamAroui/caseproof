"""Verified exhibit-page Decision-1 review port (strict fail-closed, non-authoritative).

Extends Decision-1 targeted review to factual claims tied to verified PDF exhibit
pages using the exact same double-anchor contract (``run_legal_review``). Unreadable
scans, unmapped pages, OCR uncertainty, representation conflicts, and missing sources
abstain cleanly without calling any provider.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_pipeline import (
    BeforeCall,
    Payload,
    ProviderCall,
    run_legal_review,
)
from application.litigation.legal_model_review import MAX_DRAFT_CONTEXT, LegalReviewInput
from application.litigation.luna_multipass_orchestrator import combine_tier1_and_ai_advisory

MAX_EXHIBIT_PASSAGE_CHARS = 1_800
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")

_UNRELIABLE_STATES: frozenset[str] = frozenset(
    {
        "ocr_unreliable",
        "unreliable_ocr_scan",
        "representation_conflict",
        "scan_without_independent_text_layer",
    }
)


class ExhibitSourceUnavailable(ValueError):
    """Raised when an exhibit page cannot safely feed Decision-1."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ExhibitClaimReviewInput:
    case_id: str
    brief_id: str
    snapshot_hash: str
    queue_item_id: str
    exhibit_reference_id: str
    version_id: str
    exhibit_filename: str
    pdf_page: int
    draft_context: str
    exhibit_page_text: str
    exhibit_source_sha256: str
    exhibit_page_text_sha256: str
    destination: str
    tier1_finding: Mapping[str, Any]
    source_text_origin: str = "native_text_layer"

    def to_legal_review_input(self) -> LegalReviewInput:
        """Bind exhibit page text into the shared double-anchor Decision-1 input."""
        return LegalReviewInput(
            case_id=self.case_id,
            brief_id=self.brief_id,
            snapshot_hash=self.snapshot_hash,
            reference_id=self.queue_item_id,
            draft_context=self.draft_context,
            article_text=self.exhibit_page_text,
            article_text_sha256=self.exhibit_page_text_sha256,
            corpus_pack_sha256=self.exhibit_source_sha256,
            destination=self.destination,
        )


def prepare_exhibit_claim_review_input(
    *,
    report: Mapping[str, Any],
    queue_item_id: str,
    exhibit_reference_id: str,
    draft_context: str,
    exhibit_page_text: str,
    expected_page_text_sha256: str,
    bearer: str,
    release: ContentRelease,
    destination: str,
    now: datetime,
) -> ExhibitClaimReviewInput:
    """Validate frozen exhibit provenance and fail closed on scans/unmapped/conflicts."""
    case = report.get("case_id")
    brief = report.get("brief_id")
    snapshot = report.get("snapshot_hash")
    if not isinstance(case, str) or not isinstance(brief, str) or not isinstance(snapshot, str):
        raise ExhibitSourceUnavailable("frozen_report_scope_required")
    if not release.permits(
        bearer=bearer,
        case_id=case,
        brief_id=brief,
        snapshot_hash=snapshot,
        destination=destination,
        now=now,
        reference_id=release.reference_id,
    ):
        raise ExhibitSourceUnavailable("model_destination_release_not_authorized")
    if release.reference_id not in (None, queue_item_id, exhibit_reference_id):
        raise ExhibitSourceUnavailable("model_destination_release_not_authorized")

    if not isinstance(draft_context, str) or not 1 <= len(draft_context.strip()) <= MAX_DRAFT_CONTEXT:
        raise ExhibitSourceUnavailable("draft_context_out_of_bounds")
    if len(draft_context) > MAX_DRAFT_CONTEXT:
        raise ExhibitSourceUnavailable("draft_context_out_of_bounds")

    findings = report.get("findings")
    if not isinstance(findings, list):
        raise ExhibitSourceUnavailable("missing_frozen_findings")
    matching = [
        f
        for f in findings
        if isinstance(f, Mapping)
        and f.get("finding_kind") != "legal"
        and f.get("reference_id") == exhibit_reference_id
    ]
    if len(matching) != 1:
        raise ExhibitSourceUnavailable("exhibit_reference_not_found")
    finding = matching[0]

    if finding.get("identity") != "resolved":
        raise ExhibitSourceUnavailable("exhibit_identity_unresolved")

    fidelity = str(finding.get("fidelity") or "not_assessed")
    visual = finding.get("visual_assessment")
    visual_state = str(visual.get("state") or "") if isinstance(visual, Mapping) else ""
    visual_reason = str(visual.get("reason") or "") if isinstance(visual, Mapping) else ""

    if (
        fidelity in _UNRELIABLE_STATES
        or visual_state in _UNRELIABLE_STATES
        or visual_reason in _UNRELIABLE_STATES
    ):
        raise ExhibitSourceUnavailable("unreliable_ocr_or_visual_conflict")

    source_text_origin = str(finding.get("source_text_origin") or "native_text_layer")
    if source_text_origin not in {"native_text_layer", "reliable_ocr_scan"}:
        raise ExhibitSourceUnavailable("unreliable_ocr_or_visual_conflict")
    if source_text_origin == "reliable_ocr_scan":
        ocr_quality = finding.get("ocr_quality")
        if (
            not isinstance(ocr_quality, Mapping)
            or ocr_quality.get("basis") != "reliable_ocr_scan"
            or ocr_quality.get("eligible_for_decision1") is not True
        ):
            raise ExhibitSourceUnavailable("unreliable_ocr_or_visual_conflict")

    if finding.get("page_mapping") != "mapped":
        raise ExhibitSourceUnavailable("exhibit_page_unmapped")
    pdf_page = finding.get("pdf_page")
    if type(pdf_page) is not int or pdf_page < 1:
        raise ExhibitSourceUnavailable("exhibit_page_unmapped")

    if finding.get("source_text_context_partial") is True:
        raise ExhibitSourceUnavailable("exhibit_context_partial")

    version_id = finding.get("version_id")
    source_sha = finding.get("source_sha256")
    if (
        not isinstance(version_id, str)
        or not version_id
        or not isinstance(source_sha, str)
        or _HEX_SHA256.fullmatch(source_sha) is None
    ):
        raise ExhibitSourceUnavailable("exhibit_source_unpinned")

    sources = report.get("sources")
    source_rows = (
        [
            s
            for s in sources
            if isinstance(s, Mapping)
            and s.get("role") == "exhibit"
            and s.get("version_id") == version_id
        ]
        if isinstance(sources, list)
        else []
    )
    if len(source_rows) != 1:
        raise ExhibitSourceUnavailable("exhibit_source_missing")
    source_row = source_rows[0]
    if source_row.get("sha256") != source_sha or source_row.get("readback") == "integrity_mismatch":
        raise ExhibitSourceUnavailable("exhibit_source_integrity_mismatch")
    filename = source_row.get("filename")
    if not isinstance(filename, str) or not filename.strip():
        raise ExhibitSourceUnavailable("exhibit_filename_missing")

    if (
        not isinstance(exhibit_page_text, str)
        or not exhibit_page_text.strip()
        or len(exhibit_page_text) > MAX_EXHIBIT_PASSAGE_CHARS
    ):
        raise ExhibitSourceUnavailable("exhibit_page_text_unavailable")
    actual_page_sha = hashlib.sha256(exhibit_page_text.encode("utf-8")).hexdigest()
    if actual_page_sha != expected_page_text_sha256:
        raise ExhibitSourceUnavailable("exhibit_page_text_hash_mismatch")

    return ExhibitClaimReviewInput(
        case_id=case,
        brief_id=brief,
        snapshot_hash=snapshot,
        queue_item_id=queue_item_id,
        exhibit_reference_id=exhibit_reference_id,
        version_id=version_id,
        exhibit_filename=filename,
        pdf_page=pdf_page,
        draft_context=draft_context,
        exhibit_page_text=exhibit_page_text,
        exhibit_source_sha256=source_sha,
        exhibit_page_text_sha256=actual_page_sha,
        destination=destination,
        tier1_finding=finding,
        source_text_origin=source_text_origin,
    )


def run_exhibit_claim_decision1(
    *,
    report: Mapping[str, Any],
    queue_item_id: str,
    exhibit_reference_id: str,
    draft_context: str,
    exhibit_page_text: str,
    expected_page_text_sha256: str,
    bearer: str,
    release: ContentRelease,
    destination: str,
    now: datetime,
    extract: ProviderCall,
    decide: ProviderCall,
    before_call: BeforeCall | None = None,
) -> Payload:
    """Run Decision-1 on one verified exhibit page with strict fail-closed abstention."""
    try:
        prepared = prepare_exhibit_claim_review_input(
            report=report,
            queue_item_id=queue_item_id,
            exhibit_reference_id=exhibit_reference_id,
            draft_context=draft_context,
            exhibit_page_text=exhibit_page_text,
            expected_page_text_sha256=expected_page_text_sha256,
            bearer=bearer,
            release=release,
            destination=destination,
            now=now,
        )
    except ExhibitSourceUnavailable as exc:
        return {
            "schema": "caseproof-exhibit-decision1-advisory-v1",
            "source_kind": "verified_exhibit_page",
            "queue_item_id": queue_item_id,
            "exhibit_reference_id": exhibit_reference_id,
            "state": "not_evaluated",
            "reason": exc.reason,
            "ui_status": "insufficient_source",
            "tier1_override_permitted": False,
            "legal_support_verified": False,
            "release_authorized": False,
        }

    decision_result = run_legal_review(
        prepared.to_legal_review_input(),
        extract=extract,
        decide=decide,
        before_call=before_call,
    )
    tier1_projection = combine_tier1_and_ai_advisory(
        tier1_finding=prepared.tier1_finding,
        ai_advisory_response=decision_result,
    )
    return {
        "schema": "caseproof-exhibit-decision1-advisory-v1",
        "source_kind": "verified_exhibit_page",
        "queue_item_id": prepared.queue_item_id,
        "exhibit_reference_id": prepared.exhibit_reference_id,
        "version_id": prepared.version_id,
        "exhibit_filename": prepared.exhibit_filename,
        "pdf_page": prepared.pdf_page,
        "exhibit_source_sha256": prepared.exhibit_source_sha256,
        "exhibit_page_text_sha256": prepared.exhibit_page_text_sha256,
        "source_text_origin": prepared.source_text_origin,
        "ocr_requires_human_verification": prepared.source_text_origin == "reliable_ocr_scan",
        "tier1_projection": tier1_projection,
        "tier1_override_permitted": False,
        "legal_support_verified": False,
        "release_authorized": False,
        **decision_result,
    }
