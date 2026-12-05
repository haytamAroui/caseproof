"""Conservative extraction of explicit Belgian exhibit references from text regions.

Discovery only: no claim that an exhibit exists, matches, or supports a proposition.
Offsets refer to the supplied Unicode string, not original PDF byte positions.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

_REFERENCE = re.compile(
    r"(?<![\w])(?P<label>stuk(?:ken)?|pi[eè]ce(?:s)?)"
    r"\s*(?:n[°ºo.]?\s*)?(?P<number>[0-9]{1,4})"
    r"(?P<suffix>\s*(?:bis|ter))?(?![0-9])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExhibitReference:
    label: str
    number: str
    raw: str
    start: int
    end: int
    region: str


def detect_exhibit_references(text: str, *, region: str) -> tuple[ExhibitReference, ...]:
    """Return explicit references with resolvable text offsets; never infer ranges."""
    if not region.strip():
        raise ValueError("region must identify the source representation")
    found: list[ExhibitReference] = []
    for match in _REFERENCE.finditer(text):
        number = match.group("number") + (match.group("suffix") or "").strip().lower()
        found.append(
            ExhibitReference(
                label=match.group("label").lower(),
                number=number,
                raw=match.group(0),
                start=match.start(),
                end=match.end(),
                region=region,
            )
        )
    return tuple(found)


_UNSUPPORTED_EXHIBIT = re.compile(
    r"(?<![\w])(?P<label>(?i:exhibits?))\s+(?P<number>[A-Z](?:[-.]?\d{1,4})?|\d{1,4})(?![\w])",
)


def detect_unsupported_references(text: str, *, region: str) -> tuple[ExhibitReference, ...]:
    """Surface explicit English labels without granting Belgian inventory identity."""
    if not region.strip():
        raise ValueError("region must identify the source representation")
    return tuple(ExhibitReference(label='exhibit', number=match['number'].upper(),
                                 raw=match.group(0), start=match.start(), end=match.end(), region=region)
                 for match in _UNSUPPORTED_EXHIBIT.finditer(text))


# Reconciliation warning only: never assign the trailing numbers an exhibit
# identity. Require a plural label; "stuk 5, p. 6" is an ordinary pinpoint.
_GROUP_TAIL = re.compile(
    r"[ \t]*(?:[,;\u2013\u2014-]|\u00e0\b|au\b|et\b|tot(?:[ \t]+en[ \t]+met)?\b|en\b|t/m\b)"
    r"[ \t]*[0-9]{1,4}(?:[ \t]*(?:bis|ter)\b)?(?![\w]|[./][0-9])",
    re.IGNORECASE,
)
MAX_GROUP_PREVIEW_CHARS = 240


def iter_grouped_exhibit_candidates(text: str) -> Iterator[tuple[int, int, bool]]:
    """Yield bounded, verbatim preview spans of possible grouped references."""
    for match in _REFERENCE.finditer(text):
        if not match.group("label").lower().endswith(("s", "ken")):
            continue
        start, end = match.span()
        limit = start + MAX_GROUP_PREVIEW_CHARS
        clipped = False
        while tail := _GROUP_TAIL.match(text, end):
            if tail.end() > limit:
                clipped = True
                break
            end = tail.end()
        if end > match.end() or clipped:
            yield start, min(end, limit), clipped
