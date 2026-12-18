"""Where the brief's quoted passages actually sit in the exhibit it cites.

Role-independent by construction: an explicit page, a verbatim quotation and the exhibit's
own page text are the whole input. A fact role, a claim value or a semantic judgement never
enters, so an ambiguous amount cannot hide a wrong page and a wrong page can never be shown
as a pass.

Scope: LOCATION only. Never a statement that the quotation supports the claim.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from application.litigation.exhibit_page_location import (
    R_ON_CITED_PAGE,
    cited_page_result,
    pdf_page_texts,
    quote_after,
)

_EXPLICIT_PAGE = re.compile(r"\bPDF\s*p\.\s*(\d+)", re.IGNORECASE)


def page_findings(
    *,
    references: Sequence[Any],
    region_text: str,
    exhibit_sources: Mapping[tuple[str, str], bytes],
) -> list[dict[str, Any]]:
    """One finding per citation that names a page and carries a quotation.

    `exhibit_sources` maps ("piece"|"stuk", number) to the exhibit's immutable bytes.
    A reference with no explicit page, no quotation, or no matching exhibit produces no
    finding: silence is honest here, and the caller keeps its own coverage reasons.
    """
    findings: list[dict[str, Any]] = []
    for reference in references:
        page = _EXPLICIT_PAGE.search(reference.raw)
        if page is None:
            continue
        quote = quote_after(region_text, reference.end)
        if not quote:
            continue
        kind = "stuk" if reference.label.casefold().startswith("stuk") else "piece"
        raw = exhibit_sources.get((kind, str(reference.number)))
        if raw is None:
            continue
        result = cited_page_result(int(page.group(1)), quote, pdf_page_texts(raw))
        findings.append({
            "reference": f"{reference.label} {reference.number}",
            "cited_page": result["cited_page"],
            "actual_page": result["actual_page"],
            "reason": result["reason"],
            # The reviewer must never read a location result as support.
            "location_only": True,
            "is_pass": result["reason"] == R_ON_CITED_PAGE,
        })
    return findings
