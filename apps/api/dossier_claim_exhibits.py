"""Bounded adapter from verified PDF originals to advisory exhibit passages."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from application.extraction.contracts import ExtractionError
from application.litigation.claim_exhibit_candidates import (
    MAX_PAGES,
    ExhibitPage,
    ExhibitSearch,
    search_exhibit_passages,
)
from apps.api.signed_document_parse import parse_verified_original

MAX_EXHIBITS = 8
MAX_EXHIBIT_BYTES = 16_000_000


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
        version, digest = row["version_id"], row["sha256"]
        raw = originals.get(version)
        if raw is None or scanned_bytes + len(raw) > MAX_EXHIBIT_BYTES:
            partial = True
            continue
        scanned_bytes += len(raw)
        if hashlib.sha256(raw).hexdigest() != digest:
            partial = True
            continue
        try:
            text, manifest = parse_verified_original(
                document_id=row["document_id"], version_id=version, data=raw,
                media_type="application/pdf",
            )
        except ExtractionError:
            partial = True
            continue
        if not manifest["complete"]:
            partial = True
        blocks: dict[int, list[str]] = {}
        for block in manifest["blocks"]:
            blocks.setdefault(block["page_index"] + 1, []).append(text[block["start"]:block["end"]])
        for page in manifest["pages"]:
            if len(pages) >= MAX_PAGES:
                partial = True
                break
            number = page["pdf_page"]
            layer = "\n\n".join(blocks.get(number, ())) if page["status"] == "text_extracted" else None
            pages.append(ExhibitPage(version, digest, number, layer))
    return search_exhibit_passages(claim, pages, scope_partial=partial or len(exhibits) > MAX_EXHIBITS)
