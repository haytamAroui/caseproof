"""Offline v2 projection. Run with python -m scripts.neutral_decision_benchmark [answers.json].

Only send the dict returned by model_input to the advisor. Keep case IDs local.
Replay file maps local IDs to {"input_sha256": ..., "result": raw Decision response}.
The review queues simulate presentation policy. They never authorize release.
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION,
    SourceRelevanceUnclear,
    parse_legal_decision_answers,
)

VERSION = "neutral-v2"
PIN = "2c8fc46ab4463012c7015ec4d98e24807a4b1fae278cbf17b77ad18aed6e30a5"
FLAGS = {"cue_detected", "status_mismatch", "conflict_detected", "candidate_difference", "FAIL"}
CLEAR = {"PASS", "value_match", "no_cue", "no_mismatch", "no_conflict", "not_assessed_by_deterministic"}
WARN = {"possible_overstatement", "possibly_unsupported"}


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


def main() -> None:
    fixtures = cases()
    if len(sys.argv) == 1:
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
    records = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not isinstance(records, dict) or set(records) - {c["case_id"] for c in fixtures}:
        raise ValueError("invalid replay IDs")
    rows = [score(c, _run_single_check(c, configs), records.get(c["case_id"])) for c in fixtures]
    print(json.dumps({
        "version": VERSION, "rubric": RUBRIC_VERSION, "simulated_review_only": True,
        "overall": summarize(rows),
        "by_language": {k: summarize([r for r in rows if r["language"] == k]) for k in ("fr", "nl")},
        "rows": rows,
    }, indent=2))
    if any(r["finding"] in {"missing", "invalid"} for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
