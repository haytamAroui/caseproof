"""Paired FR/NL synthetic measurements. Missing labels never imply a negative."""

from collections.abc import Mapping, Sequence
from typing import Any


def _scores(tp: int, fp: int, fn: int) -> dict[str, int | float | None]:
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
    }


def language_metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score only the labelled target per case, never unrelated unlabelled text."""
    result: dict[str, Any] = {}
    adverse = "contradicted_or_unsupported_lead"
    for lang in ("fr", "nl"):
        subset = [r for r in rows if r["language"] == lang]
        probes = [r for r in subset if r.get("decision1_expected") is not None]
        gold = [r for r in subset if r.get("omission_labelled")]
        controls = [r for r in subset if r.get("clean_control")]
        hits = sum(bool(r["omission_recovered"]) for r in gold)
        tp = sum(r["decision1_expected"] == r["decision1_observed"] == adverse for r in probes)
        result[lang] = {
            "cases": len(subset),
            "labelled_omissions": len(gold),
            "omission_recall": hits / len(gold) if gold else None,
            "missed_case_ids": [r["case_id"] for r in gold if not r["omission_recovered"]],
            "pass2_only": sum(bool(r["recovered_by_pass2_only"]) for r in gold),
            "clean_controls": len(controls),
            "false_alert_controls": sum(bool(r["false_alert"]) for r in controls),
            "decision_probes": len(probes),
            "decision_exact": sum(r["decision1_expected"] == r["decision1_observed"] for r in probes),
            "false_clearances": sum(r["decision1_expected"] != "no_anomaly_flagged"
                                    and r["decision1_observed"] == "no_anomaly_flagged" for r in probes),
            "pipeline_adverse_detection": _scores(
                tp, sum(r["decision1_observed"] == adverse for r in probes) - tp,
                sum(r["decision1_expected"] == adverse for r in probes) - tp,
            ),
            "all_claim_precision": None,  # no exhaustive independent span labels in this corpus
        }
    return result
