"""Bounded exact-text comparison; no semantic omission finding or review transfer."""
from __future__ import annotations

import re
from collections import Counter
from typing import TypedDict

_LIMIT = 12
_PREVIEW = 240
# Identify explicit request-like wording without allocating any legal role or
# treating changed wording as proof that a request was withdrawn.
_REQUEST = re.compile(
    r"^(?:\d{1,3}[.)]\s+)?(?:"
    r"(?:(?:\u00e0 titre (?:principal|subsidiaire)|subsidiairement),?\s+)?"
    r"(?:le demandeur|la demanderesse|la partie demanderesse)\s+(?:demande|sollicite|requiert)\s+"
    r"|(?:(?:primair|subsidiair),?\s+)?(?:verzoekt|vordert)\s+"
    r"(?:de eiser(?:es)?|de eisende partij)\s+"
    r"|(?:de eiser(?:es)?|de eisende partij)\s+(?:(?:primair|subsidiair)\s+)?(?:verzoekt|vordert)\s+"
    r")",
    re.IGNORECASE,
)


class WordingExcerpt(TypedDict):
    ordinal: int
    preview: str
    clipped: bool


class WordingGroup(TypedDict):
    count: int
    items: list[WordingExcerpt]


def _looks_like_request(text: str) -> bool:
    trimmed = text.lstrip()
    match = _REQUEST.match(trimmed)
    if not match:
        return False
    tail = trimmed[match.end():].strip()
    return bool(tail) and not re.match(r"(?:niet|nooit|pas|jamais)\b", tail, re.IGNORECASE)


def _unmatched(
    before: tuple[str, ...], after: tuple[str, ...], *, requests_only: bool = False,
) -> WordingGroup:
    """Match exact text across positions, including repeated occurrence counts."""
    remaining = Counter(text for text in after if text.strip())
    count = 0
    items: list[WordingExcerpt] = []
    for ordinal, text in enumerate(before, 1):
        if not text.strip():
            continue
        if remaining[text]:
            remaining[text] -= 1
            continue
        if requests_only and not _looks_like_request(text):
            continue
        count += 1
        if len(items) < _LIMIT:
            items.append({"ordinal": ordinal, "preview": text[:_PREVIEW], "clipped": len(text) > _PREVIEW})
    return {"count": count, "items": items}


def compare_paragraphs(
    previous: tuple[str, ...], current: tuple[str, ...],
) -> dict[str, WordingGroup]:
    """Do not label changed wording as deleted or infer intentional omission."""
    return {"previous_unmatched": _unmatched(previous, current),
            "current_unmatched": _unmatched(current, previous),
            "previous_request_wording_to_review": _unmatched(previous, current, requests_only=True)}
