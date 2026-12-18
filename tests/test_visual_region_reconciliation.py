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

from PIL import Image

from infrastructure.parsers.pdf_visual_fidelity import PDFVisualFidelity, RasterWord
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


def test_one_low_confidence_misread_is_recorded_as_token_uncertainty():
    # The live FR case: the text layer says "dû", the raster read "da" at 71.
    layer = [RasterWord('Total', (100, 100, 140, 112)), RasterWord('dû', (145, 100, 165, 112))]
    ocr = [RasterWord('Total', (101, 100, 139, 112), '96'), RasterWord('da', (146, 100, 164, 112), '71')]
    regions = _states(_clean_pdf(), layer, ocr)
    # Never a conflict, and never a match: the token stays unverified, with its reason.
    assert [r['state'] for r in regions] == ['not_assessed', 'ocr_unreliable']
    assert regions[1]['reason'] == 'single_token_reading_uncertain'
    # The disagreement stays visible in the region row for the reviewer.
    assert regions[1]['extracted_text'] == 'dû'
    assert regions[1]['visual_text'] == 'da'
    assert regions[1]['quality']['text_agreement'] is False


def test_one_high_confidence_disagreement_is_still_a_representation_conflict():
    layer = [RasterWord('Total', (100, 100, 140, 112)), RasterWord('1.200,00', (145, 100, 205, 112))]
    ocr = [RasterWord('Total', (101, 100, 139, 112), '96'), RasterWord('1.900,00', (146, 100, 204, 112), '92')]
    regions = _states(_clean_pdf(), layer, ocr)
    assert regions[1]['state'] == 'representation_conflict'
    assert regions[1]['reason'] == 'text_disagreement'


def test_two_disagreeing_tokens_conflict_even_at_low_confidence():
    layer = [RasterWord('dû', (100, 100, 120, 112)), RasterWord('1.200,00', (145, 100, 205, 112))]
    ocr = [RasterWord('da', (101, 100, 119, 112), '71'), RasterWord('1.900,00', (146, 100, 204, 112), '66')]
    regions = _states(_clean_pdf(), layer, ocr)
    assert [r['state'] for r in regions] == ['representation_conflict', 'representation_conflict']
