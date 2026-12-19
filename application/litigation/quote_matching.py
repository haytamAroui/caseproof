"""Token-boundary-free matching of a quotation against a page's own text.

A reviewer retyping a quotation in Word, and a source's own text extraction, do not
agree on spacing: a non-breaking space, a line break or a space before a colon can
appear on one side only. Those are token boundaries, not content. The characters,
their order and every letter, digit and separator must still match exactly, so a
changed word or number never matches here.
"""
from __future__ import annotations

_TOKEN_BOUNDARY_PUNCTUATION = ".,;:!?…·»”’)]}"


def token_free(text: str) -> tuple[str, list[int]]:
    """Fold token boundaries away and keep each kept character's original index."""
    kept: list[str] = []
    origin: list[int] = []
    index = 0
    while index < len(text):
        character = text[index]
        if character.isspace():
            end = index
            while end < len(text) and text[end].isspace():
                end += 1
            previous = kept[-1] if kept else ""
            following = text[end] if end < len(text) else ""
            if (kept and previous not in _TOKEN_BOUNDARY_PUNCTUATION
                    and following not in _TOKEN_BOUNDARY_PUNCTUATION):
                kept.append(" ")
                origin.append(index)
            index = end
            continue
        kept.append(character)
        origin.append(index)
        index += 1
    return "".join(kept), origin


def quote_occurrences(text: str, quote: str) -> list[tuple[int, int]]:
    """Every span of text quoting the same characters, ignoring token boundaries."""
    haystack, origin = token_free(text)
    needle, _ = token_free(quote)
    if not needle:
        return []
    found: list[tuple[int, int]] = []
    at = haystack.find(needle)
    while at >= 0:
        found.append((origin[at], origin[at + len(needle) - 1] + 1))
        at = haystack.find(needle, at + 1)
    return found
