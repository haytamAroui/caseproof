"""Token-boundary-free matching of a quotation against a page's own text.

The same page is read twice: the visual gate normalises the page text before it
looks for the quotation, and the literal assessment used to search the raw string.
Any character the normalisation folds, but a raw search does not, then produced two
answers for one fact: regions selected as agreeing while the literal was reported
missing. This module applies the visual gate's own normalisation, so both
computations see the same characters, and it folds token boundaries as well: a
non-breaking space, a line break or a space before a colon can appear on one side
only. Every letter, digit and separator must still match exactly, in order.
"""
from __future__ import annotations

from application.litigation.representation_normalization import normalize_region

_TOKEN_BOUNDARY_PUNCTUATION = ".,;:!?…·»”’)]}"


def token_free(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Fold token boundaries away, keeping each character's half-open raw range."""
    folded = normalize_region(text, limit=max(1, len(text)))
    characters, origin = folded.text, folded.raw_ranges
    kept: list[str] = []
    kept_origin: list[tuple[int, int]] = []
    index = 0
    while index < len(characters):
        character = characters[index]
        if character == " ":
            end = index
            while end < len(characters) and characters[end] == " ":
                end += 1
            previous = kept[-1] if kept else ""
            following = characters[end] if end < len(characters) else ""
            if (kept and previous not in _TOKEN_BOUNDARY_PUNCTUATION
                    and following not in _TOKEN_BOUNDARY_PUNCTUATION):
                kept.append(" ")
                kept_origin.append(origin[index])
            index = end
            continue
        kept.append(character)
        kept_origin.append(origin[index])
        index += 1
    return "".join(kept), kept_origin


def quote_occurrences(text: str, quote: str) -> list[tuple[int, int]]:
    """Every span of text quoting the same characters, ignoring token boundaries."""
    haystack, origin = token_free(text)
    needle, _ = token_free(quote)
    if not needle:
        return []
    found: list[tuple[int, int]] = []
    at = haystack.find(needle)
    while at >= 0:
        end = at + len(needle)
        # One raw cluster may normalize to several characters (e.g. a ligature).
        # Never report exact evidence for only part of that raw cluster.
        starts_at_cluster = at == 0 or origin[at - 1] != origin[at]
        ends_at_cluster = end == len(origin) or origin[end - 1] != origin[end]
        if starts_at_cluster and ends_at_cluster:
            found.append((origin[at][0], origin[end - 1][1]))
        at = haystack.find(needle, at + 1)
    return found
