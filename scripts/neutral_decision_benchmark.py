"""Offline v2 projection. Run with python -m scripts.neutral_decision_benchmark [answers.json] [--selection NAME].

Only send the dict returned by model_input to the advisor. Keep case IDs local.
Replay file maps local IDs to {"input_sha256": ..., "result": raw Decision response}.
The review queues simulate presentation policy. They never authorize release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from application.litigation.evidence_status_guards import (
    KIND_CONTRADICTORY_EVIDENCE,
    KIND_INVOICE_ISSUED_NOT_PAID,
    KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    reconcile_evidence_status_passages,
)
from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION,
    SourceRelevanceUnclear,
    parse_legal_decision_answers,
)

VERSION = "neutral-v2"
PIN = "2c8fc46ab4463012c7015ec4d98e24807a4b1fae278cbf17b77ad18aed6e30a5"
FLAGS = {
    "cue_detected",
    "status_mismatch",
    "conflict_detected",
    "candidate_difference",
    "FAIL",
    KIND_INVOICE_ISSUED_NOT_PAID,
    KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    KIND_CONTRADICTORY_EVIDENCE,
}
CLEAR = {"PASS", "value_match", "no_cue", "no_mismatch", "no_conflict", "not_assessed_by_deterministic"}
WARN = {"possible_overstatement", "possibly_unsupported"}

STRATIFIED_50_SELECTION_NAME = "stratified-50-v5"
STRATIFIED_50_IDS: tuple[str, ...] = (
    # All 18 prior v4 failures (9 FR + 9 NL)
    "BL-OM-FR-05", "BL-OM-FR-10", "BL-OM-NL-05", "BL-OM-NL-10",
    "BL-CT-FR-03", "BL-CT-FR-05", "BL-CT-FR-09", "BL-CT-NL-03", "BL-CT-NL-05", "BL-CT-NL-09",
    "BL-LQ-FR-04", "BL-LQ-FR-05", "BL-LQ-FR-06", "BL-LQ-FR-09",
    "BL-LQ-NL-04", "BL-LQ-NL-05", "BL-LQ-NL-06", "BL-LQ-NL-09",
    # Stratified non-failure controls and probes (16 FR + 16 NL)
    "BL-OM-FR-01", "BL-OM-FR-02", "BL-OM-FR-09",
    "BL-OM-NL-01", "BL-OM-NL-02", "BL-OM-NL-09",
    "BL-CT-FR-01", "BL-CT-FR-06", "BL-CT-FR-07", "BL-CT-FR-10",
    "BL-CT-NL-01", "BL-CT-NL-06", "BL-CT-NL-07", "BL-CT-NL-10",
    "BL-AD-FR-01", "BL-AD-FR-02", "BL-AD-FR-07",
    "BL-AD-NL-01", "BL-AD-NL-02", "BL-AD-NL-07",
    "BL-LQ-FR-01", "BL-LQ-FR-08",
    "BL-LQ-NL-01", "BL-LQ-NL-08",
    "BL-JA-FR-01", "BL-JA-FR-02", "BL-JA-FR-06", "BL-JA-FR-07",
    "BL-JA-NL-01", "BL-JA-NL-02", "BL-JA-NL-06", "BL-JA-NL-07",
)
PINNED_SELECTIONS: dict[str, tuple[str, ...]] = {
    STRATIFIED_50_SELECTION_NAME: STRATIFIED_50_IDS,
}


def select_cases(fixtures: list[dict[str, Any]], selection: str = "all-100") -> list[dict[str, Any]]:
    """Select either all 100 cases or an explicitly pinned subset, preserving order and completeness."""
    if selection == "all-100":
        return fixtures
    if selection not in PINNED_SELECTIONS:
        raise ValueError(f"unknown selection: {selection}")
    pinned_ids = PINNED_SELECTIONS[selection]
    by_id = {c["case_id"]: c for c in fixtures}
    missing = [cid for cid in pinned_ids if cid not in by_id]
    if missing:
        raise ValueError(f"pinned selection missing fixture IDs: {missing}")
    return [by_id[cid] for cid in pinned_ids]


def cases() -> list[dict[str, Any]]:
    raw = Path("tests/fixtures/blind_claims_v1/manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("unrecognized v1 fixture")
    rows: list[dict[str, Any]] = json.loads(raw)["cases"]
    return rows


def mapping(case: dict[str, Any]) -> dict[str, str]:
    keys = sorted(case["source_paragraphs"], key=lambda k: hashlib.sha256(
        f"{VERSION}/{case['case_id']}/{k}".encode()
    ).digest())
    return {f"p{i}": key for i, key in enumerate(keys, 1)}


def model_input(case: dict[str, Any]) -> dict[str, Any]:
    order = mapping(case)
    return {
        "claim_quote": case["claim_quote"],
        "source_options": {k: f"§ {k[1:]}" for k in order},
        "source_paragraphs": {k: case["source_paragraphs"][v] for k, v in order.items()},
    }


def fingerprint(case: dict[str, Any]) -> str:
    data = json.dumps([VERSION, RUBRIC_VERSION, model_input(case)], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def review_queue(engine: str, finding: str) -> str:
    if engine in FLAGS:
        return "engine_warning"
    if engine not in CLEAR:
        return "engine_unresolved"
    if finding in WARN:
        return "semantic_warning"
    if finding != "no_issue_suggested":
        return "semantic_unresolved"
    return "no_warning_pending_human_review"


def score(case: dict[str, Any], engine: str, record: dict[str, Any] | None) -> dict[str, Any]:
    source = "none"
    finding = "missing"
    if record is not None:
        if record.get("input_sha256") != fingerprint(case):
            raise ValueError("wrong input or rubric")
        try:
            raw = record.get("result")
            if not isinstance(raw, dict):
                raise ValueError("missing result")
            answer = parse_legal_decision_answers(raw, model_input(case)["source_options"])
            finding = answer["disposition"]
            source = {"none": "none", **mapping(case)}[answer["source_option"]]
        except SourceRelevanceUnclear:
            finding = "source_unclear"
        except ValueError:
            finding = "invalid"
    expected = case["decision1_expected"]
    queue = review_queue(engine, finding)
    false_clear = finding == "no_issue_suggested" and expected["disposition"] != finding
    return {
        "id": case["case_id"], "language": case["language"], "category": case["category"],
        "engine": engine, "finding": finding, "original_source": source, "queue": queue,
        "exact": finding == expected["disposition"] and source == expected["source_option"],
        "ai_false_clear": false_clear,
        "unflagged_false_clear": false_clear and queue == "no_warning_pending_human_review",
        "expected_warning": expected["disposition"] in WARN,
        "warning_shown": queue in {"engine_warning", "semantic_warning"},
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "total": len(rows),
        "findings": dict(Counter(r["finding"] for r in rows)),
        "queues": dict(Counter(r["queue"] for r in rows)),
        "exact": sum(r["exact"] for r in rows),
        "ai_false_clear": sum(r["ai_false_clear"] for r in rows),
        "unflagged_false_clear": sum(r["unflagged_false_clear"] for r in rows),
        "missed_warnings": sum(r["expected_warning"] and not r["warning_shown"] for r in rows),
        "extra_warnings": sum(not r["expected_warning"] and r["warning_shown"] for r in rows),
    }


def effective_engine(case: dict[str, Any], engine: str) -> str:
    """Apply cross-passage evidence-status reconciliation only when legacy deterministic did not assess."""
    if engine != "not_assessed_by_deterministic":
        return engine
    passages = [str(p) for p in case.get("source_paragraphs", {}).values()]
    reconciled = reconcile_evidence_status_passages(case["claim_quote"], passages)
    kind = reconciled.get("kind")
    return str(kind) if kind else engine


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Offline neutral-v2 replay scorer with strict pinned-selection completeness."
    )
    parser.add_argument("answers", nargs="?", type=Path, help="Replay JSON file mapping case IDs to raw responses.")
    parser.add_argument(
        "--selection",
        default="all-100",
        choices=("all-100", *sorted(PINNED_SELECTIONS)),
        help="Evaluate all 100 cases (default) or an explicitly pinned subset.",
    )
    args = parser.parse_args(argv)
    fixtures = select_cases(cases(), args.selection)
    if args.answers is None:
        print(json.dumps({c["case_id"]: fingerprint(c) for c in fixtures}, indent=2))
        return
    from scripts.run_blind_claims_benchmark import (
        DEFAULT_DIR,
        DEFAULT_FROZEN,
        _run_single_check,
        load_corpus_fixture,
        verify_frozen_checksums,
    )

    verify_frozen_checksums(DEFAULT_FROZEN, base_dir=DEFAULT_DIR)
    _, configs = load_corpus_fixture()
    records = json.loads(args.answers.read_text(encoding="utf-8"))
    allowed_ids = {c["case_id"] for c in fixtures}
    if not isinstance(records, dict) or set(records) - allowed_ids:
        raise ValueError("invalid replay IDs")
    rows = [
        score(c, effective_engine(c, _run_single_check(c, configs)), records.get(c["case_id"]))
        for c in fixtures
    ]
    print(json.dumps({
        "version": VERSION, "rubric": RUBRIC_VERSION, "selection": args.selection,
        "simulated_review_only": True,
        "overall": summarize(rows),
        "by_language": {k: summarize([r for r in rows if r["language"] == k]) for k in ("fr", "nl")},
        "rows": rows,
    }, indent=2))
    if any(r["finding"] in {"missing", "invalid"} for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
