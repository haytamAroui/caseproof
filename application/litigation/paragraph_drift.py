"""Bounded exact-text comparison; no semantic omission finding or review transfer."""
from __future__ import annotations

from collections import Counter
from typing import TypedDict

_LIMIT = 12
_PREVIEW = 240


class WordingExcerpt(TypedDict):
    ordinal: int
    preview: str
    clipped: bool


class WordingGroup(TypedDict):
    count: int
    items: list[WordingExcerpt]


def _unmatched(before: tuple[str, ...], after: tuple[str, ...]) -> WordingGroup:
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
        count += 1
        if len(items) < _LIMIT:
            items.append({"ordinal": ordinal, "preview": text[:_PREVIEW], "clipped": len(text) > _PREVIEW})
    return {"count": count, "items": items}


def compare_paragraphs(
    previous: tuple[str, ...], current: tuple[str, ...],
) -> dict[str, WordingGroup]:
    """Do not label changed wording as deleted or infer intentional omission."""
    return {"previous_unmatched": _unmatched(previous, current),
            "current_unmatched": _unmatched(current, previous)}
