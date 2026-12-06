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
_PASSAGE = re.compile(r"[^\n!?;]+?(?:[!?;]|(?<!\bnr)\.(?=\s|$)|(?=\n|$))", re.IGNORECASE)
_SHA = re.compile(r"[0-9a-f]{64}")
_QUOTED_TEXT = re.compile(r'\u00ab([^\u00ab\u00bb\r\n]+)\u00bb|\u201c([^\u201c\u201d\r\n]+)\u201d|"([^"\r\n]+)"')
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)

# Only an explicitly labeled document number, never a free-standing number.
# Retain the document kind and leading zeros, and do not coerce it to money,
# a date, an account number, or a reference to a different document.
_HSPACE = r"[ \t\u00a0\u202f]"
_NUMBER_MARKER = r"(?:n[°º]|numéro|numero|nr|nummer)"
_DOCUMENT_NUMBER: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        kind,
        re.compile(
            rf"(?<![\w-])(?:{label})(?:{_HSPACE}*:{_HSPACE}*|{_HSPACE}+)"
            rf"(?P<number>[0-9]{{5,12}})(?![\w/-]|[.,][0-9]|"
            rf"{_HSPACE}+(?:[0-9]|EUR\b)|{_HSPACE}*[€%])",
            re.IGNORECASE,
        ),
    )
    for kind, label in (
        ("invoice", rf"facture{_HSPACE}+{_NUMBER_MARKER}|factuur(?:nummer|{_HSPACE}+(?:nr\.?|nummer))"),
        (
            "order",
            rf"(?:bon{_HSPACE}+de{_HSPACE}+commande|commande){_HSPACE}+{_NUMBER_MARKER}"
            rf"|bestel(?:bon)?nummer|bestelling{_HSPACE}+(?:nr\.?|nummer)",
        ),
    )
)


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
    codes = {m.group().upper() for m in _IDENTIFIER.finditer(text)}
    numbers = {f"@{kind}:{match['number']}" for kind, pattern in _DOCUMENT_NUMBER for match in pattern.finditer(text)}
    return frozenset(codes | numbers)


def _search_quote(claim: str) -> str | None:
    quotes = list(_QUOTED_TEXT.finditer(claim))
    if len(quotes) != 1:
        return None
    hit = quotes[0]
    quote = next(group for group in hit.groups() if group is not None).strip()
    if not 24 <= len(quote) <= 200 or len(_WORD.findall(quote)) < 5:
        return None
    # One distinctive contiguous phrase, not numbers or multi-sentence prose.
    if re.search(r"[.!?;]", quote.rstrip(".!?;")):
        return None
    return quote


def _contains_quote(excerpt: str, quote: str) -> bool:
    # Search literal text (not a paraphrase); avoid a word-fragment hit.
    for match in re.finditer(re.escape(quote), excerpt):
        start, end = match.span()
        if (start == 0 or not (excerpt[start - 1].isalnum() and quote[0].isalnum())) and (
            end == len(excerpt) or not (excerpt[end].isalnum() and quote[-1].isalnum())
        ):
            return True
    return False


class InvalidClaimPhrase(ValueError):
    """The selected span is not eligible for literal exhibit search."""


def selected_claim_phrase(claim: str, span: tuple[int, int]) -> str:
    """Resolve reviewer-selected code-point offsets against the frozen claim."""
    start, end = span
    if not 0 <= start < end <= len(claim) <= 1200 or not 24 <= end - start <= 200:
        raise InvalidClaimPhrase("invalid claim phrase")
    phrase = claim[start:end]
    if (
        phrase != phrase.strip() or len(_WORD.findall(phrase)) < 5
        or re.search(r"[.!?;\r\n]", phrase.rstrip(".!?;"))
        or (start > 0 and claim[start - 1].isalnum() and phrase[0].isalnum())
        or (end < len(claim) and claim[end].isalnum() and phrase[-1].isalnum())
    ):
        raise InvalidClaimPhrase("invalid claim phrase")
    return phrase


def search_exhibit_passages(
    claim: str, pages: Iterable[ExhibitPage], *, scope_partial: bool = False,
    phrase_span: tuple[int, int] | None = None,
) -> ExhibitSearch:
    """Find passages sharing all explicit identifiers or one exact phrase (quoted or reviewer-selected).

    Typed invoice/order numbers can locate differently worded passages. They
    still identify possible evidence, not the truth of the assertion.
    This is deliberately not free-text relevance, exhaustive retrieval,
    OCR or validation of who signed/received something. The caller must pass
    only authorized page text from validated frozen originals.
    """
    required = _identifiers(claim) if len(claim) <= 1200 else frozenset()
    quote = _search_quote(claim) if not required and len(claim) <= 1200 else None
    if phrase_span is not None:
        if required or quote:
            raise InvalidClaimPhrase("an explicit reference or quote takes precedence")
        quote = selected_claim_phrase(claim, phrase_span)
    if (not required and not quote) or len(required) > 4:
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
            if not excerpt:
                continue
            matches = _contains_quote(excerpt, quote) if quote else required.issubset(_identifiers(excerpt))
            if not matches:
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
