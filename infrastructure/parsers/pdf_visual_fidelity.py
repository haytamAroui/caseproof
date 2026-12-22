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
import re
import shutil
import tempfile
from collections.abc import Callable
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
from application.litigation.representation_normalization import (
    HIGH_CONFIDENCE_SCORE,
    NORMALIZATION,
    normalize_region,
)
from infrastructure.parsers.pdf_ocr import RASTER_DPI, OCRUnavailable, _run, parse_tsv
from infrastructure.parsers.visual_edit_candidates import has_midline_candidate

ENGINE = "caseproof-dual-view-v2"
MAX_REGIONS = int(CAPACITY_POLICY["max_visual_regions_per_page"])
# A better reading, never a weaker rule: an uncertain token is re-read at this
# resolution, at most this many tokens per page.
REREAD_DPI = 400
REREAD_LIMIT = 8
REREAD_MAX_PIXELS = 400_000
# Reasons a better reading can settle: a token the 150 dpi pass read differently, could
# not read, or read poorly. A painted line is in the pixels, so a re-read cannot fix it.
REREAD_REASONS = ('text_disagreement', 'no_visual_text', 'low_ocr_quality')
# The single second read: French model, one line per crop. Never a loop over modes.
REREAD_LANGUAGE = 'fra'
REREAD_PSM = '7'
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


def join_reading(words: list[RasterWord]) -> str:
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
    """The characters of a reading in order, preserving digit-group boundaries.

    OCR whitespace wobble around punctuation and letters is ignored, but a space
    between two digits is preserved (collapsed to a single space) so "10 50" never
    matches "105 0" and "2 500" never matches "25 00".
    """
    normalized = normalize_region(text).text
    compact = re.sub(r"(?<!\d)\s+|\s+(?!\d)", "", normalized)
    return re.sub(r"\s+", " ", compact)


def assign_ocr_words(layer: list[RasterWord], ocr: list[RasterWord]) -> list[list[RasterWord]]:
    """Give every OCR word to exactly the layer word it overlaps most.

    Joining every overlapping OCR word (the previous rule) attached a neighbour's
    text to a word whose box merely touched it, which reads as a disagreement
    between two identical readings.
    """
    owner: dict[int, list[RasterWord]] = {index: [] for index in range(len(layer))}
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


TESSDATA_DIRS = ('/usr/share/tesseract-ocr/5/tessdata', '/usr/share/tesseract-ocr/4.00/tessdata',
                 '/usr/share/tessdata', '/usr/local/share/tessdata')


def language_installed(language: str = REREAD_LANGUAGE) -> bool:
    """Is the language model present in the same OCR environment as the app?

    The OCR worker image installs tesseract-ocr-fra; this check records whether the
    model a re-read needs is actually there, so a missing model is a stated reason
    rather than a silent refusal.
    """
    roots = []
    prefix = os.getenv('TESSDATA_PREFIX')
    if prefix:
        roots += [Path(prefix), Path(prefix) / 'tessdata']
    roots += [Path(root) for root in TESSDATA_DIRS]
    return any((root / f'{language}.traineddata').is_file() for root in roots)


def line_groups(words: list[RasterWord]) -> list[list[RasterWord]]:
    """Group layer words into visual lines, so a re-read can crop a whole line."""
    lines: list[list[RasterWord]] = []
    for word in sorted(words, key=lambda w: (w.box[1], w.box[0])):
        top, bottom = word.box[1], word.box[3]
        for line in lines:
            line_top = min(w.box[1] for w in line)
            line_bottom = max(w.box[3] for w in line)
            overlap = min(bottom, line_bottom) - max(top, line_top)
            if overlap > 0 and overlap * 2 >= min(bottom - top, line_bottom - line_top):
                line.append(word)
                break
        else:
            lines.append([word])
    return lines


def reread_line(binaries: dict[str, str | None], source: Path, root: Path, page_number: int,
                line_box: tuple[int, int, int, int], width: int, height: int,
                scale: float, *, run_binary: Callable[..., None] | None = None) -> dict[str, Any] | None:
    """One blind second reading of the line that holds an uncertain token.

    Rendered from the original PDF at 400 dpi, never an upscaled capture, so a page that
    is itself a low-definition scan gains nothing and stays unverified. The crop carries
    the neighbouring words and a small margin, and the French model reads it in a
    single-line page mode. The expected text is never given to the OCR.
    """
    margin = 8
    left = max(0, int(line_box[0] * scale) - margin)
    top = max(0, int(line_box[1] * scale) - margin)
    right = min(int(width * scale), int(line_box[2] * scale) + margin)
    bottom = min(int(height * scale), int(line_box[3] * scale) + margin)
    if right <= left or bottom <= top or (right - left) * (bottom - top) > REREAD_MAX_PIXELS:
        return None
    prefix = root / f'reread-{page_number}-{left}-{top}'
    try:
        (run_binary or _run)([str(binaries['pdftoppm']), '-f', str(page_number), '-l', str(page_number),
              '-singlefile', '-cropbox', '-r', str(REREAD_DPI), '-x', str(left), '-y', str(top),
              '-W', str(right - left), '-H', str(bottom - top), '-png', str(source), str(prefix)],
             timeout=12)
        image_path = prefix.with_suffix('.png')
        if not image_path.exists():
            return None
        base = Path(str(prefix) + '-line')
        (run_binary or _run)([str(binaries['tesseract']), str(image_path), str(base), '-l', REREAD_LANGUAGE,
              '--psm', REREAD_PSM, 'tsv'], timeout=20)
        table = base.with_suffix('.tsv')
        if not table.exists():
            return None
        crop = image_path.read_bytes()
        words = parse_tsv(table.read_bytes(), width=right - left, height=bottom - top)
        # Report the reading in the page's own 150 dpi pixel basis.
        placed = [RasterWord(word.text, (int(word.left / scale) + int(left / scale),
                                         int(word.top / scale) + int(top / scale),
                                         int((word.left + word.width) / scale) + int(left / scale),
                                         int((word.top + word.height) / scale) + int(top / scale)),
                            word.confidence) for word in words]
        score = min((Decimal(word.score or '-1') for word in placed), default=Decimal(-1))
        return {'line_text': ' '.join(word.text for word in placed).strip(), 'words': placed,
                'ocr_min_score': str(score), 'dpi': REREAD_DPI, 'psm': REREAD_PSM,
                'language': REREAD_LANGUAGE, 'language_installed': language_installed(),
                'crop_sha256': digest(crop), 'crop_base64': base64.b64encode(crop).decode()}
    except (OCRUnavailable, OSError, ValueError):
        return None


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (ArithmeticError, TypeError, ValueError):
        return Decimal(-1)


def _score(region: dict[str, Any]) -> Decimal:
    quality = region.get('quality')
    return _decimal(quality.get('ocr_min_score')) if isinstance(quality, dict) else Decimal(-1)


def apply_reread(regions: list[dict[str, Any]], lines: list[dict[str, Any] | None],
                 reread: Callable[..., dict[str, Any] | None]) -> None:
    """One second reading for each uncertain token, and a match only when it agrees.

    A token is a candidate when its 150 dpi reading disagrees with the page's own text,
    could not be read, or was read below high confidence. The line is read blind and
    compared afterwards: the token and its neighbours must carry the page's own
    characters, and the token's own reading must be the OCR's high-confidence statement.
    Both readings stay in the trace, with the crop; anything else stays unverified.
    """
    used = 0
    for index, region in enumerate(regions):
        if used >= REREAD_LIMIT:
            return
        if region.get('reason') not in REREAD_REASONS or region.get('edit_candidate'):
            continue
        if _score(region) >= HIGH_CONFIDENCE_SCORE:
            continue
        context = lines[index] if index < len(lines) else None
        if not context:
            continue
        used += 1
        attempt = reread(context['box'])
        if attempt is None:
            region['reread'] = {'dpi': REREAD_DPI, 'psm': REREAD_PSM, 'language': REREAD_LANGUAGE,
                                'status': 'unavailable', 'reason': 'line_reread_unavailable'}
            continue
        expected = characters_only(' '.join(word.text for word in context['words']))
        line_agrees = bool(attempt['line_text']) and characters_only(attempt['line_text']) == expected
        assigned = assign_ocr_words(context['words'], attempt['words'])
        matches = assigned[context['index']] if context['index'] < len(assigned) else []
        token_text = join_reading(matches)
        token_score = min((_decimal(word.score) for word in matches), default=Decimal(-1))
        token_agrees = bool(token_text) and (
            normalize_region(token_text).text == normalize_region(region['extracted_text']).text)
        high = token_score >= HIGH_CONFIDENCE_SCORE
        resolved = bool(line_agrees and token_agrees and high)
        # A better reading that still contradicts the page's text is evidence about the
        # document, not an OCR wobble, so it keeps the conflict and says why.
        contradicts = bool(token_text) and high and not token_agrees
        region['reread'] = {'dpi': attempt['dpi'], 'psm': attempt['psm'], 'language': attempt['language'],
                            'language_installed': attempt.get('language_installed'),
                            'line_text': attempt['line_text'], 'line_agreement': line_agrees,
                            'token_text': token_text, 'ocr_min_score': str(token_score),
                            'high_confidence': high,
                            'crop_sha256': attempt['crop_sha256'], 'crop_base64': attempt['crop_base64'],
                            'status': 'agrees' if resolved else 'disagrees' if contradicts else 'unresolved'}
        if contradicts:
            region['reason'] = 'higher_resolution_reading_disagrees'
        if resolved:
            region['state'] = 'not_assessed'
            region['reason'] = 'higher_resolution_reading_agrees'
            region['quality'] = {**region.get('quality', {}), 'ocr_min_score': str(token_score),
                                 'text_agreement': True}


class PDFVisualFidelity:
    """No network or models; independent text and image paths for every PDF type."""

    def __init__(self, *, run_binary: Callable[..., None] | None = None):
        self._run_binary = run_binary

    def inspect(
        self,
        raw: bytes,
        *,
        original_sha256: str,
        page_number: int,
        original_sha256_override: str | None = None,
        page_number_override: int | None = None,
    ) -> dict[str, Any]:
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
            (self._run_binary or _run)([str(binaries['pdftoppm']), '-f', str(page_number), '-l', str(page_number),
                  '-singlefile', '-cropbox', '-r', str(RASTER_DPI), '-png', str(source), str(prefix)], timeout=12)
            png = prefix.with_suffix('.png').read_bytes()
            if len(png) > 12*1024*1024:
                raise OCRUnavailable('visual_raster_budget')
            with Image.open(io.BytesIO(png)) as opened:
                if not 0 < opened.width <= 5000 or not 0 < opened.height <= 6500 or opened.width*opened.height > 16_000_000:
                    raise OCRUnavailable('visual_raster_dimensions')
                image = opened.convert('RGB')
            (self._run_binary or _run)([str(binaries['pdftotext']), '-f', str(page_number), '-l', str(page_number),
                  '-bbox', str(source), str(root/'layer.xml')], timeout=12)
            # Poppler emits a fixed XHTML doctype. Strip this known declaration;
            # all remaining DTD/entities are rejected by defusedxml.
            xml = (root/'layer.xml').read_bytes()
            xml = xml.replace(b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">', b'')
            layer = _layer_words(xml, image.width, image.height)
            (self._run_binary or _run)([str(binaries['tesseract']), str(prefix.with_suffix('.png')), str(prefix),
                  '-l', 'nld+fra+eng', 'tsv'], timeout=20)
            ocr = [RasterWord(w.text, (w.left, w.top, w.left+w.width, w.top+w.height), w.confidence)
                   for w in parse_tsv(prefix.with_suffix('.tsv').read_bytes(), width=image.width, height=image.height)]
            # Layer bounding boxes on cropped pages may retain the MediaBox
            # basis. Do not combine incompatible representations as a match.
            if crop != mediabox:
                layer = []
            scale = REREAD_DPI / RASTER_DPI

            def reread(box: tuple[int, int, int, int]) -> dict[str, Any] | None:
                return reread_line(binaries, source, root, page_number, box,
                                   image.width, image.height, scale, run_binary=self._run_binary)

            # The re-read renders from the same source file, so it runs while the
            # temporary copy still exists.
            result = self.compare(
                image,
                png,
                raw,
                page_number,
                layer,
                ocr,
                reread=reread,
                original_sha256_override=original_sha256_override,
                page_number_override=page_number_override,
            )
        result['raster_provenance'] = provenance
        for region in [*result.get('regions', []), *([result['page_context']] if result.get('page_context') else [])]:
            region['raster_provenance'] = provenance
        return result

    def compare(
        self,
        image: Image.Image,
        png: bytes,
        raw: bytes,
        page_number: int,
        layer: list[RasterWord],
        ocr: list[RasterWord],
        reread: Callable[..., dict[str, Any] | None] | None = None,
        *,
        original_sha256_override: str | None = None,
        page_number_override: int | None = None,
    ) -> dict[str, Any]:
        lines, vector_supported = _vector_lines(raw, page_number, image.width, image.height)
        regions = []
        reported_sha = original_sha256_override or digest(raw)
        reported_page = page_number_override if page_number_override is not None else page_number
        representation_id = digest((reported_sha + str(reported_page) + ENGINE + NORMALIZATION +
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
        line_context: dict[int, dict[str, Any]] = {}
        if layer:
            for line in line_groups(layer):
                for line_index, member in enumerate(line):
                    line_context[id(member)] = {'words': line, 'index': line_index}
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
        for entry in entries:
            word, matches, visual = entry['word'], entry['matches'], entry['visual']
            score, edit = entry['score'], entry['edit']
            vector_edit, pixel_edit = entry['vector_edit'], entry['pixel_edit']
            word_budget, missing_reading = entry['word_budget'], entry['missing_reading']
            low_quality, agreement = entry['low_quality'], entry['agreement']
            normalized = entry['normalized']
            # This page-level pass reports what each token's reading supports. Whether a
            # lone unconfirmed token is a conflict or an unreliable reading depends on the
            # quotation being judged, so that decision belongs to
            # select_visual_assessment, which knows the selected regions.
            reason = ('painted_line_candidate' if vector_edit else 'pixel_line_candidate' if pixel_edit
                      else 'word_pixel_budget' if not word_budget else 'no_visual_text' if missing_reading
                      else 'low_ocr_quality' if low_quality
                      else 'text_disagreement' if layer and not agreement else 'uncalibrated_agreement' if layer
                      else 'scan_without_independent_text_layer')
            status = ('representation_conflict' if edit
                      else 'ocr_unreliable' if (not word_budget or missing_reading or low_quality)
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
            record = {'original_sha256': reported_sha, 'representation_id': representation_id, 'page_number': reported_page,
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
            record['region_id'] = digest(str((representation_id,reported_page,word.box,word.text,ENGINE)).encode())
            regions.append(record)
            position += len(word.text) + 1
        context: dict[str, Any] | None = None
        if not layer and len(png) <= MAX_PAGE_CROP_BYTES:
            context = {'region_id': digest((representation_id + ':page-context:' + digest(png)).encode()),
                       'original_sha256': reported_sha, 'representation_id': representation_id,
                       'page_number': reported_page, 'page_image_sha256': digest(png),
                       'bbox': [0, 0, image.width, image.height],
                       'coordinate_basis': 'raster_pixels_top_left_150dpi',
                       'image_size': [image.width, image.height], 'dpi': RASTER_DPI,
                       'extracted_text': '', 'visual_text': ' '.join(w.text for w in ocr)[:4000],
                       'text_context_partial': len(' '.join(w.text for w in ocr)) > 4000,
                       'state': 'ocr_unreliable', 'reason': 'page_context_only_no_text_layer',
                       'anchor_scope': 'page_context_only', 'detector': ENGINE,
                       'runtime_image': os.getenv('CASEPROOF_OCR_BUILD', 'unrecorded'),
                       'crop_sha256': digest(png), 'crop_base64': base64.b64encode(png).decode()}
        if callable(reread):
            reread_lines: list[dict[str, Any] | None] = []
            for entry in entries[:len(regions)]:
                line_entry = line_context.get(id(entry['word']))
                if not line_entry:
                    reread_lines.append(None)
                    continue
                line_words = line_entry['words']
                reread_lines.append({
                    'box': (min(w.box[0] for w in line_words), min(w.box[1] for w in line_words),
                            max(w.box[2] for w in line_words), max(w.box[3] for w in line_words)),
                    'words': line_words, 'index': line_entry['index']})
            apply_reread(regions, reread_lines, reread)
        return {'schema': 'caseproof.visual-page.v2', 'engine': ENGINE,
                'runtime_image': os.getenv('CASEPROOF_OCR_BUILD', 'unrecorded'),
                'pypdf_version': version('pypdf'), 'normalization_version': NORMALIZATION,
                'original_sha256': reported_sha, 'page_number': reported_page,
                'representation_id': representation_id,
                'layer_text': ' '.join(w.text for w in layer),
                'visual_text': ' '.join(w.text for w in ocr),
                'regions': regions, 'page_context': context, 'processed_words': len(regions), 'total_words': len(targets),
                'complete': len(regions) == len(targets) and bool(targets),
                'vector_geometry_supported': vector_supported,
                'limitations': ['Candidate review only; no calibrated acceptance or legal interpretation.',
                                'Insertions, handwriting, complex graphics and blur may be undetected.',
                                'Agreement between views is not evidence of authenticity.']}
