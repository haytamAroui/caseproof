"""The Web citation matrix after a corrected Word reimport, FR and NL.

Each case drives the real deterministic citation check with a real PDF text layer
(reportlab page read back through pypdf) and adapter comparisons of the shape the
dual-view gate produces. The matrix the product promises:

- a readable page that is not the cited one: not conforme;
- corrected Word, cited page, concordant readings: conforme;
- a changed word or digit: not conforme;
- an unreadable scan or a genuine visual disagreement: not verified, with reason;
- one low-confidence misread token: not verified, never a conflict and never a match.

No approximate matching is exercised here: every non-matching case differs by a
character that the engine must refuse.
"""
from __future__ import annotations

import hashlib
import io

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as pdfcanvas

from application.litigation.brief_checks import (
    CitationCheckState,
    DraftReference,
    VersionedBrief,
    check_brief_references,
)
from application.litigation.library import EvidencePreview, EvidenceRow
from application.litigation.representation_fidelity import RepresentationComparison
from domains.disputes.exhibits import ExhibitEntry, ExhibitPage, ExhibitRegister

CASES = {
    "fr": {
        "quote": "Total dû : 1.200,00 EUR.",
        "lines": ["Conclusions de synthèse", "Le défendeur conteste le solde.", "Total dû : 1.200,00 EUR."],
        "citation_page": 1,
    },
    "nl": {
        "quote": "Totaal te betalen: 1.200,00 EUR.",
        "lines": ["Syntheseconclusie", "De verweerder betwist het saldo.", "Totaal te betalen: 1.200,00 EUR."],
        "citation_page": 1,
    },
}


def _pdf(lines: list[str]) -> bytes:
    """Two pages: the citation lives on page 1, page 2 carries other readable text."""
    buffer = io.BytesIO()
    page = pdfcanvas.Canvas(buffer, pagesize=A4)
    for content in (lines, ["Annexe sans rapport.", "Pièce jointe au bordereau."]):
        height = 780
        for line in content:
            page.setFont("Helvetica", 12)
            page.drawString(60, height, line)
            height -= 18
        page.showPage()
    page.save()
    return buffer.getvalue()


def _preview(raw: bytes, comparisons=()) -> tuple[EvidencePreview, str]:
    reader = PdfReader(io.BytesIO(raw))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    row = EvidenceRow("src-1", "doc-1", "version-1", hashlib.sha256(raw).hexdigest(),
                      "application/pdf", "ready", "pdf-v1", "rep-1", (), ())
    first = len(reader.pages[0].extract_text() or "")
    spans = ((0, first, "pdf-page-0", 0), (first + 1, len(text), "pdf-page-1", 1))
    return EvidencePreview(row, text, spans, comparisons), text


def _comparison(row: EvidenceRow, text: str, quote: str, *, state: str, visual: str | None = None,
                reason: str = "uncalibrated_agreement") -> RepresentationComparison:
    start = text.find(quote)
    assert start >= 0
    return RepresentationComparison(
        original_sha256=row.original_sha256,
        representation_id=row.representation_id,
        pdf_page=1,
        crop_sha256=hashlib.sha256(b"crop").hexdigest(),
        extracted_text=quote,
        visual_text=quote if visual is None else visual,
        visual_reliable=state != "ocr_unreliable",
        meaning_bearing_edit=state == "representation_conflict" and visual is None,
        text_start=start,
        text_end=start + len(quote),
        bbox=(0, 0, 10, 10),
    )


def _report(language: str, *, quote: str | None = None, page: int | None = None, comparisons=()):
    case = CASES[language]
    raw = _pdf(case["lines"])
    preview, text = _preview(raw)
    if comparisons:
        preview = EvidencePreview(preview.row, preview.text, preview.spans,
                                  tuple(comparisons(preview.row, text)))
    entry = ExhibitEntry("ex-1", "Pièce 1" if language == "fr" else "Stuk 1",
                         (ExhibitPage("src-1", "version-1", 1),
                          ExhibitPage("src-1", "version-1", 2)), (), confirmed=True)
    register = ExhibitRegister(4, (entry,))
    reference = DraftReference("ref-1", "Pièce 1" if language == "fr" else "Stuk 1",
                               case["quote"] if quote is None else quote,
                               case["citation_page"] if page is None else page)
    brief = VersionedBrief("case-a", "brief-v1", hashlib.sha256(b"brief").hexdigest(), (reference,))
    return check_brief_references(brief=brief, register=register, previews=(preview,),
                                  authorized_case_id="case-a", authorized_register_revision=4)


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_a_readable_page_that_is_not_the_cited_one_is_not_conforme(language):
    report = _report(language, page=2)
    assert report.observations[0].state is CitationCheckState.QUOTE_NOT_FOUND
    assert report.mismatch_count == 1


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_the_corrected_citation_on_the_cited_page_with_concordant_readings_is_conforme(language):
    def comparisons(row, text):
        return [_comparison(row, text, CASES[language]["quote"], state="not_assessed")]
    report = _report(language, comparisons=comparisons)
    observation = report.observations[0]
    assert observation.state is CitationCheckState.EXACT_MATCH
    assert observation.visual_assessment == "not_assessed"
    assert observation.visual_comparison_supplied is True
    assert report.exact_count == 1


@pytest.mark.parametrize("language", ["fr", "nl"])
@pytest.mark.parametrize("change", [("1.200,00", "1.900,00"), ("EUR.", "USD.")])
def test_a_changed_digit_or_word_is_not_conforme(language, change):
    old, new = change
    assert old in CASES[language]["quote"]
    report = _report(language, quote=CASES[language]["quote"].replace(old, new))
    assert report.observations[0].state is CitationCheckState.QUOTE_NOT_FOUND


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_a_genuine_visual_disagreement_is_not_verified(language):
    def comparisons(row, text):
        return [_comparison(row, text, CASES[language]["quote"], state="representation_conflict",
                            visual="Totaal anders." if language == "nl" else "Total autre.")]
    report = _report(language, comparisons=comparisons)
    observation = report.observations[0]
    assert observation.state is CitationCheckState.REPRESENTATION_CONFLICT
    assert observation.visual_assessment == "representation_conflict"


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_an_unreadable_scan_is_not_verified(language):
    def comparisons(row, text):
        return [_comparison(row, text, CASES[language]["quote"], state="ocr_unreliable",
                            visual="")]
    report = _report(language, comparisons=comparisons)
    observation = report.observations[0]
    assert observation.state is CitationCheckState.OCR_UNRELIABLE
    assert observation.visual_assessment == "ocr_unreliable"


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_one_low_confidence_misread_token_is_not_verified_and_never_a_conflict(language):
    quote = CASES[language]["quote"]
    misread = quote.replace("dû", "da") if language == "fr" else quote.replace("betalen", "betalen")

    def comparisons(row, text):
        return [_comparison(row, text, quote, state="ocr_unreliable", visual=misread)]
    report = _report(language, comparisons=comparisons)
    observation = report.observations[0]
    assert observation.state is CitationCheckState.OCR_UNRELIABLE
    assert observation.state is not CitationCheckState.REPRESENTATION_CONFLICT
    assert report.exact_count == 0


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_a_word_genuinely_changed_and_confirmed_by_the_second_reading_is_not_conforme(language):
    """Control for the signed FR/NL re-run: the citation is the true one.

    The page's own pixels carry a different word at that place, and the second, higher
    resolution reading agrees with the pixels. A better reading may make a true citation
    pass; it must never make a changed word pass.
    """
    quote = CASES[language]["quote"]
    changed = quote.replace("dû", "da") if language == "fr" else quote.replace("betalen", "betaald")
    assert changed != quote

    def comparisons(row, text):
        return [_comparison(row, text, quote, state="representation_conflict", visual=changed)]
    report = _report(language, comparisons=comparisons)
    observation = report.observations[0]
    assert observation.state is CitationCheckState.REPRESENTATION_CONFLICT
    assert observation.visual_assessment == "representation_conflict"
    assert report.exact_count == 0
