"""Offline tests for the 5-scenario FR/NL Decision-1 reasoning benchmark (0 paid calls)."""

from __future__ import annotations

from typing import Any

import pytest

from apps.api.requesty_legal_review import DECISION_ENDPOINT, DECISION_MODEL, ProviderTransportError
from scripts.run_decision1_reasoning_benchmark import (
    CASES,
    MAX_AUTHORIZED_CALLS,
    main,
    run_benchmark,
)


def _mock_answer(disposition: str, source_option: str) -> dict[str, Any]:
    return {
        "id": "mock-d1",
        "model": "microsoft-decision-1",
        "usage": {"input_tokens": 700, "output_tokens": 3},
        "answers": {
            "finding": {"type": "choice", "choice": disposition},
            "anchor": {"type": "choice", "choice": source_option},
            "direct_evidence": {"type": "choice", "choice": source_option},
        },
    }


def test_benchmark_covers_five_scenarios_balanced_fr_and_nl() -> None:
    assert len(CASES) == 10
    assert sum(1 for c in CASES if c.language == "fr") == 5
    assert sum(1 for c in CASES if c.language == "nl") == 5
    scenarios = {c.scenario for c in CASES}
    assert scenarios == {
        "1_fully_justified",
        "2_contradicted_by_exhibit",
        "3_missing_legal_condition",
        "4_insufficient_evidence",
        "5_correct_citation_overreaching_conclusion",
    }
    for case in CASES:
        assert case.expected_source_option in {"none", *case.source_options}
        assert set(case.source_paragraphs) == set(case.source_options)


def test_dry_run_makes_zero_provider_calls() -> None:
    called = 0

    def forbid_post(*_args: Any) -> dict[str, Any]:
        nonlocal called
        called += 1
        raise AssertionError("dry-run must not dispatch any provider call")

    report = run_benchmark(api_key="", max_calls=12, dry_run=True, post=forbid_post)
    assert called == 0
    assert report["dry_run"] is True
    assert report["comparison_conclusive"] is False
    assert report["planned_calls"] == 10
    assert report["attempts_used"] == 0


def test_hard_call_cap_stops_early_and_marks_inconclusive() -> None:
    calls = 0

    def counting_post(api_key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        assert api_key == "test-key"
        assert url == DECISION_ENDPOINT
        assert payload["model"] == DECISION_MODEL
        return _mock_answer("insufficient_context", "none")

    report = run_benchmark(api_key="test-key", max_calls=3, dry_run=False, post=counting_post)
    assert calls == 3
    assert report["budget"]["attempts_used"] == 3
    assert report["budget"]["remaining"] == 0
    assert report["budget"]["budget_exhausted"] is True
    assert report["comparison_conclusive"] is False
    assert report["evaluated_cases"] == 3
    unrun = [r for r in report["results"] if r["status"] == "not_run_budget_exhausted"]
    assert len(unrun) == 7


def test_failed_provider_attempt_consumes_budget_without_retry() -> None:
    calls = 0

    def failing_post(*_args: Any) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise ProviderTransportError("simulated timeout")

    report = run_benchmark(api_key="test-key", max_calls=2, dry_run=False, post=failing_post)
    assert calls == 2
    assert report["budget"]["attempts_used"] == 2
    assert report["comparison_conclusive"] is False


def test_critical_false_confirmation_is_counted_and_fails() -> None:
    def rubber_stamp(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        first_opt = next(iter(payload["state"]["source_options"]))
        return _mock_answer("no_issue_suggested", first_opt)

    report = run_benchmark(api_key="test-key", max_calls=10, dry_run=False, post=rubber_stamp)
    assert report["comparison_conclusive"] is True
    assert report["critical_false_confirmations"] == 8
    assert report["passed"] < report["total_cases"]


def test_refuses_cap_above_twelve_or_missing_live_env_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="max_calls"):
        run_benchmark(api_key="test-key", max_calls=MAX_AUTHORIZED_CALLS + 1, dry_run=False)
    monkeypatch.delenv("CASEPROOF_LIVE_DECISION1_BENCHMARK", raising=False)
    with pytest.raises(SystemExit, match="CASEPROOF_LIVE_DECISION1_BENCHMARK=YES"):
        main(["--authorize-billable-calls", "10"])
