"""Paired-arm identity, fail-closed missing inputs, and explicit Decision-1 denominators."""

from collections import Counter
from typing import Any

import pytest

from application.litigation.multipass_benchmark import builtin_synthetic_fr_nl_cases, run_three_arm_benchmark
from scripts.run_luna_multipass_benchmark import _simulated_ports


@pytest.mark.parametrize("fail", [False, True])
def test_pass1_replays_even_a_failure_and_cannot_change_when_resampled(fail: bool) -> None:
    case = next(c for c in builtin_synthetic_fr_nl_cases() if c.kind == "selector_targeted_omission")
    calls = 0

    def nondeterministic_p1(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        assert calls == 1, "arm 3 must never re-sample"
        if fail:
            raise TimeoutError("offline simulated")
        p = payload["paragraphs"][0]
        return {
            "claims": [
                {"paragraph_ordinal": 1, "exact_quote": p["text"].split(",")[0], "claim_kind": "factual"}
            ]
        }

    def expand(payload: dict[str, Any]) -> dict[str, Any]:
        p = payload["paragraphs"][0]
        return {"claims": [{"paragraph_ordinal": 1, "exact_quote": p["text"], "claim_kind": "factual"}]}

    _, _, ext, dec = _simulated_ports()
    report = run_three_arm_benchmark(
        [case],
        call_ceiling=8,
        pass1_extract=nondeterministic_p1,
        pass2_omissions=expand,
        decision1_extract=ext,
        decision1_decide=dec,
    )
    assert calls == 1
    assert report["call_budget"]["by_stage"]["luna_pass1"] == 1
    part = report["subsets"]["held_out"]
    both = part["arm_3_luna_two_pass_decision1"]
    assert both["pass1_frozen_blocks_replayed"] == 1
    assert part["arm_2_luna_pass1_decision1"]["omissions_recovered"] == 0
    if fail:
        assert report["call_budget"]["used"] == 1
        assert part["pass2_go_no_go"]["recommendation"] == "inconclusive_incomplete_pass"
    else:
        assert both["omissions_recovered"] == both["pass2_unique_omissions_recovered"] == 1


def test_decision_controls_have_a_real_scoring_denominator_and_skips_are_not_hits() -> None:
    cases = builtin_synthetic_fr_nl_cases()
    p1, p2, ext, dec = _simulated_ports()
    calls = Counter()

    def counted(payload: dict[str, Any]) -> dict[str, Any]:
        calls["verify"] += 1
        return dec(payload)

    report = run_three_arm_benchmark(
        cases,
        call_ceiling=40,
        pass1_extract=p1,
        pass2_omissions=p2,
        decision1_extract=ext,
        decision1_decide=counted,
    )
    assert report["physical_attempts"] is None
    assert calls["verify"] == 12
    for name in ("arm_2_luna_pass1_decision1", "arm_3_luna_two_pass_decision1"):
        arm = report["subsets"]["regression"][name]
        d1 = arm["decision1"]
        assert d1["labelled_cases"] == d1["expected_outcomes_observed"] == 6
        assert d1["extractor_port_calls"] == 0
        assert d1["decision_model_port_calls"] == 6
        assert d1["advisories"] == 4 and d1["not_evaluated"] == 2
        held = report["subsets"]["held_out"][name]["decision1"]
        assert held["decision_model_port_calls"] == held["labelled_cases"] == 0
        assert sum(held["policy_skips_by_reason"].values()) > 0
        for lang in ("fr", "nl"):
            probe = [c for c in arm["per_case"] if c["language"] == lang and c["kind"] == "reasoning_probe"]
            assert {c["decision1_observed"] for c in probe} == {
                "no_anomaly_flagged",
                "contradicted_or_unsupported_lead",
                "insufficient_evidence",
            }


def test_missing_candidate_or_source_is_not_the_correct_insufficient_advice() -> None:
    case = next(c for c in builtin_synthetic_fr_nl_cases() if c.expected_advice == "insufficient_evidence")
    _, _, ext, _ = _simulated_ports()

    def never(_: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("no Decision-1 call without a candidate")

    empty = lambda _: {"claims": []}  # noqa: E731
    report = run_three_arm_benchmark(
        [case],
        call_ceiling=5,
        pass1_extract=empty,
        pass2_omissions=empty,
        decision1_extract=ext,
        decision1_decide=never,
    )
    for name in ("arm_2_luna_pass1_decision1", "arm_3_luna_two_pass_decision1"):
        d1 = report["subsets"]["regression"][name]["decision1"]
        assert d1["labelled_cases"] == 1 and d1["expected_outcomes_observed"] == 0
        assert d1["expected_vs_observed"] == {"insufficient_evidence -> no_candidate": 1}
        assert d1["decision_model_port_calls"] == 0


def test_wrong_decision_is_an_observed_error_and_not_an_extraction_skip() -> None:
    cases = [c for c in builtin_synthetic_fr_nl_cases() if c.kind == "reasoning_probe"]
    p1, p2, ext, _ = _simulated_ports()

    def always_agree(_: dict[str, Any]) -> dict[str, Any]:
        return {"disposition": "no_issue_suggested", "source_option": "p1"}

    report = run_three_arm_benchmark(
        cases,
        call_ceiling=40,
        pass1_extract=p1,
        pass2_omissions=p2,
        decision1_extract=ext,
        decision1_decide=always_agree,
    )
    for name in ("arm_2_luna_pass1_decision1", "arm_3_luna_two_pass_decision1"):
        d1 = report["subsets"]["regression"][name]["decision1"]
        assert d1["labelled_cases"] == d1["advisories"] == 6
        assert d1["expected_outcomes_observed"] == 2  # 2 of 6, not 6 calls = 6 successes.
        assert not d1["policy_skips_by_reason"]


def test_engine_missing_a_baseline_trap_is_not_an_ai_override() -> None:
    from dataclasses import replace

    case = next(c for c in builtin_synthetic_fr_nl_cases() if c.kind == "clean_control")
    p1, p2, ext, dec = _simulated_ports()
    report = run_three_arm_benchmark(
        [replace(case, expected_tier1_rejection=True)],
        call_ceiling=8,
        pass1_extract=p1,
        pass2_omissions=p2,
        decision1_extract=ext,
        decision1_decide=dec,
    )
    sub = report["subsets"]["held_out"]
    for name in ("arm_1_engine_only", "arm_2_luna_pass1_decision1", "arm_3_luna_two_pass_decision1"):
        assert sub[name]["tier1_baseline_misses"] == 1
        assert sub[name]["tier1_overrides_count"] == sub[name]["tier1_rejections_preserved"] == 0
    assert sub["pass2_go_no_go"]["recommendation"] == "inconclusive_engine_baseline_missed_control"
