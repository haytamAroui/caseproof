"""The cited page is checked against the exhibit's own text. Location only."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from application.litigation.exhibit_coverage import (
    R_LOCATED,
    R_PAGE,
    R_UNREADABLE,
    exhibit_observations,
    load_exhibit_set,
)
from application.litigation.exhibit_page_location import (
    R_AMBIGUOUS,
    R_NOT_FOUND,
    R_ON_CITED_PAGE,
    R_OTHER_PAGE,
    locate,
    normalize,
    quote_after,
)

QUOTE = "Total dû : 1.200,00 EUR."


def _pdf(path: Path, pages: list[str]) -> None:
    from reportlab.pdfgen import canvas

    sheet = canvas.Canvas(str(path))
    for text in pages:
        sheet.drawString(72, 760, text)
        sheet.showPage()
    sheet.save()


def _exhibit_set(tmp_path: Path, pages: list[str], label: str = "décompte") -> dict:
    _pdf(tmp_path / "Piece-01.pdf", pages)
    (tmp_path / "bordereau.toml").write_text(
        'format = "caseproof-bordereau-v1"\n\n[[piece]]\nnumber = "1"\n'
        f'label = "{label}"\nfile = "Piece-01.pdf"\nlanguage = "fr"\n',
        encoding="utf-8",
    )
    return load_exhibit_set(tmp_path)


def test_a_quotation_cited_on_the_wrong_page_reports_both_pages(tmp_path: Path):
    exhibits = _exhibit_set(tmp_path, ["Commande", QUOTE])
    brief = f"Pièce 1, PDF p. 1 : « {QUOTE} »"
    (observation,) = exhibit_observations(brief, exhibits, first_id=1)
    assert observation.status.value == "UNDETERMINED"
    assert observation.reason == R_OTHER_PAGE
    assert "page citée 1" in (observation.quote or "")
    assert "page trouvée 2" in (observation.quote or "")


def test_the_cited_page_is_accepted_when_the_quotation_is_there(tmp_path: Path):
    exhibits = _exhibit_set(tmp_path, ["Commande", QUOTE])
    brief = f"Pièce 1, PDF p. 2 : « {QUOTE} »"
    (observation,) = exhibit_observations(brief, exhibits, first_id=1)
    assert observation.reason == R_ON_CITED_PAGE


def test_an_absent_quotation_stays_unresolved_and_is_never_a_pass(tmp_path: Path):
    exhibits = _exhibit_set(tmp_path, ["Commande", QUOTE])
    brief = "Pièce 1, PDF p. 1 : « Montant confirmé : 9.999,00 EUR »"
    (observation,) = exhibit_observations(brief, exhibits, first_id=1)
    assert observation.reason == R_NOT_FOUND
    assert observation.status.value == "UNDETERMINED"


def test_a_scanned_exhibit_without_text_stays_unreadable(tmp_path: Path):
    from reportlab.pdfgen import canvas

    sheet = canvas.Canvas(str(tmp_path / "Piece-01.pdf"))
    sheet.showPage()  # a page with no text at all
    sheet.save()
    (tmp_path / "bordereau.toml").write_text(
        'format = "caseproof-bordereau-v1"\n\n[[piece]]\nnumber = "1"\n'
        'label = "scan"\nfile = "Piece-01.pdf"\nlanguage = "fr"\n',
        encoding="utf-8",
    )
    exhibits = load_exhibit_set(tmp_path)
    (observation,) = exhibit_observations(f"Pièce 1, PDF p. 1 : « {QUOTE} »", exhibits, first_id=1)
    assert observation.reason == R_UNREADABLE


def test_a_quotation_on_two_pages_is_not_resolved():
    reason, hits = locate(QUOTE, [QUOTE, "autre", QUOTE])
    assert reason == R_AMBIGUOUS and hits == (1, 3)


def test_a_citation_without_a_quotation_is_left_as_a_page_question(tmp_path: Path):
    exhibits = _exhibit_set(tmp_path, ["Commande", QUOTE])
    (observation,) = exhibit_observations("Pièce 1, PDF p. 1 : voir décompte", exhibits, first_id=1)
    assert observation.reason not in (R_ON_CITED_PAGE, R_OTHER_PAGE, R_NOT_FOUND)


def test_normalisation_and_quote_extraction_are_bounded():
    assert normalize("  Total\u00a0dû :\n1.200,00  EUR. ") == "total dû : 1.200,00 eur."
    assert quote_after('Pièce 1, p. 1 : « Total dû » puis autre chose', 5) == "Total dû"
    assert quote_after("Pièce 1, p. 1 : sans guillemets", 5) is None


def test_a_bare_page_reference_is_never_treated_as_a_pdf_index(tmp_path: Path):
    """A printed or bundle page is not a PDF page index, so it stays unresolved."""
    exhibits = _exhibit_set(tmp_path, ["Commande", QUOTE])
    for brief in (f"Pièce 1, p. 1 : « {QUOTE} »", f"Pièce 1, blz. 1 : « {QUOTE} »"):
        (observation,) = exhibit_observations(brief, exhibits, first_id=1)
        assert observation.reason == R_PAGE
        assert observation.reason != R_OTHER_PAGE


def test_an_explicit_pdf_page_is_compared(tmp_path: Path):
    exhibits = _exhibit_set(tmp_path, ["Commande", QUOTE])
    (observation,) = exhibit_observations(f"Pièce 1, PDF p. 1 : « {QUOTE} »", exhibits, first_id=1)
    assert observation.reason == R_OTHER_PAGE
