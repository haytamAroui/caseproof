from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from application.litigation.claim_exhibit_candidates import (
    MAX_PAGES,
    ExhibitPage,
    search_exhibit_passages,
)


@pytest.mark.parametrize(("draft", "distractor", "relevant"), [
    (
        "Le contrat CT-2026-041 a été signé par le fournisseur.",
        "Le contrat CT-2026-042 a été signé par le fournisseur.",
        "Le contrat CT-2026-041 a été envoyé pour signature.",
    ),
    (
        "De leverancier ondertekende overeenkomst CT-2026-041.",
        "De leverancier ondertekende overeenkomst CT-2026-042.",
        "Overeenkomst CT-2026-041 werd ter ondertekening verzonden.",
    ),
])
def test_distinguishes_lookalike_but_does_not_conclude_support(
    draft: str, distractor: str, relevant: str
) -> None:
    layer = f"Intro.   {relevant}\nAnnexe"
    match = search_exhibit_passages(draft, [
        ExhibitPage("other", "a" * 64, 1, distractor),
        ExhibitPage("relevant", "b" * 64, 3, layer),
    ])
    assert match.status == "candidates"
    assert match.searched_pages == 2 and not match.partial
    (lead,) = match.leads
    assert (lead.version_id, lead.original_sha256, lead.pdf_page) == ("relevant", "b" * 64, 3)
    assert layer[lead.start:lead.end] == lead.excerpt == relevant
    assert lead.page_text_sha256 == hashlib.sha256(layer.encode()).hexdigest()


def test_never_confuses_unavailable_or_unsearched_with_no_match() -> None:
    page = ExhibitPage("v1", "a" * 64, 1, "Contrat CT-2026-042.")
    assert search_exhibit_passages("Signé le 3 novembre.", [page]).status == "needs_search_identifier"
    assert search_exhibit_passages("Contrat CT-2026-041", [page]).status == "none_found"
    assert search_exhibit_passages("Contrat CT-2026-041", [replace(page, text=None)]).status == "incomplete"
    assert search_exhibit_passages("Contrat CT-2026-041", [page], scope_partial=True).partial
    result = search_exhibit_passages(
        "Contrat CT-2026-041", (replace(page, pdf_page=i + 1) for i in range(MAX_PAGES + 1))
    )
    assert result.status == "incomplete" and result.searched_pages == MAX_PAGES


def test_replacement_does_not_inherit_anchor_and_invalid_inputs_fail_closed() -> None:
    page = ExhibitPage("v1", "a" * 64, 1, "Le contrat CT-2026-041 est signé.")
    replacement = replace(page, version_id="v2", original_sha256="b" * 64)
    (old,) = search_exhibit_passages("CT-2026-041", [page]).leads
    (new,) = search_exhibit_passages("CT-2026-041", [replacement]).leads
    assert old != new and old.page_text_sha256 == new.page_text_sha256
    with pytest.raises(ValueError, match="duplicate"):
        search_exhibit_passages("CT-2026-041", [page, page])
    with pytest.raises(ValueError, match="unbound"):
        search_exhibit_passages("CT-2026-041", [replace(page, original_sha256="invalid")])
