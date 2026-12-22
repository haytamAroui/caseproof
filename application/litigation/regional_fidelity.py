"""Pure application-supplied regional fidelity selection, never page-wide approval."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from application.litigation.ocr_quality_gate import assess_ocr_passage_quality
from application.litigation.representation_normalization import HIGH_CONFIDENCE_SCORE, normalize_region


def _confidence(region: dict[str, Any]) -> Decimal | None:
    quality = region.get('quality')
    if not isinstance(quality, dict):
        return None
    try:
        return Decimal(str(quality.get('ocr_min_score')))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _lone_uncertain(conflicts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The single disagreeing token whose reading is not the OCR's own statement.

    One unconfirmed token inside a quotation says something about the OCR, not about
    the document. Two disagreeing tokens, a reading the OCR made with high confidence,
    or an edit candidate all remain a representation conflict. Both states keep the
    quotation from being certified, so this changes the reason and the reviewer's next
    step, never a verdict.
    """
    if len(conflicts) != 1:
        return None
    region = conflicts[0]
    if region.get('edit_candidate'):
        return None
    # A contradiction the better reading confirmed is evidence about the document, not
    # an uncertain reading of it.
    if region.get('reason') == 'higher_resolution_reading_disagrees':
        return None
    score = _confidence(region)
    if score is None or score >= HIGH_CONFIDENCE_SCORE:
        return None
    return region


def select_visual_assessment(page: dict[str, Any] | None, quote: str | None) -> dict[str, Any]:
    result: dict[str, Any] = {'state': 'not_assessed', 'performed': page is not None,
                             'reason': 'visual_not_run', 'regions': [],
                             'human_confirmation_required': True,
                             'calibration_status': 'not_available', 'quote': quote}
    if page is None:
        return result
    if page.get('error'):
        result['reason'] = page['error']
        return result
    if not quote:
        layer = page.get('layer_text', '')
        if not layer:
            quality = assess_ocr_passage_quality(page)
            result['ocr_quality'] = quality
            if quality['basis'] == 'reliable_ocr_scan' and quality['eligible_for_decision1']:
                result['state'] = 'not_assessed'
                result['reason'] = 'reliable_ocr_scan_requires_human_confirmation'
                context = page.get('page_context')
                if context:
                    result['regions'] = [context]
                result['anchor_scope'] = 'page_context_only'
                return result
            if (
                page.get('visual_text') is not None
                or page.get('page_context') is not None
                or page.get('schema') == 'caseproof.visual-page.v2'
            ):
                result['state'] = 'ocr_unreliable'
                result['reason'] = 'unreliable_ocr_scan'
                context = page.get('page_context')
                if context:
                    result['regions'] = [context]
                    result['anchor_scope'] = 'page_context_only'
                return result
        result['reason'] = 'citation_has_no_anchored_quotation'
        # Page-wide candidates are context only, never evidence about this quote.
        result['page_candidate_count'] = sum(r['state'] != 'not_assessed' for r in page['regions'])
        return result
    layer = page.get('layer_text', '')
    if not layer:
        result['reason'] = 'scan_without_independent_text_layer'
        result['state'] = 'ocr_unreliable'
        context = page.get('page_context')
        if context:
            result['regions'] = [context]
            result['anchor_scope'] = 'page_context_only'
        else:
            result['reason'] = 'scan_context_unavailable_or_over_budget'
        return result
    if len(layer) > 4000:
        result['reason'] = 'layer_alignment_budget_exceeded'
        return result
    normalized = normalize_region(layer)
    needle = normalize_region(quote).text
    starts = []
    cursor = 0
    while needle and (offset := normalized.text.find(needle, cursor)) >= 0:
        starts.append(offset)
        cursor = offset + 1
    if len(starts) != 1:
        result['reason'] = 'quotation_missing_or_ambiguous_in_layer'
        return result
    start = normalized.raw_ranges[starts[0]][0]
    end = normalized.raw_ranges[starts[0]+len(needle)-1][1]
    selected = [r for r in page['regions'] if r['text_start'] < end and start < r['text_end']]
    if not selected or min(r['text_start'] for r in selected) > start or max(r['text_end'] for r in selected) < end:
        result['reason'] = 'region_budget_or_alignment_gap'
        return result
    conflicts = [r for r in selected if r['state'] == 'representation_conflict']
    lone = _lone_uncertain(conflicts)
    if lone is not None:
        demoted = {**lone, 'state': 'ocr_unreliable', 'reason': 'single_token_reading_uncertain'}
        selected = [demoted if r is lone else r for r in selected]
    result['regions'] = selected
    result['raw_span'] = [start,end]
    result['reason'] = 'uncalibrated_agreement'
    if lone is not None:
        result.update(state='ocr_unreliable', reason='single_token_reading_uncertain')
    elif conflicts:
        result.update(state='representation_conflict', reason='regional_representation_conflict')
    elif any(r['state'] == 'ocr_unreliable' for r in selected):
        result.update(state='ocr_unreliable', reason='regional_ocr_unreliable')
    elif not page.get('vector_geometry_supported'):
        result['reason'] = 'unsupported_vector_geometry'
    return result
