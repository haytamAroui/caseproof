"""Reconciliation between a page's own text layer and an independent raster reading.

The dual-view gate must refuse a page whose visible glyphs differ from its embedded
text. It must not refuse a page whose two readings carry the same characters in the
same order and differ only in how the OCR split them into tokens: a period delivered
as its own word, or a colon glued to the previous one, is a token boundary, not a
different reading. Every case here is synthetic; no customer or legal text is used.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest
import reportlab
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas

from application.litigation.regional_fidelity import select_visual_assessment
from infrastructure.parsers.pdf_ocr import RASTER_DPI
from infrastructure.parsers.pdf_visual_fidelity import (
    REREAD_DPI,
    PDFVisualFidelity,
    RasterWord,
    _layer_words,
    language_installed,
    reread_line,
)
from tests.fixtures.visual_fidelity import corpus


def _page(pdf: bytes):
    image = Image.new('RGB', (1200, 600), 'white')
    out = io.BytesIO()
    image.save(out, format='PNG')
    return image, out.getvalue(), pdf


def _states(pdf: bytes, layer: list[RasterWord], ocr: list[RasterWord]):
    image, png, raw = _page(pdf)
    result = PDFVisualFidelity().compare(image, png, raw, 1, layer, ocr)
    return result['regions']


def _clean_pdf() -> bytes:
    return next(f for f in corpus() if f.name == 'clean').pdf


def test_a_neighbour_word_is_not_read_into_a_word():
    layer = [RasterWord('1.200,00', (100, 100, 160, 112)), RasterWord('EUR.', (162, 100, 192, 112))]
    # The OCR box for "EUR." starts two pixels inside the previous word's box.
    ocr = [RasterWord('1.200,00', (101, 100, 159, 112), '95'),
           RasterWord('EUR.', (158, 100, 191, 112), '95')]
    regions = _states(_clean_pdf(), layer, ocr)
    assert regions[0]['visual_text'] == '1.200,00'
    assert regions[0]['state'] == 'not_assessed'
    assert regions[1]['visual_text'] == 'EUR.'


def test_split_punctuation_reads_as_the_same_word():
    layer = [RasterWord('EUR.', (162, 100, 192, 112))]
    ocr = [RasterWord('EUR', (163, 100, 183, 112), '92'), RasterWord('.', (184, 100, 188, 112), '90')]
    region = _states(_clean_pdf(), layer, ocr)[0]
    assert region['visual_text'] == 'EUR.'
    assert region['quality']['text_agreement'] is True
    assert region['state'] == 'not_assessed'


def test_glued_punctuation_leaves_the_neighbour_token_readable():
    layer = [RasterWord('dû', (120, 100, 140, 112)), RasterWord(':', (142, 100, 148, 112))]
    ocr = [RasterWord('dû:', (121, 100, 147, 112), '93')]
    regions = _states(_clean_pdf(), layer, ocr)
    assert [r['state'] for r in regions] == ['not_assessed', 'not_assessed']
    assert regions[0]['visual_text'] == 'dû:'


def test_a_changed_digit_is_still_a_representation_conflict():
    layer = [RasterWord('1.200,00', (100, 100, 160, 112))]
    ocr = [RasterWord('1.900,00', (101, 100, 159, 112), '95')]
    region = _states(_clean_pdf(), layer, ocr)[0]
    assert region['state'] == 'representation_conflict'
    assert region['reason'] == 'text_disagreement'
    assert region['quality']['text_agreement'] is False


def test_a_changed_decimal_separator_is_still_a_representation_conflict():
    layer = [RasterWord('1.200,00', (100, 100, 160, 112))]
    ocr = [RasterWord('1.200.00', (101, 100, 159, 112), '95')]
    assert _states(_clean_pdf(), layer, ocr)[0]['state'] == 'representation_conflict'


def test_invisible_text_with_no_reading_stays_unreliable():
    layer = [RasterWord('1.200,00', (100, 100, 160, 112)),
             RasterWord('remise', (400, 100, 440, 112))]
    ocr = [RasterWord('1.200,00', (101, 100, 159, 112), '95')]
    regions = _states(_clean_pdf(), layer, ocr)
    assert regions[1]['state'] == 'ocr_unreliable'
    assert regions[1]['reason'] == 'no_visual_text'
    assert regions[1]['visual_text'] == ''


def test_a_struck_word_still_conflicts_even_when_both_readings_agree():
    struck = next(f for f in corpus() if f.name == 'grey')
    layer = [RasterWord('1000', (80, 115, 190, 160))]
    ocr = [RasterWord('1000', (80, 115, 190, 160), '95')]
    region = _states(struck.pdf, layer, ocr)[0]
    assert region['state'] == 'representation_conflict'
    assert region['reason'] == 'painted_line_candidate'


def test_the_page_reading_identity_is_recorded_per_region():
    layer = [RasterWord('Total', (100, 100, 140, 112)), RasterWord('dû', (145, 100, 165, 112))]
    ocr = [RasterWord('Total', (101, 100, 139, 112), '96'), RasterWord('dû', (146, 100, 164, 112), '92')]
    regions = _states(_clean_pdf(), layer, ocr)
    assert [r['extracted_text'] for r in regions] == ['Total', 'dû'], [
        (r['extracted_text'], r['text_start']) for r in regions]
    region = regions[0]
    assert region['normalized_extracted'] == 'Total'
    assert region['normalized_visual'] == 'Total'
    assert region['normalization_version'] == 'caseproof-visual-nfc-ligature-whitespace-v2'
    assert len(region['region_id']) == 64
    assert hashlib.sha256(__import__('base64').b64decode(region['crop_base64'])).hexdigest() == region['crop_sha256']


def _assess(layer, ocr, quote):
    """The page as the check builds it: the token-joined layer text plus its regions."""
    regions = _states(_clean_pdf(), layer, ocr)
    page = {"layer_text": " ".join(w.text for w in layer), "regions": regions,
            "vector_geometry_supported": True}
    return select_visual_assessment(page, quote), regions


FR_QUOTE = "Total dû : 1.200,00 EUR."


def _fr_tokens(misread: str, score: str):
    layer = [RasterWord(text, (100 + 40 * i, 100, 138 + 40 * i, 112))
             for i, text in enumerate(["Total", "dû", ":", "1.200,00", "EUR."])]
    ocr = [RasterWord(text, (101 + 40 * i, 100, 137 + 40 * i, 112), confidence)
           for i, (text, confidence) in enumerate(
               [("Total", "96"), (misread, score), (":", "81"), ("1.200,00", "85"), ("EUR.", "96")])]
    return layer, ocr


def test_the_live_fr_shape_is_an_unverified_token_not_a_representation_conflict():
    """Four tokens agree (96/81/85/96) and one was misread at 71: the live FR report."""
    layer, ocr = _fr_tokens("da", "71")
    assessment, regions = _assess(layer, ocr, FR_QUOTE)
    assert assessment["state"] == "ocr_unreliable"
    assert assessment["reason"] == "single_token_reading_uncertain"
    demoted = [r for r in assessment["regions"] if r["state"] == "ocr_unreliable"]
    assert len(demoted) == 1
    assert demoted[0]["extracted_text"] == "dû"
    assert demoted[0]["visual_text"] == "da"
    assert demoted[0]["reason"] == "single_token_reading_uncertain"
    assert demoted[0]["quality"]["ocr_min_score"] == "71"
    assert [r["state"] for r in regions].count("representation_conflict") == 1
    from application.litigation.dossier_contracts import assess_fidelity

    finding = {"quoted_text": FR_QUOTE, "translation_review_required": False,
               "visual_assessment": assessment, "fidelity": "not_assessed"}
    assess_fidelity(finding, {"layer_text": " ".join(w.text for w in layer)})
    assert finding["literal_assessment"]["state"] == "exact_match"
    assert finding["fidelity"] == "ocr_unreliable"


def test_one_high_confidence_disagreement_is_still_a_representation_conflict():
    layer, ocr = _fr_tokens("da", "92")
    assessment, _ = _assess(layer, ocr, FR_QUOTE)
    assert assessment["state"] == "representation_conflict"
    assert assessment["reason"] == "regional_representation_conflict"


def test_two_disagreeing_tokens_conflict_even_at_low_confidence():
    layer = [RasterWord("dû", (100, 100, 120, 112)), RasterWord("1.200,00", (145, 100, 205, 112))]
    ocr = [RasterWord("da", (101, 100, 119, 112), "71"), RasterWord("1.900,00", (146, 100, 204, 112), "66")]
    assessment, _ = _assess(layer, ocr, "dû 1.200,00")
    assert assessment["state"] == "representation_conflict"
    assert assessment["reason"] == "regional_representation_conflict"


def test_another_disagreeing_token_elsewhere_on_the_page_does_not_cancel_the_quote_rule():
    """The live page carries a header line above the quotation.

    Whether a lone unconfirmed token is a conflict or an unreliable reading depends on
    the quotation being judged, not on the rest of the page: a header token the raster
    also misread must not turn the quotation's token back into a conflict.
    """
    layer = [RasterWord("PIECE", (40, 60, 90, 72)), RasterWord("A", (95, 60, 105, 72)),
             RasterWord("STUK", (40, 80, 90, 92))]
    layer += [RasterWord(text, (100 + 40 * i, 100, 138 + 40 * i, 112))
              for i, text in enumerate(["Total", "dû", ":", "1.200,00", "EUR."])]
    ocr = [RasterWord("P1ECE", (41, 60, 89, 72), "45"), RasterWord("A", (96, 60, 104, 72), "90"),
           RasterWord("STUK", (41, 80, 89, 92), "92")]
    ocr += [RasterWord(text, (101 + 40 * i, 100, 137 + 40 * i, 112), confidence)
            for i, (text, confidence) in enumerate(
                [("Total", "96"), ("da", "71"), (":", "81"), ("1.200,00", "85"), ("EUR.", "96")])]
    assessment, _ = _assess(layer, ocr, FR_QUOTE)
    assert assessment["state"] == "ocr_unreliable"
    assert assessment["reason"] == "single_token_reading_uncertain"
    assert [r["extracted_text"] for r in assessment["regions"] if r["state"] != "not_assessed"] == ["dû"]


# --- The second reading ------------------------------------------------------------
#
# A token the 150 dpi pass read differently, could not read, or read below high
# confidence gets one more, blind reading: the line around it, rendered from the
# original PDF at 400 dpi, read with the French model in single-line mode. The
# expected text is never given to the OCR, the comparison happens afterwards, and the
# only thing that changes is which reading the verdict rests on. A page that is itself
# a low-definition scan gains nothing from the render and stays unverified.

FR_LINES = ["Facture 2026/114", "Le montant dû est 1.200,00 EUR", "Echeance 31/01/2027"]
LIVE_MISREAD = {"dû": ("da", "71")}


def _vector_pdf() -> bytes:
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=(600, 300), invariant=1)
    for offset, line in enumerate(FR_LINES):
        page.setFont("Helvetica", 12)
        page.drawString(40, 250 - 30 * offset, line)
    page.showPage()
    page.save()
    return buffer.getvalue()


def _changed_word_pdf(layer: str = "Le montant dû est 1.200,00 EUR",
                     pixel_word: str = "da") -> bytes:
    """The page's pixels show "da" where its own text layer says "dû".

    The layer carries the true sentence; the only visible glyph is the changed word,
    drawn over the token's own position. This is the control the user asked for: a
    word that is genuinely changed must not pass, whatever the second reading says.
    """
    image = Image.new("RGB", (120, 60), "white")
    font = ImageFont.truetype(str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"), 40)
    ImageDraw.Draw(image).text((6, 6), pixel_word, font=font, fill="black")
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=(600, 300), invariant=1)
    page.setFont("Helvetica", 14)
    page.drawString(40, 190, layer)
    text = page.beginText(40, 190)
    text.setTextRenderMode(3)
    text.setFont("Helvetica", 14)
    text.textOut(layer)
    page.drawText(text)
    # White out the layer's own glyphs and draw the changed word in their place.
    page.setFillColorRGB(1, 1, 1)
    page.rect(40, 186, 420, 22, fill=1, stroke=0)
    page.drawInlineImage(image, 114, 186, width=24, height=12)
    page.showPage()
    page.save()
    return buffer.getvalue()


def _reread_regions(raw: bytes, misread: dict[str, tuple[str, str]] | None = None,
                    reread=None) -> list[dict]:
    """The 150 dpi pass as the gate performs it, with the re-read wired to the real PDF.

    ``misread`` stands in for what the 150 dpi OCR returned for a token; the second
    reading always runs for real against the original bytes.
    """
    misread = LIVE_MISREAD if misread is None else misread
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "source.pdf"
        source.write_bytes(raw)
        prefix = root / "page"
        subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-singlefile", "-cropbox",
                        "-r", str(RASTER_DPI), "-png", str(source), str(prefix)], check=True)
        png = prefix.with_suffix(".png").read_bytes()
        with Image.open(io.BytesIO(png)) as opened:
            image = opened.convert("RGB")
        subprocess.run(["pdftotext", "-f", "1", "-l", "1", "-bbox", str(source), str(root / "layer.xml")],
                       check=True)
        xml = (root / "layer.xml").read_bytes().replace(
            b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" '
            b'"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">', b"")
        layer = _layer_words(xml, image.width, image.height)
        ocr = [RasterWord(misread.get(word.text, (word.text, "95"))[0], word.box,
                          misread.get(word.text, (word.text, "95"))[1]) for word in layer]
        binaries = {name: shutil.which(name) for name in ("pdftoppm", "pdftotext", "tesseract")}
        scale = REREAD_DPI / RASTER_DPI

        def real(box):
            return reread_line(binaries, source, root, 1, box, image.width, image.height, scale)

        result = PDFVisualFidelity().compare(image, png, raw, 1, layer, ocr,
                                             reread=real if reread is None else reread)
        return result["regions"]


executable_ocr = pytest.mark.skipif(os.getenv("CASEPROOF_VISUAL_EXECUTABLE") != "YES",
                                    reason="required executable OCR job")


@executable_ocr
def test_a_misread_token_resolves_after_a_higher_resolution_line_reread():
    """The live FR shape: one token read "da" at 71 on a page that really says "dû"."""
    assert language_installed("fra")
    regions = _reread_regions(_vector_pdf())
    token = next(region for region in regions if region["extracted_text"] == "dû")
    assert token["state"] == "not_assessed"
    assert token["reason"] == "higher_resolution_reading_agrees"
    # Both readings stay in the trace, with the crop the reviewer can look at.
    assert token["visual_text"] == "da"
    assert token["reread"]["status"] == "agrees"
    assert token["reread"]["dpi"] == 400
    assert token["reread"]["psm"] == "7"
    assert token["reread"]["language"] == "fra"
    assert token["reread"]["language_installed"] is True
    assert token["reread"]["line_text"] == "Le montant dû est 1.200,00 EUR"
    assert token["reread"]["token_text"] == "dû"
    assert token["reread"]["line_agreement"] is True
    # Tesseract 5 reports fractional confidence ("95.297821"); parse, never int().
    assert Decimal(token["reread"]["ocr_min_score"]) >= 85
    assert token["reread"]["crop_base64"]
    page = {"layer_text": " ".join(region["extracted_text"] for region in regions),
            "regions": regions, "vector_geometry_supported": True}
    assessment = select_visual_assessment(page, "Le montant dû est 1.200,00 EUR")
    assert assessment["state"] == "not_assessed"
    from application.litigation.dossier_contracts import assess_fidelity

    finding = {"quoted_text": "Le montant dû est 1.200,00 EUR", "translation_review_required": False,
               "visual_assessment": assessment, "fidelity": "not_assessed"}
    assess_fidelity(finding, page)
    assert finding["literal_assessment"]["state"] == "exact_match"
    assert finding["fidelity"] == "exact_match"


@executable_ocr
def test_a_genuinely_changed_word_still_does_not_pass_after_the_reread():
    """Control: the pixels say "da", the text layer says "dû". The better read agrees
    with the pixels, so the conflict is confirmed and the citation cannot pass."""
    regions = _reread_regions(_changed_word_pdf())
    token = next(region for region in regions if region["extracted_text"] == "dû")
    assert set(token["visual_text"].split()) == {"da"}
    assert token["reread"]["status"] == "disagrees"
    assert token["reread"]["token_text"].strip() == "da"
    assert token["reread"]["line_agreement"] is False
    assert token["state"] == "representation_conflict"
    assert token["reason"] == "higher_resolution_reading_disagrees"
    page = {"layer_text": " ".join(region["extracted_text"] for region in regions),
            "regions": regions, "vector_geometry_supported": True}
    assessment = select_visual_assessment(page, "Le montant dû est 1.200,00 EUR")
    assert assessment["state"] == "representation_conflict"
    from application.litigation.dossier_contracts import assess_fidelity

    finding = {"quoted_text": "Le montant dû est 1.200,00 EUR", "translation_review_required": False,
               "visual_assessment": assessment, "fidelity": "not_assessed"}
    assess_fidelity(finding, page)
    assert finding["fidelity"] != "exact_match"


def test_the_second_reading_is_one_blind_read_per_uncertain_token():
    """One reading, no loop over modes, and the expected text is never passed in."""
    calls = []

    def reread(box):
        calls.append(box)
        return {"line_text": "Le montant du est 1.200,00 EUR", "words": [], "ocr_min_score": "70",
                "dpi": REREAD_DPI, "psm": "7", "language": "fra", "language_installed": True,
                "crop_sha256": "0" * 64, "crop_base64": "AAAA"}

    layer, ocr = _fr_tokens("da", "71")
    image, png, raw = _page(_clean_pdf())
    result = PDFVisualFidelity().compare(image, png, raw, 1, layer, ocr, reread=reread)
    assert len(calls) == 1
    token = next(region for region in result["regions"] if region["extracted_text"] == "dû")
    assert token["state"] == "representation_conflict"
    assert token["visual_text"] == "da"
    assert token["reread"]["status"] == "unresolved"
    assert token["reread"]["high_confidence"] is False
    assert token["quality"]["ocr_min_score"] == "71"


def test_a_fractional_ocr_confidence_still_resolves():
    """Tesseract 5 reports fractional confidence ("95.297821"); it must parse, not fail.

    Tesseract 4 writes whole numbers, Tesseract 5 writes decimals, and both are the same
    reading. The gate parses with Decimal; a test that called int() on the score crashed
    on the newer engine while every behavioural assertion passed.
    """
    scores = ["96.1", "95.297821", "81.4", "85.0", "96.6"]

    def reread(box):
        return {"line_text": " ".join(word.text for word in layer),
                "words": [RasterWord(word.text, word.box, score)
                          for word, score in zip(layer, scores, strict=True)],
                "ocr_min_score": "81.4", "dpi": REREAD_DPI, "psm": "7", "language": "fra",
                "language_installed": True, "crop_sha256": "0" * 64, "crop_base64": "AAAA"}

    layer, ocr = _fr_tokens("da", "71")
    image, png, raw = _page(_clean_pdf())
    result = PDFVisualFidelity().compare(image, png, raw, 1, layer, ocr, reread=reread)
    token = next(region for region in result["regions"] if region["extracted_text"] == "dû")
    assert token["reread"]["status"] == "agrees"
    assert token["reread"]["token_text"] == "dû"
    assert Decimal(token["reread"]["ocr_min_score"]) >= 85
    assert token["reread"]["ocr_min_score"] == "95.297821"
    assert token["state"] == "not_assessed"
    assert token["reason"] == "higher_resolution_reading_agrees"


def test_an_unavailable_reread_leaves_the_token_unverified():
    """No second reading available: the verdict falls back to the honest refusal."""
    layer, ocr = _fr_tokens("da", "71")
    image, png, raw = _page(_clean_pdf())
    result = PDFVisualFidelity().compare(image, png, raw, 1, layer, ocr, reread=lambda box: None)
    token = next(region for region in result["regions"] if region["extracted_text"] == "dû")
    assert token["state"] == "representation_conflict"
    assert token["reread"]["status"] == "unavailable"
    assert token["reread"]["reason"] == "line_reread_unavailable"
    page = {"layer_text": " ".join(word.text for word in layer), "regions": result["regions"],
            "vector_geometry_supported": True}
    assessment = select_visual_assessment(page, FR_QUOTE)
    assert assessment["state"] == "ocr_unreliable"
    assert assessment["reason"] == "single_token_reading_uncertain"
