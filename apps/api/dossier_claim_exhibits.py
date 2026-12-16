"""Bounded adapter from verified PDF originals to advisory exhibit passages."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from application.capacity_envelope import MAX_PDF_PAGES
from application.extraction.contracts import ExtractionError
from application.litigation.claim_evidence_binding import ClaimEvidenceBinding, bind_claim_evidence
from application.litigation.claim_exhibit_candidates import (
    MAX_PAGE_CHARS,
    MAX_PAGES,
    ExhibitPage,
    ExhibitSearch,
    PassageLead,
    search_exhibit_passages,
)
from apps.api.signed_document_parse import parse_verified_original

MAX_EXHIBITS = 8
MAX_EXHIBIT_BYTES = 16_000_000


class ClaimExhibitPreviewBody(BaseModel):
    """Only coordinates from a displayed lead; no client-supplied source text."""

    model_config = ConfigDict(extra="forbid", strict=True)
    snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    version_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    pdf_page: int = Field(ge=1, le=MAX_PDF_PAGES)
    page_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    start: int = Field(ge=0, lt=MAX_PAGE_CHARS)
    end: int = Field(gt=0, le=MAX_PAGE_CHARS)

    claim_phrase: tuple[int, int] | None = None

    @model_validator(mode="before")
    @classmethod
    def parse_phrase(cls, data: Any) -> Any:
        # JSON arrays become tuples; strict validation still checks each integer.
        if isinstance(data, dict) and isinstance(data.get("claim_phrase"), list):
            return {**data, "claim_phrase": tuple(data["claim_phrase"])}
        return data

    @model_validator(mode="after")
    def valid_span(self) -> ClaimExhibitPreviewBody:
        if not 0 < self.end - self.start <= 600:
            raise ValueError("invalid passage span")
        return self


def _verified_pages(row: Mapping[str, Any], raw: bytes) -> tuple[list[ExhibitPage], bool]:
    if row.get("role") != "exhibit" or row.get("media_type") != "application/pdf":
        raise ValueError("PDF exhibit required")
    version, digest = row["version_id"], row["sha256"]
    if not raw or len(raw) > MAX_EXHIBIT_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("exhibit bytes changed or are unavailable")
    text, manifest = parse_verified_original(
        document_id=row["document_id"], version_id=version, data=raw,
        media_type="application/pdf",
    )
    blocks: dict[int, list[str]] = {}
    for block in manifest["blocks"]:
        blocks.setdefault(block["page_index"] + 1, []).append(text[block["start"]:block["end"]])
    pages = []
    for page in manifest["pages"][:MAX_PAGES]:
        number = page["pdf_page"]
        layer = "\n\n".join(blocks.get(number, ())) if page["status"] == "text_extracted" else None
        pages.append(ExhibitPage(version, digest, number, layer))
    return pages, not manifest["complete"] or len(manifest["pages"]) > MAX_PAGES


def preview_verified_exhibit_selection(
    *, selection: ClaimExhibitPreviewBody, draft_sha256: str, claim_id: str, claim_text: str,
    source: Mapping[str, Any], raw: bytes,
) -> tuple[ClaimEvidenceBinding, PassageLead]:
    """Reconstruct a selected passage without trusting a client excerpt.

    The caller resolves the claim and source from an authorized frozen dossier.
    This is not a decision, proof of inspection, or a transactional write check.
    """
    try:
        pages, _ = _verified_pages(source, raw)
    except ExtractionError as exc:
        raise ValueError("exhibit text is unavailable") from exc
    page = next((p for p in pages if p.version_id == selection.version_id
                 and p.pdf_page == selection.pdf_page), None)
    if page is not None:
        for lead in search_exhibit_passages(claim_text, (page,), phrase_span=selection.claim_phrase).leads:
            if (lead.page_text_sha256, lead.start, lead.end) == (
                selection.page_text_sha256, selection.start, selection.end,
            ):
                return bind_claim_evidence(
                    snapshot=selection.snapshot_hash, draft_sha256=draft_sha256, claim_id=claim_id,
                    candidate=lead, current=page,
                ), lead
    raise ValueError("selected exhibit passage is unavailable for this claim")


def search_verified_exhibits(
    claim: str,
    sources: Sequence[Mapping[str, Any]],
    originals: Mapping[str, bytes],
    *, phrase_span: tuple[int, int] | None = None,
) -> ExhibitSearch:
    # Avoid PDF extraction altogether for a claim that cannot be searched by this method.
    preliminary = search_exhibit_passages(claim, (), phrase_span=phrase_span)
    if preliminary.status == "needs_search_identifier":
        return preliminary
    pages: list[ExhibitPage] = []
    scanned_bytes = 0
    partial = False
    exhibits = [row for row in sources if row.get("role") == "exhibit"]
    for row in exhibits[:MAX_EXHIBITS]:
        if len(pages) >= MAX_PAGES:
            partial = True
            break
        if row.get("media_type") != "application/pdf":
            partial = True
            continue
        raw = originals.get(row["version_id"])
        if raw is None or scanned_bytes + len(raw) > MAX_EXHIBIT_BYTES:
            partial = True
            continue
        scanned_bytes += len(raw)
        try:
            extracted, incomplete = _verified_pages(row, raw)
        except (ExtractionError, ValueError):
            partial = True
            continue
        room = MAX_PAGES - len(pages)
        partial = partial or incomplete or len(extracted) > room
        pages.extend(extracted[:room])
    return search_exhibit_passages(
        claim, pages, scope_partial=partial or len(exhibits) > MAX_EXHIBITS, phrase_span=phrase_span,
    )
