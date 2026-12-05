"""Offline exhibit passage leads for a frozen dossier, never a support verdict."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

MAX_PAGES = 80
MAX_PAGE_CHARS = 32_000
MAX_HITS = 8

# Structured references such as CT-2026-041. Plain dates and amounts alone
# are deliberately insufficient: they often recur across unrelated exhibits.
_IDENTIFIER = re.compile(r"(?<![\w-])[A-Z]{2,12}-[0-9]{2,8}(?:-[0-9]{1,8})?(?![\w-])", re.ASCII | re.IGNORECASE)
_PASSAGE = re.compile(r"[^\n!?;]+?(?:[!?;]|\.(?=\s|$)|(?=\n|$))")
_SHA = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class ExhibitPage:
    version_id: str
    original_sha256: str
    pdf_page: int
    # None denotes an unavailable text layer, not a searched empty page.
    text: str | None


@dataclass(frozen=True, slots=True)
class PassageLead:
    version_id: str
    original_sha256: str
    pdf_page: int
    page_text_sha256: str
    start: int
    end: int
    excerpt: str


@dataclass(frozen=True, slots=True)
class ExhibitSearch:
    status: Literal["needs_search_identifier", "candidates", "none_found", "incomplete"]
    searched_pages: int
    skipped_pages: int
    partial: bool
    leads: tuple[PassageLead, ...] = ()


def _identifiers(text: str) -> frozenset[str]:
    return frozenset(m.group().upper() for m in _IDENTIFIER.finditer(text))


def search_exhibit_passages(
    claim: str, pages: Iterable[ExhibitPage], *, scope_partial: bool = False
) -> ExhibitSearch:
    """Find passages sharing all explicit identifiers, preserving exact source offsets.

    This is deliberately not free-text relevance, exhaustive retrieval,
    OCR or validation of who signed/received something. The caller must pass
    only authorized page text from validated frozen originals.
    """
    required = _identifiers(claim) if len(claim) <= 1200 else frozenset()
    if not required or len(required) > 4:
        return ExhibitSearch("needs_search_identifier", 0, 0, True)
    first_hits: dict[str, PassageLead] = {}
    repeat_hits: list[PassageLead] = []
    searched = skipped = 0
    partial = scope_partial
    seen: set[tuple[str, int]] = set()
    for index, page in enumerate(pages):
        if index == MAX_PAGES:
            partial = True
            break
        key = (page.version_id, page.pdf_page)
        if key in seen:
            raise ValueError("duplicate exhibit page")
        seen.add(key)
        if (
            not page.version_id
            or not _SHA.fullmatch(page.original_sha256)
            or type(page.pdf_page) is not int
            or page.pdf_page < 1
        ):
            raise ValueError("unbound exhibit page")
        layer = page.text
        if not layer or not layer.strip() or len(layer) > MAX_PAGE_CHARS:
            skipped += 1
            continue
        searched += 1
        page_hash = hashlib.sha256(layer.encode("utf-8")).hexdigest()
        for match in _PASSAGE.finditer(layer):
            raw = match.group()
            excerpt = raw.strip()
            if not excerpt or not required.issubset(_identifiers(excerpt)):
                continue
            if len(excerpt) > 600:
                partial = True
                continue
            start = match.start() + len(raw) - len(raw.lstrip())
            lead = PassageLead(
                page.version_id, page.original_sha256, page.pdf_page, page_hash,
                start, start + len(excerpt), excerpt,
            )
            # A frequently mentioned identifier is not stronger evidence. Give
            # each searched exhibit one result before using spare slots.
            if page.version_id not in first_hits and len(first_hits) < MAX_HITS:
                first_hits[page.version_id] = lead
            elif page.version_id in first_hits and len(repeat_hits) < MAX_HITS:
                repeat_hits.append(lead)
            else:
                partial = True
    available = [*first_hits.values(), *repeat_hits]
    leads = tuple(available[:MAX_HITS])
    partial = partial or len(available) > MAX_HITS
    partial = partial or skipped > 0
    if leads:
        return ExhibitSearch("candidates", searched, skipped, partial, leads)
    if partial or searched == 0:
        return ExhibitSearch("incomplete", searched, skipped, True)
    return ExhibitSearch("none_found", searched, skipped, False)
