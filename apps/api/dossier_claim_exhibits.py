"""Bounded adapter from verified PDF originals to advisory exhibit passages."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from application.extraction.contracts import ExtractionError
from application.litigation.claim_evidence_binding import ClaimEvidenceBinding, bind_claim_evidence
from application.litigation.claim_exhibit_candidates import (
    MAX_PAGES,
    ExhibitPage,
    ExhibitSearch,
    PassageLead,
    search_exhibit_passages,
)
from apps.api.signed_document_parse import parse_verified_original

MAX_EXHIBITS = 8
MAX_EXHIBIT_BYTES = 16_000_000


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


def resolve_verified_exhibit_binding(
    *, snapshot: str, draft_sha256: str, claim_id: str, claim_text: str,
    source: Mapping[str, Any], raw: bytes, selection: PassageLead,
) -> ClaimEvidenceBinding:
    """Reconstruct an advisory selection from signed scope and original bytes.

    The caller must pass the exact claim and source resolved from the signed
    dossier. The result is not a decision, proof of human inspection, or a
    substitute for the atomic currentness and permission check on write.
    """
    try:
        pages, _ = _verified_pages(source, raw)
    except ExtractionError as exc:
        raise ValueError("exhibit text is unavailable") from exc
    page = next((p for p in pages if p.version_id == selection.version_id
                 and p.pdf_page == selection.pdf_page), None)
    if page is None or selection not in search_exhibit_passages(claim_text, (page,)).leads:
        raise ValueError("selected exhibit passage is unavailable for this claim")
    return bind_claim_evidence(
        snapshot=snapshot, draft_sha256=draft_sha256, claim_id=claim_id, candidate=selection, current=page,
    )


def search_verified_exhibits(
    claim: str,
    sources: Sequence[Mapping[str, Any]],
    originals: Mapping[str, bytes],
) -> ExhibitSearch:
    # Avoid PDF extraction altogether for a claim that cannot be searched by this method.
    preliminary = search_exhibit_passages(claim, ())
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
    return search_exhibit_passages(claim, pages, scope_partial=partial or len(exhibits) > MAX_EXHIBITS)
