"""Pure deterministic OCR passage quality gate (zero LLM, ORM, or web imports).

Classifies a page's visual/OCR assessment strictly so high-confidence, complete,
non-conflicted OCR scans may reach advisory Decision-1 review while keeping
unreliable scans, edit candidates, truncated text, and missing provenance blocked.
A reliable OCR passage still requires human verification and is never promoted
to native text or exact literal match.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

MIN_RELIABLE_OCR_WORDS = 5
MIN_WORD_CONFIDENCE = Decimal("50")
MIN_ALNUM_WORD_CONFIDENCE = Decimal("70")
HIGH_CONFIDENCE_THRESHOLD = Decimal("75")
MIN_HIGH_CONFIDENCE_RATIO = Decimal("0.90")
MIN_MEDIAN_CONFIDENCE = Decimal("85")
MIN_ALNUM_CLEAN_RATIO = Decimal("0.85")
MAX_RELIABLE_OCR_CHARS = 4000

_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_STANDARD_PUNCT = frozenset(".,;:!?'\"«»“”()[]{}-–—/%€$+@#&*")


def _format_decimal(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _parse_score(region: Mapping[str, Any]) -> Decimal | None:
    quality = region.get("quality")
    if not isinstance(quality, Mapping):
        return None
    raw = quality.get("ocr_min_score")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        score = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not score.is_finite() or score < 0 or score > 100:
        return None
    return score


def _valid_bbox(region: Mapping[str, Any]) -> bool:
    bbox = region.get("bbox")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False
    coords: list[float] = []
    for item in bbox:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return False
        coords.append(float(item))
    x0, y0, x1, y1 = coords
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0:
        return False
    image_size = region.get("image_size")
    if image_size is not None:
        if not isinstance(image_size, (list, tuple)) or len(image_size) != 2:
            return False
        width, height = image_size
        if (
            isinstance(width, bool)
            or isinstance(height, bool)
            or not isinstance(width, (int, float))
            or not isinstance(height, (int, float))
            or width <= 0
            or height <= 0
        ):
            return False
        if x1 > float(width) or y1 > float(height):
            return False
    return True


def _median(scores: list[Decimal]) -> Decimal:
    ordered = sorted(scores)
    count = len(ordered)
    mid = count // 2
    if count % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal(2)


def _clean_ratio(text: str) -> Decimal:
    non_ws = [ch for ch in text if not ch.isspace()]
    if not non_ws:
        return Decimal("0")
    clean = sum(1 for ch in non_ws if ch.isalnum() or ch in _STANDARD_PUNCT)
    return Decimal(clean) / Decimal(len(non_ws))


def assess_ocr_passage_quality(page: Mapping[str, Any] | None) -> dict[str, Any]:
    """Assess whether a visual/OCR page meets strict Decision-1 advisory thresholds."""
    if page is None or not isinstance(page, Mapping) or page.get("error"):
        error_reason = (
            str(page.get("error"))
            if isinstance(page, Mapping) and page.get("error")
            else "page_not_processed"
        )
        return {
            "schema": "caseproof-ocr-quality-v1",
            "basis": "unavailable",
            "eligible_for_decision1": False,
            "word_count": 0,
            "median_confidence": None,
            "min_alnum_confidence": None,
            "high_confidence_ratio": None,
            "alnum_clean_ratio": None,
            "complete": False,
            "has_edit_candidate": False,
            "reasons": [error_reason],
            "human_verification_required": True,
        }

    raw_regions = page.get("regions")
    regions: list[Any] = raw_regions if isinstance(raw_regions, list) else []
    has_edit_candidate = any(
        isinstance(r, Mapping)
        and (bool(r.get("edit_candidate")) or r.get("state") == "representation_conflict")
        for r in regions
    )

    layer_text = str(page.get("layer_text") or "")
    if layer_text.strip():
        reasons: list[str] = []
        if has_edit_candidate:
            reasons.append("edit_candidate_present")
        if len(layer_text) > MAX_RELIABLE_OCR_CHARS:
            reasons.append("text_exceeds_budget")
        return {
            "schema": "caseproof-ocr-quality-v1",
            "basis": "native_text_layer",
            "eligible_for_decision1": not reasons,
            "word_count": len(regions),
            "median_confidence": None,
            "min_alnum_confidence": None,
            "high_confidence_ratio": None,
            "alnum_clean_ratio": None,
            "complete": bool(page.get("complete", True)),
            "has_edit_candidate": has_edit_candidate,
            "reasons": reasons,
            "human_verification_required": True,
        }

    # Scanned page without an independent text layer: fail closed unless every check passes.
    reasons = []
    original_sha = page.get("original_sha256")
    rep_id = page.get("representation_id")
    if (
        page.get("schema") != "caseproof.visual-page.v2"
        or not isinstance(original_sha, str)
        or _HEX_SHA256.fullmatch(original_sha) is None
        or not isinstance(rep_id, str)
        or not rep_id.strip()
    ):
        reasons.append("missing_visual_provenance")

    processed_words = page.get("processed_words")
    total_words = page.get("total_words")
    complete = (
        page.get("complete") is True
        and type(processed_words) is int
        and type(total_words) is int
        and processed_words == total_words
    )
    if not complete:
        reasons.append("ocr_page_incomplete")

    if has_edit_candidate:
        reasons.append("edit_candidate_present")

    visual_text = str(page.get("visual_text") or "").strip()
    if not visual_text or len(visual_text) > MAX_RELIABLE_OCR_CHARS:
        reasons.append("ocr_text_empty_or_truncated")

    all_scores: list[Decimal] = []
    alnum_scores: list[Decimal] = []
    invalid_region = False
    for region in regions:
        if not isinstance(region, Mapping) or not _valid_bbox(region):
            invalid_region = True
            continue
        score = _parse_score(region)
        if score is None:
            invalid_region = True
            continue
        all_scores.append(score)
        token_text = str(region.get("visual_text") or "")
        if any(ch.isalnum() for ch in token_text):
            alnum_scores.append(score)
    if invalid_region:
        reasons.append("invalid_ocr_geometry_or_score")

    median_conf: Decimal | None = None
    min_alnum_conf: Decimal | None = None
    high_ratio: Decimal | None = None
    clean_ratio: Decimal | None = _clean_ratio(visual_text) if visual_text else None

    if len(all_scores) < MIN_RELIABLE_OCR_WORDS or len(alnum_scores) < MIN_RELIABLE_OCR_WORDS:
        reasons.append("insufficient_ocr_words")

    if all_scores:
        median_conf = _median(all_scores)
        high_count = sum(1 for s in all_scores if s >= HIGH_CONFIDENCE_THRESHOLD)
        high_ratio = Decimal(high_count) / Decimal(len(all_scores))
        if min(all_scores) < MIN_WORD_CONFIDENCE:
            reasons.append("low_word_confidence")
        if median_conf < MIN_MEDIAN_CONFIDENCE:
            reasons.append("low_median_confidence")
        if high_ratio < MIN_HIGH_CONFIDENCE_RATIO:
            reasons.append("low_high_confidence_ratio")

    if alnum_scores:
        min_alnum_conf = min(alnum_scores)
        if min_alnum_conf < MIN_ALNUM_WORD_CONFIDENCE and "low_word_confidence" not in reasons:
            reasons.append("low_word_confidence")

    if clean_ratio is None or clean_ratio < MIN_ALNUM_CLEAN_RATIO:
        reasons.append("noisy_ocr_text")

    reliable = not reasons
    return {
        "schema": "caseproof-ocr-quality-v1",
        "basis": "reliable_ocr_scan" if reliable else "unreliable_ocr_scan",
        "eligible_for_decision1": reliable,
        "word_count": len(all_scores),
        "median_confidence": _format_decimal(median_conf) if median_conf is not None else None,
        "min_alnum_confidence": _format_decimal(min_alnum_conf) if min_alnum_conf is not None else None,
        "high_confidence_ratio": _format_decimal(high_ratio) if high_ratio is not None else None,
        "alnum_clean_ratio": _format_decimal(clean_ratio) if clean_ratio is not None else None,
        "complete": complete,
        "has_edit_candidate": has_edit_candidate,
        "reasons": reasons,
        "human_verification_required": True,
    }
