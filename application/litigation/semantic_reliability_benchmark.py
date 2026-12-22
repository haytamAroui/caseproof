"""Dual-layer semantic reliability benchmark & scorer (PR #292).

Strictly separates:
1. `raw_ai_metrics`: unassisted Decision-1 accuracy, recall, false clears, abstentions,
   category accuracy, and FR/NL performance gaps.
2. `combined_with_safeguards_metrics`: effective warning coverage after advisory
   deterministic safeguards (`semantic_safeguards.py`), explicitly enumerating
   `safeguard_rescued_ai_misses` so deterministic guards never disguise raw model gaps.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION,
    RUBRIC_VERSION_V6,
    SourceRelevanceUnclear,
    parse_legal_decision_answers,
)
from application.litigation.semantic_safeguards import detect_semantic_safeguard

BENCHMARK_VERSION = "semantic-reliability-v1"
DEFAULT_MANIFEST_PATH = Path("tests/fixtures/semantic_reliability_v1/manifest.json")
BLIND_CLAIMS_MANIFEST_PATH = Path("tests/fixtures/blind_claims_v1/manifest.json")
# Frozen SHA-256 of tests/fixtures/semantic_reliability_v1/manifest.json.
SEMANTIC_RELIABILITY_MANIFEST_SHA256 = "f2cb3972401c1a205dcf4107d78db820a0bd8bb9b56c0d03c42be81210e03fcb"

AXES: tuple[str, ...] = (
    "missing_legal_condition",
    "exception_or_reservation_omitted",
    "procedural_prerequisite_omitted",
    "partial_vs_complete_performance",
    "wrong_party_attribution",
    "unsupported_causal_conclusion",
)
WARN_DISPOSITIONS: frozenset[str] = frozenset({"possible_overstatement", "possibly_unsupported"})


def load_manifest(
    path: Path = DEFAULT_MANIFEST_PATH,
    *,
    expected_sha256: str | None = None,
) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    pin = SEMANTIC_RELIABILITY_MANIFEST_SHA256 if expected_sha256 is None else expected_sha256
    if pin != "PLACEHOLDER_COMPUTE_ON_FREEZE" and actual != pin:
        raise ValueError(f"semantic_reliability manifest SHA-256 mismatch: expected {pin}, got {actual}")
    payload = json.loads(raw.decode("utf-8"))
    if payload.get("schema") != BENCHMARK_VERSION or not isinstance(payload.get("cases"), list):
        raise ValueError("invalid semantic reliability manifest schema")
    return list(payload["cases"])


def validate_manifest_integrity(
    cases: Sequence[Mapping[str, Any]],
    *,
    blind_claims_path: Path = BLIND_CLAIMS_MANIFEST_PATH,
) -> dict[str, Any]:
    if len(cases) != 48:
        raise ValueError(f"expected 48 cases, got {len(cases)}")
    ids = [str(c.get("case_id", "")) for c in cases]
    if len(set(ids)) != len(cases):
        raise ValueError("duplicate case IDs")
    fr_count = sum(c.get("language") == "fr" for c in cases)
    nl_count = sum(c.get("language") == "nl" for c in cases)
    if fr_count != 24 or nl_count != 24:
        raise ValueError(f"expected 24 FR / 24 NL, got {fr_count} FR / {nl_count} NL")

    for axis in AXES:
        for lang in ("fr", "nl"):
            subset = [c for c in cases if c.get("axis") == axis and c.get("language") == lang]
            if len(subset) != 4:
                raise ValueError(f"expected 4 cases for {axis}/{lang}, got {len(subset)}")
            traps = sum(c.get("expected_disposition") in WARN_DISPOSITIONS for c in subset)
            controls = sum(c.get("expected_disposition") == "no_issue_suggested" for c in subset)
            if traps != 3 or controls != 1:
                raise ValueError(f"expected 3 traps + 1 control for {axis}/{lang}, got {traps}/{controls}")

    norm_claims = {" ".join(str(c["claim_quote"]).casefold().split()) for c in cases}
    overlap_count = 0
    if blind_claims_path.is_file():
        blind = json.loads(blind_claims_path.read_text(encoding="utf-8")).get("cases", [])
        blind_claims = {" ".join(str(b["claim_quote"]).casefold().split()) for b in blind}
        overlap = norm_claims & blind_claims
        overlap_count = len(overlap)
        if overlap_count > 0:
            raise ValueError(f"found {overlap_count} overlapping claims with blind_claims_v1")

    return {
        "valid": True,
        "total": len(cases),
        "fr": fr_count,
        "nl": nl_count,
        "axes": len(AXES),
        "overlap_with_blind_claims_v1": overlap_count,
    }


def paragraph_mapping(case: Mapping[str, Any]) -> dict[str, str]:
    keys = sorted(
        case["source_paragraphs"],
        key=lambda k: hashlib.sha256(f"{BENCHMARK_VERSION}/{case['case_id']}/{k}".encode()).digest(),
    )
    return {f"p{i}": key for i, key in enumerate(keys, 1)}


def model_input(case: Mapping[str, Any]) -> dict[str, Any]:
    """Return ONLY neutral shuffled paragraphs and the claim quote (zero label leakage)."""
    order = paragraph_mapping(case)
    return {
        "claim_quote": str(case["claim_quote"]),
        "source_options": {k: f"§ {k[1:]}" for k in order},
        "source_paragraphs": {k: str(case["source_paragraphs"][v]) for k, v in order.items()},
    }


def input_fingerprint(case: Mapping[str, Any], *, rubric_version: str = RUBRIC_VERSION_V6) -> str:
    encoded = json.dumps([BENCHMARK_VERSION, rubric_version, model_input(case)], sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _rate(num: int, den: int) -> float | None:
    return round((num / den) * 100.0, 2) if den > 0 else None


def _summarize_raw(rows: list[dict[str, Any]], *, include_category: bool) -> dict[str, Any]:
    total = len(rows)
    expected_warn = [r for r in rows if r["expected_warning"]]
    expected_ok = [r for r in rows if not r["expected_warning"]]
    warn_hits = sum(r["raw_ai_flagged"] for r in expected_warn)
    false_clears = sum(r["raw_ai_false_clear"] for r in rows)
    false_alarms = sum(r["raw_ai_flagged"] for r in expected_ok)
    abstentions = sum(r["raw_ai_disposition"] in {"insufficient_context", "source_unclear"} for r in rows)
    exact_hits = sum(r["raw_ai_exact"] for r in rows)
    out: dict[str, Any] = {
        "total": total,
        "exact": exact_hits,
        "exact_accuracy_pct": _rate(exact_hits, total),
        "expected_warnings": len(expected_warn),
        "warning_recall_pct": _rate(warn_hits, len(expected_warn)),
        "raw_ai_false_clears": false_clears,
        "raw_ai_false_alarms": false_alarms,
        "raw_ai_abstentions": abstentions,
    }
    if include_category:
        cat_hits = sum(r["raw_ai_category_match"] for r in rows)
        out["raw_ai_category_accuracy_pct"] = _rate(cat_hits, total)
    return out


def _summarize_combined(rows: list[dict[str, Any]]) -> dict[str, Any]:
    expected_warn = [r for r in rows if r["expected_warning"]]
    expected_ok = [r for r in rows if not r["expected_warning"]]
    eff_warn_hits = sum(r["effective_flagged"] for r in expected_warn)
    unflagged_fc = sum(r["unflagged_false_clear"] for r in rows)
    rescued = sorted(r["case_id"] for r in rows if r["safeguard_rescued_ai_miss"])
    sg_only_fa = sum(
        r["safeguard_hit"] and not r["raw_ai_flagged"] for r in expected_ok
    )
    sg_triggers = sum(r["safeguard_hit"] for r in rows)
    return {
        "total": len(rows),
        "effective_warning_recall_pct": _rate(eff_warn_hits, len(expected_warn)),
        "unflagged_false_clears": unflagged_fc,
        "safeguard_rescued_ai_misses": rescued,
        "safeguard_rescued_count": len(rescued),
        "safeguard_only_false_alarms": sg_only_fa,
        "safeguard_triggers": sg_triggers,
    }


def _gap_pp(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return round(abs(a - b), 2)


def evaluate_safeguards_only(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Offline safeguard evaluation only (0 paid AI calls; explicitly marks raw AI unevaluated)."""
    rows: list[dict[str, Any]] = []
    for case in cases:
        hit = detect_semantic_safeguard(str(case["claim_quote"]), case["source_paragraphs"])
        expected_warn = case["expected_disposition"] in WARN_DISPOSITIONS
        rows.append({
            "case_id": case["case_id"],
            "language": case["language"],
            "axis": case["axis"],
            "expected_warning": expected_warn,
            "safeguard_hit": hit is not None,
            "safeguard_category": hit["category"] if hit else None,
        })

    def _sg_stats(sub: list[dict[str, Any]]) -> dict[str, Any]:
        traps = [r for r in sub if r["expected_warning"]]
        controls = [r for r in sub if not r["expected_warning"]]
        return {
            "total": len(sub),
            "trap_detection_pct": _rate(sum(r["safeguard_hit"] for r in traps), len(traps)),
            "control_false_alarms": sum(r["safeguard_hit"] for r in controls),
            "traps_detected": sum(r["safeguard_hit"] for r in traps),
            "traps_total": len(traps),
            "controls_total": len(controls),
        }

    return {
        "benchmark": BENCHMARK_VERSION,
        "raw_ai_evaluated": False,
        "raw_ai_and_safeguards_separated": True,
        "overall": _sg_stats(rows),
        "by_language": {lang: _sg_stats([r for r in rows if r["language"] == lang]) for lang in ("fr", "nl")},
        "by_axis": {axis: _sg_stats([r for r in rows if r["axis"] == axis]) for axis in AXES},
        "rows": rows,
    }


def evaluate_semantic_reliability(
    cases: Sequence[Mapping[str, Any]],
    replay_records: Mapping[str, Mapping[str, Any]],
    *,
    rubric_version: str = RUBRIC_VERSION_V6,
) -> dict[str, Any]:
    """Score raw Decision-1 outputs separately from deterministic bilingual safeguards."""
    allowed_ids = {str(c["case_id"]) for c in cases}
    extra_ids = set(replay_records) - allowed_ids
    if extra_ids:
        raise ValueError(f"unexpected replay case IDs: {sorted(extra_ids)}")
    missing_ids = allowed_ids - set(replay_records)
    if missing_ids:
        raise ValueError(f"incomplete replay; missing case IDs: {sorted(missing_ids)}")

    include_category = rubric_version == RUBRIC_VERSION_V6
    rows: list[dict[str, Any]] = []
    for case in cases:
        cid = str(case["case_id"])
        record = replay_records[cid]
        expected_fp = input_fingerprint(case, rubric_version=rubric_version)
        if record.get("input_sha256") != expected_fp:
            raise ValueError(f"input_sha256 mismatch for {cid} (stale replay or wrong rubric)")

        order = paragraph_mapping(case)
        opts = {k: f"§ {k[1:]}" for k in order}
        raw_result = record.get("result")
        raw_cat: str | None = None
        if not isinstance(raw_result, dict):
            raise ValueError(f"malformed replay result for {cid}")
        try:
            parsed = parse_legal_decision_answers(dict(raw_result), opts, rubric_version=rubric_version)
            ai_disp = parsed["disposition"]
            ai_src = {"none": "none", **order}[parsed["source_option"]]
            raw_cat = parsed.get("semantic_risk_category")
        except SourceRelevanceUnclear:
            ai_disp = "source_unclear"
            ai_src = "none"
        except ValueError:
            ai_disp = "invalid"
            ai_src = "none"

        expected_disp = str(case["expected_disposition"])
        expected_src = str(case["expected_source_option"])
        expected_cat = str(case["expected_risk_category"])
        expected_warn = expected_disp in WARN_DISPOSITIONS

        sg_hit = detect_semantic_safeguard(str(case["claim_quote"]), case["source_paragraphs"])
        ai_flagged = ai_disp in WARN_DISPOSITIONS
        ai_false_clear = expected_warn and ai_disp == "no_issue_suggested"
        effective_flagged = ai_flagged or (sg_hit is not None)
        unflagged_fc = ai_false_clear and not effective_flagged
        rescued = ai_false_clear and (sg_hit is not None)

        rows.append({
            "case_id": cid,
            "language": str(case["language"]),
            "axis": str(case["axis"]),
            "expected_warning": expected_warn,
            "raw_ai_disposition": ai_disp,
            "raw_ai_source": ai_src,
            "raw_ai_category": raw_cat,
            "raw_ai_flagged": ai_flagged,
            "raw_ai_false_clear": ai_false_clear,
            "raw_ai_exact": ai_disp == expected_disp and ai_src == expected_src,
            "raw_ai_category_match": (raw_cat == expected_cat) if include_category else False,
            "safeguard_hit": sg_hit is not None,
            "safeguard_category": sg_hit["category"] if sg_hit else None,
            "effective_flagged": effective_flagged,
            "unflagged_false_clear": unflagged_fc,
            "safeguard_rescued_ai_miss": rescued,
        })

    raw_fr = _summarize_raw([r for r in rows if r["language"] == "fr"], include_category=include_category)
    raw_nl = _summarize_raw([r for r in rows if r["language"] == "nl"], include_category=include_category)
    comb_fr = _summarize_combined([r for r in rows if r["language"] == "fr"])
    comb_nl = _summarize_combined([r for r in rows if r["language"] == "nl"])

    return {
        "benchmark": BENCHMARK_VERSION,
        "rubric_version": rubric_version,
        "raw_ai_evaluated": True,
        "raw_ai_and_safeguards_separated": True,
        "raw_ai_metrics": {
            "overall": _summarize_raw(rows, include_category=include_category),
            "by_language": {"fr": raw_fr, "nl": raw_nl},
            "by_axis": {
                axis: _summarize_raw([r for r in rows if r["axis"] == axis], include_category=include_category)
                for axis in AXES
            },
            "fr_nl_exact_gap_pp": _gap_pp(raw_fr["exact_accuracy_pct"], raw_nl["exact_accuracy_pct"]),
            "fr_nl_recall_gap_pp": _gap_pp(raw_fr["warning_recall_pct"], raw_nl["warning_recall_pct"]),
        },
        "combined_with_safeguards_metrics": {
            "overall": _summarize_combined(rows),
            "by_language": {"fr": comb_fr, "nl": comb_nl},
            "by_axis": {
                axis: _summarize_combined([r for r in rows if r["axis"] == axis])
                for axis in AXES
            },
            "fr_nl_effective_gap_pp": _gap_pp(
                comb_fr["effective_warning_recall_pct"],
                comb_nl["effective_warning_recall_pct"],
            ),
        },
        "rows": rows,
    }


__all__ = [
    "AXES",
    "BENCHMARK_VERSION",
    "DEFAULT_MANIFEST_PATH",
    "RUBRIC_VERSION",
    "RUBRIC_VERSION_V6",
    "SEMANTIC_RELIABILITY_MANIFEST_SHA256",
    "evaluate_safeguards_only",
    "evaluate_semantic_reliability",
    "input_fingerprint",
    "load_manifest",
    "model_input",
    "paragraph_mapping",
    "validate_manifest_integrity",
]
