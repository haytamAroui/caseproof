"""Bounded dual-view PDF adapter. Source parsing binaries use the OCR sandbox.

Observations are candidates, not proof of deletion/acceptance or calibrated
accuracy. Unsupported geometry/low quality remains explicit and reviewable.
"""
from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import shutil
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from typing import Any

from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]
from PIL import Image
from pypdf import PdfReader
from pypdf.generic import ContentStream

from application.capacity_envelope import CAPACITY_POLICY, MAX_PDF_PAGES
from application.litigation.representation_normalization import NORMALIZATION, normalize_region
from infrastructure.parsers.pdf_ocr import RASTER_DPI, OCRUnavailable, _run, parse_tsv
from infrastructure.parsers.visual_edit_candidates import has_midline_candidate

ENGINE = "caseproof-dual-view-v2"
MAX_REGIONS = int(CAPACITY_POLICY["max_visual_regions_per_page"])
# A reading at or above this confidence is the OCR's own statement about the glyphs;
# below it, a single disagreeing token is recorded as uncertain instead of a conflict.
HIGH_CONFIDENCE_SCORE = 85
MAX_PAGE_CROP_BYTES = int(CAPACITY_POLICY["max_visual_crop_bytes"])


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class RasterWord:
    text: str
    box: tuple[int, int, int, int]
    score: str | None = None


def overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def overlap_area(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    return width * height if width > 0 and height > 0 else 0


_GLUED_AFTER = r".,;:!?…·»”’)\]"
_GLUED_BEFORE = r"«“‘(\["


def join_reading(words: list['RasterWord']) -> str:
    """One reading's words as a reader sees them: punctuation keeps no gap.

    The OCR may deliver a period as its own token or glue a colon to the previous
    word. That is a token boundary, not a different character, so the joined
    reading must not turn it into a space the page does not show.
    """
    text = ''
    for word in words:
        piece = word.text
        if not text:
            text = piece
        elif piece[:1] and piece[:1] in _GLUED_AFTER:
            text += piece
        elif text[-1:] and text[-1:] in _GLUED_BEFORE:
            text += piece
        else:
            text += ' ' + piece
    return text


def characters_only(text: str) -> str:
    """The characters of a reading in order; whitespace is a token boundary.

    Two readings that carry the same characters in the same order read the same
    glyphs, however the OCR happened to split them into tokens. Any changed
    character, digit or separator still differs here, so this never hides a
    difference in what the page says.
    """
    return ''.join(normalize_region(text).text.split())


def assign_ocr_words(layer: list['RasterWord'], ocr: list['RasterWord']) -> list[list['RasterWord']]:
    """Give every OCR word to exactly the layer word it overlaps most.

    Joining every overlapping OCR word (the previous rule) attached a neighbour's
    text to a word whose box merely touched it, which reads as a disagreement
    between two identical readings.
    """
    owner: dict[int, list['RasterWord']] = {index: [] for index in range(len(layer))}
    best: dict[int, tuple[int, int]] = {}
    for index, word in enumerate(ocr):
        for position, candidate in enumerate(layer):
            area = overlap_area(candidate.box, word.box)
            if area <= 0:
                continue
            current = best.get(index)
            if current is None or area > current[0]:
                best[index] = (area, position)
    for index in sorted(best, key=lambda i: (ocr[i].box[1], ocr[i].box[0])):
        owner[best[index][1]].append(ocr[index])
    return [owner[index] for index in range(len(layer))]


def _vector_lines(raw: bytes, page_number: int, width: int, height: int) -> tuple[list[tuple[int, int, int, int]], bool]:
    """Read painted line segments, never interpret every line as a deletion.

    Only untransformed axis-aligned pages are supported. Form XObjects,
    clipping, transparency, nonstandard rendering and annotations require review.
    """
    reader = PdfReader(io.BytesIO(raw), strict=True)
    page = reader.pages[page_number - 1]
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    if (page.rotation or list(page.cropbox) != list(page.mediabox)
            or float(page.mediabox.left) or float(page.mediabox.bottom)
            or not 0 < w <= 2400 or not 0 < h <= 3200):
        return [], False
    contents = page.get_contents()
    if contents is None or len(contents.get_data()) > 2_000_000:
        return [], False
    operations = ContentStream(contents, reader).operations
    if len(operations) > 20_000:
        return [], False
    lines: list[tuple[int, int, int, int]] = []
    pending: list[tuple[float, float, float, float]] = []
    point: tuple[float, float] | None = None
    supported = not bool(page.get('/Annots'))
    transformed = False
    transform_stack = []
    for operands, operator in operations:
        if operator == b'q':
            transform_stack.append(transformed)
        elif operator == b'Q':
            transformed = transform_stack.pop() if transform_stack else True
        elif operator == b'cm':
            transformed = transformed or [float(v) for v in operands] != [1, 0, 0, 1, 0, 0]
        elif operator in (b'Do', b'W', b'W*', b'gs'):
            supported = False
        elif operator == b'Tr' and operands and int(operands[0]) != 0:
            supported = False
        elif operator == b'm':
            point = (float(operands[0]), float(operands[1]))
        elif operator == b'l' and point:
            end = (float(operands[0]), float(operands[1]))
            if transformed:
                supported = False
            else:
                pending.append((*point, *end))
            point = end
        elif operator in (b'S', b's', b'B', b'B*', b'b', b'b*'):
            for x1, y1, x2, y2 in pending:
                values = (x1 * width / w, (h-y1) * height/h, x2 * width/w, (h-y2)*height/h)
                if all(math.isfinite(v) for v in values):
                    lines.append((round(values[0]), round(values[1]), round(values[2]), round(values[3])))
            pending = []
            point = None
        elif operator in (b'n', b'f', b'f*'):
            pending = []
            point = None
    return lines, supported


def _line_over_word(line: tuple[int, int, int, int], box: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = line
    left, top, right, bottom = box
    coverage = max(0, min(max(x1, x2), right) - max(min(x1, x2), left))
    y = (y1 + y2) / 2
    return (coverage >= (right-left) * .65 and abs(y1-y2) <= (bottom-top)*.65
            and top+(bottom-top)*.2 <= y <= top+(bottom-top)*.8)


def _layer_words(xml: bytes, width: int, height: int) -> list[RasterWord]:
    if len(xml) > 1_000_000:
        raise OCRUnavailable('visual_layer_budget')
    tree = fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    pages = [node for node in tree.iter() if node.tag.rsplit('}', 1)[-1] == 'page']
    if len(pages) != 1:
        raise OCRUnavailable('visual_layer_page')
    page = pages[0]
    pw, ph = float(page.attrib['width']), float(page.attrib['height'])
    if not 0 < pw < 5000 or not 0 < ph < 6500:
        raise OCRUnavailable('visual_layer_dimensions')
    words = []
    for node in page.iter():
        if node.tag.rsplit('}', 1)[-1] != 'word':
            continue
        coords = [float(node.attrib[k]) for k in ('xMin', 'yMin', 'xMax', 'yMax')]
        if not all(math.isfinite(c) for c in coords):
            raise OCRUnavailable('visual_layer_coordinates')
        box = (max(0, int(coords[0]*width/pw)), max(0, int(coords[1]*height/ph)),
               min(width, math.ceil(coords[2]*width/pw)), min(height, math.ceil(coords[3]*height/ph)))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        text = node.text or ''
        if len(text) > 4000:
            raise OCRUnavailable('visual_word_budget')
        words.append(RasterWord(text, box))
        if len(words) > 20_000:
            raise OCRUnavailable('visual_word_count')
    return words


class PDFVisualFidelity:
    """No network or models; independent text and image paths for every PDF type."""

    def inspect(self, raw: bytes, *, original_sha256: str, page_number: int) -> dict[str, Any]:
        if digest(raw) != original_sha256:
            raise ValueError('visual_original_hash_mismatch')
        if not raw.startswith(b'%PDF-') or not 0 < len(raw) <= int(CAPACITY_POLICY["max_visual_original_bytes"]) or not 1 <= page_number <= MAX_PDF_PAGES:
            raise OCRUnavailable('visual_input_budget')
        # Capture the exact CropBox basis that the rasterizer uses. A raster
        # without trustworthy origin, rotation and UserUnit is never projected.
        try:
            pdf_page = PdfReader(io.BytesIO(raw), strict=True).pages[page_number - 1]
            box, media = pdf_page.cropbox, pdf_page.mediabox
            crop = [float(box.left), float(box.bottom), float(box.right), float(box.top)]
            mediabox = [float(media.left), float(media.bottom), float(media.right), float(media.top)]
            rotation = int(pdf_page.rotation) % 360
            user_unit = float(pdf_page.get('/UserUnit', 1))
            if (rotation not in (0, 90, 180, 270)
                    or not all(math.isfinite(v) and abs(v) <= 100000 for v in crop + mediabox)
                    or not 0 < user_unit <= 75
                    or crop[0] < mediabox[0] or crop[1] < mediabox[1]
                    or crop[2] > mediabox[2] or crop[3] > mediabox[3]
                    or crop[2] <= crop[0] or crop[3] <= crop[1]):
                raise ValueError("unsupported page box")
        except (ValueError, IndexError, TypeError, KeyError):
            raise OCRUnavailable('visual_page_geometry_unassessed') from None
        provenance = {'crop_box': crop, 'rotation': rotation,
                      'user_unit': user_unit, 'cropbox_rasterized': True}
        binaries = {name: shutil.which(name) for name in ('pdftoppm', 'pdftotext', 'tesseract')}
        if not all(binaries.values()):
            raise OCRUnavailable('visual_binaries_missing')
        with tempfile.TemporaryDirectory(prefix='caseproof-visual-') as directory:
            root = Path(directory)
            source, prefix = root/'source.pdf', root/'page'
            source.write_bytes(raw)
            _run([str(binaries['pdftoppm']), '-f', str(page_number), '-l', str(page_number),
                  '-singlefile', '-cropbox', '-r', str(RASTER_DPI), '-png', str(source), str(prefix)], timeout=12)
            png = prefix.with_suffix('.png').read_bytes()
            if len(png) > 12*1024*1024:
                raise OCRUnavailable('visual_raster_budget')
            with Image.open(io.BytesIO(png)) as opened:
                if not 0 < opened.width <= 5000 or not 0 < opened.height <= 6500 or opened.width*opened.height > 16_000_000:
                    raise OCRUnavailable('visual_raster_dimensions')
                image = opened.convert('RGB')
            _run([str(binaries['pdftotext']), '-f', str(page_number), '-l', str(page_number),
                  '-bbox', str(source), str(root/'layer.xml')], timeout=12)
            # Poppler emits a fixed XHTML doctype. Strip this known declaration;
            # all remaining DTD/entities are rejected by defusedxml.
            xml = (root/'layer.xml').read_bytes()
            xml = xml.replace(b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">', b'')
            layer = _layer_words(xml, image.width, image.height)
            _run([str(binaries['tesseract']), str(prefix.with_suffix('.png')), str(prefix),
                  '-l', 'nld+fra+eng', 'tsv'], timeout=20)
            ocr = [RasterWord(w.text, (w.left, w.top, w.left+w.width, w.top+w.height), w.confidence)
                   for w in parse_tsv(prefix.with_suffix('.tsv').read_bytes(), width=image.width, height=image.height)]
        # Layer bounding boxes on cropped pages may retain the MediaBox
        # basis. Do not combine incompatible representations as a match.
        if crop != mediabox:
            layer = []
        result = self.compare(image, png, raw, page_number, layer, ocr)
        result['raster_provenance'] = provenance
        for region in [*result.get('regions', []), *([result['page_context']] if result.get('page_context') else [])]:
            region['raster_provenance'] = provenance
        return result

    def compare(self, image: Image.Image, png: bytes, raw: bytes, page_number: int,
                layer: list[RasterWord], ocr: list[RasterWord]) -> dict[str, Any]:
        lines, vector_supported = _vector_lines(raw, page_number, image.width, image.height)
        regions = []
        representation_id = digest((digest(raw) + str(page_number) + ENGINE + NORMALIZATION +
                                    os.getenv('CASEPROOF_OCR_BUILD', 'unrecorded') +
                                    ' '.join(w.text for w in layer)).encode())
        crop_bytes = 0
        # Include layer-only words too: invisible text is exactly a split-view risk.
        targets = layer or ocr
        assigned = assign_ocr_words(layer, ocr) if layer else []
        # Do the two readings carry the same characters, in the same order, for this
        # page? If they do, a word-level mismatch is a token boundary, not a different
        # reading. If they do not, the per-word mismatch below is a real disagreement.
        same_characters = bool(layer and ocr) and (
            characters_only(' '.join(w.text for w in layer))
            == characters_only(' '.join(w.text for w in ocr)))
        position = 0
        entries: list[dict[str, Any]] = []
        for index, word in enumerate(targets[:MAX_REGIONS]):
            matches = assigned[index] if layer else [word]
            visual = join_reading(matches)
            score = min((Decimal(w.score or '-1') for w in matches), default=Decimal(-1))
            vector_edit = any(_line_over_word(line, word.box) for line in lines)
            word_budget = (word.box[2]-word.box[0])*(word.box[3]-word.box[1]) <= 256_000
            pixel_edit = has_midline_candidate(image, word.box) if word_budget else False
            edit = vector_edit or pixel_edit
            normalized = normalize_region(word.text).text
            # A word the OCR merged into a neighbour's token has no reading of its own.
            # That is a token boundary only when the page's characters agree.
            missing_reading = not visual and not same_characters
            # A token the OCR merged into a neighbour has no confidence of its own;
            # only an actual reading can be low quality.
            low_quality = bool(matches) and score < 60
            agreement = bool(layer and (same_characters or (
                visual and normalize_region(visual).text == normalized)))
            entries.append({'word': word, 'matches': matches, 'visual': visual, 'score': score,
                            'vector_edit': vector_edit, 'word_budget': word_budget,
                            'pixel_edit': pixel_edit, 'edit': edit, 'missing_reading': missing_reading,
                            'low_quality': low_quality, 'agreement': agreement,
                            'normalized': normalized})
        # One unconfirmed token is a statement about the OCR, not about the document.
        # A single disagreeing token whose reading is not high-confidence is recorded as
        # an unreliable reading with its own reason; two disagreeing tokens, or one the
        # OCR read with high confidence, remain a representation conflict. Neither state
        # certifies a page: an unverified token and a conflict both keep the citation
        # from passing, and neither is turned into a match.
        disagreeing = [index for index, entry in enumerate(entries)
                       if layer and not entry['agreement'] and not entry['edit']]
        lone_uncertain = (len(disagreeing) == 1
                          and entries[disagreeing[0]]['score'] < HIGH_CONFIDENCE_SCORE)
        for index, entry in enumerate(entries):
            word, matches, visual = entry['word'], entry['matches'], entry['visual']
            score, edit = entry['score'], entry['edit']
            vector_edit, pixel_edit = entry['vector_edit'], entry['pixel_edit']
            word_budget, missing_reading = entry['word_budget'], entry['missing_reading']
            low_quality, agreement = entry['low_quality'], entry['agreement']
            normalized = entry['normalized']
            uncertain = lone_uncertain and index in disagreeing
            reason = ('painted_line_candidate' if vector_edit else 'pixel_line_candidate' if pixel_edit
                      else 'word_pixel_budget' if not word_budget else 'no_visual_text' if missing_reading
                      else 'low_ocr_quality' if low_quality
                      else 'single_token_reading_uncertain' if uncertain
                      else 'text_disagreement' if layer and not agreement else 'uncalibrated_agreement' if layer
                      else 'scan_without_independent_text_layer')
            status = ('representation_conflict' if edit
                      else 'ocr_unreliable' if (not word_budget or missing_reading or low_quality or uncertain)
                      else 'representation_conflict' if layer and not agreement
                      else 'not_assessed')
            left, top, right, bottom = word.box
            pad = 6
            bounds = (max(0,left-pad),max(0,top-pad),min(image.width,right+pad),min(image.height,bottom+pad))
            out = io.BytesIO()
            image.crop(bounds).save(out, format='PNG', optimize=False)
            crop = out.getvalue()
            crop_bytes += len(crop)
            if crop_bytes > MAX_PAGE_CROP_BYTES:
                break
            record = {'original_sha256': digest(raw), 'representation_id': representation_id, 'page_number': page_number,
                      'text_start': position, 'text_end': position + len(word.text),
                      'page_image_sha256': digest(png), 'bbox': list(bounds), 'word_bbox': list(word.box),
                      'coordinate_basis': 'raster_pixels_top_left_150dpi',
                      'image_size': [image.width,image.height], 'dpi': RASTER_DPI,
                      'extracted_text': word.text if layer else '', 'visual_text': visual,
                      'normalization_version': NORMALIZATION,
                      'normalized_extracted': normalized if layer else '',
                      'normalized_visual': normalize_region(visual).text,
                      'state': status, 'reason': reason, 'edit_candidate': edit,
                      'quality': {'ocr_min_score': str(score), 'text_agreement': agreement,
                                  'calibration_status': 'not_available', 'probability': None},
                      'detector': ENGINE, 'runtime_image': os.getenv('CASEPROOF_OCR_BUILD', 'unrecorded'),
                      'pypdf_version': version('pypdf'),
                      'vector_geometry_supported': vector_supported,
                      'crop_sha256': digest(crop), 'crop_base64': base64.b64encode(crop).decode()}
            record['region_id'] = digest(str((representation_id,page_number,word.box,word.text,ENGINE)).encode())
            regions.append(record)
            position += len(word.text) + 1
        context: dict[str, Any] | None = None
        if not layer and len(png) <= MAX_PAGE_CROP_BYTES:
            context = {'region_id': digest((representation_id + ':page-context:' + digest(png)).encode()),
                       'original_sha256': digest(raw), 'representation_id': representation_id,
                       'page_number': page_number, 'page_image_sha256': digest(png),
                       'bbox': [0, 0, image.width, image.height],
                       'coordinate_basis': 'raster_pixels_top_left_150dpi',
                       'image_size': [image.width, image.height], 'dpi': RASTER_DPI,
                       'extracted_text': '', 'visual_text': ' '.join(w.text for w in ocr)[:4000],
                       'text_context_partial': len(' '.join(w.text for w in ocr)) > 4000,
                       'state': 'ocr_unreliable', 'reason': 'page_context_only_no_text_layer',
                       'anchor_scope': 'page_context_only', 'detector': ENGINE,
                       'runtime_image': os.getenv('CASEPROOF_OCR_BUILD', 'unrecorded'),
                       'crop_sha256': digest(png), 'crop_base64': base64.b64encode(png).decode()}
        return {'schema': 'caseproof.visual-page.v2', 'engine': ENGINE,
                'runtime_image': os.getenv('CASEPROOF_OCR_BUILD', 'unrecorded'),
                'pypdf_version': version('pypdf'), 'normalization_version': NORMALIZATION,
                'original_sha256': digest(raw), 'page_number': page_number,
                'representation_id': representation_id,
                'layer_text': ' '.join(w.text for w in layer),
                'visual_text': ' '.join(w.text for w in ocr),
                'regions': regions, 'page_context': context, 'processed_words': len(regions), 'total_words': len(targets),
                'complete': len(regions) == len(targets) and bool(targets),
                'vector_geometry_supported': vector_supported,
                'limitations': ['Candidate review only; no calibrated acceptance or legal interpretation.',
                                'Insertions, handwriting, complex graphics and blur may be undetected.',
                                'Agreement between views is not evidence of authenticity.']}
