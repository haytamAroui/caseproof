"""Locate a quoted passage in the exhibit the brief cites, page by page.

Scope: LOCATION only. An explicit "PDF p. N" plus a verbatim quotation is enough to ask
whether that quotation is on that page of that file. It is never a statement that the
quotation supports the claim, that the exhibit is authentic, or that the filing is safe.

Rules kept deliberately narrow:
- the quotation must be found verbatim, on exactly one page, to report a page;
- found on the cited page: located, nothing to report;
- found on exactly one other page: report the cited page and the actual page, and never
  rewrite the brief;
- absent, on several pages, or unreadable: unresolved, with the reason.
"""
from __future__ import annotations

import io
import re
from collections.abc import Mapping, Sequence

R_ON_CITED_PAGE = "exhibit_quotation_located_on_cited_pdf_page"
R_OTHER_PAGE = "exhibit_quotation_absent_on_cited_pdf_page_located_on_other_page"
R_NOT_FOUND = "exhibit_quotation_not_found_in_exhibit_text_check_impossible"
R_AMBIGUOUS = "exhibit_quotation_found_on_several_pdf_pages_not_resolved"
R_UNREADABLE = "exhibit_pdf_text_unavailable_check_impossible"

_QUOTE = re.compile(r"«\s*([^«»\n]{4,400}?)\s*»|\"\s*([^\"\n]{4,400}?)\s*\"")
_WS = re.compile(r"\s+")
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u00a0": " "})


def normalize(value: str) -> str:
    return _WS.sub(" ", value.translate(_APOSTROPHES)).strip().casefold()


def quote_after(text: str, end: int, limit: int = 400) -> str | None:
    """The first quotation that follows the citation, on the same line."""
    window = text[end:end + limit]
    stop = window.find("\n")
    if stop != -1:
        window = window[:stop]
    match = _QUOTE.search(window)
    if match is None:
        return None
    return match.group(1) or match.group(2)


def pdf_page_texts(raw: bytes) -> tuple[str, ...]:
    """Per-page text of a PDF, or an empty tuple when no text can be read."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        return tuple((page.extract_text() or "") for page in reader.pages)
    except Exception:  # noqa: BLE001 - an unreadable PDF is a visible finding
        return ()


def locate(quote: str, pages: Sequence[str]) -> tuple[str, tuple[int, ...]]:
    """Where does the quotation appear? Pages are 1-based PDF pages."""
    wanted = normalize(quote)
    if not wanted:
        return R_NOT_FOUND, ()
    # An exhibit with no readable text on any page is unreadable, not a failed search:
    # "the passage is not there" and "there is nothing to read" are different findings, and
    # a reviewer must never read the second as the first.
    if not pages or not any(normalize(page).strip() for page in pages):
        return R_UNREADABLE, ()
    hits = tuple(index + 1 for index, page in enumerate(pages) if wanted in normalize(page))
    if not hits:
        return R_NOT_FOUND, ()
    if len(hits) > 1:
        return R_AMBIGUOUS, hits
    return R_ON_CITED_PAGE, hits


def cited_page_result(cited_page: int, quote: str, pages: Sequence[str]) -> dict[str, object]:
    """One finding's worth of facts about the cited page and the actual page."""
    reason, hits = locate(quote, pages)
    if reason == R_ON_CITED_PAGE and hits[0] != cited_page:
        return {"reason": R_OTHER_PAGE, "cited_page": cited_page, "actual_page": hits[0], "pages": hits}
    return {"reason": reason, "cited_page": cited_page, "actual_page": hits[0] if len(hits) == 1 else None,
            "pages": hits}
