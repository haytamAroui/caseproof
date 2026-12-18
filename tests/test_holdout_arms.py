"""The three-arm runner: ceiling, replay and grading, all with simulated providers."""
from __future__ import annotations

import pytest

from bench.holdout_arms import (
    CallCeilingExceeded,
    grade,
    read_record,
    run_arm,
    with_extraction_fallback,
    write_record,
)

CASES = [
    {"id": "a", "language": "fr", "draft": "d1", "source_text": "s1", "source_options": {"0": "s1"}},
    {"id": "b", "language": "nl", "draft": "d2", "source_text": "s2", "source_options": {"0": "s2"}},
]
KEY = {
    "a": {"semantic_expected": "unsupported_conclusion"},
    "b": {"semantic_expected": "supported_control"},
}


def extractor(payload):
    return {"claim_quote": payload["draft_context"].upper()}


def verifier(payload):
    return {"disposition": "contradicts", "source_option": "0"}


def test_engine_only_arm_makes_no_provider_calls():
    arm = run_arm(CASES, max_calls=0)
    assert arm["calls"] == 0 and arm["stopped"] is None
    assert all(row["stage"] == "engine_only" for row in arm["results"])


def test_extractor_arm_calls_once_per_case():
    arm = run_arm(CASES, extract=extractor, max_calls=2)
    assert arm["calls"] == 2 and arm["stages"] == ["extraction", "extraction"]
    assert arm["results"][0]["extraction"] == {"claim_quote": "D1"}


def test_ceiling_stops_before_the_extra_call():
    arm = run_arm(CASES, extract=extractor, decide=verifier, max_calls=3)
    assert arm["stopped"] == "call_ceiling"
    assert arm["calls"] == 3
    assert "already used 3" in arm["detail"] or "authorised 3" in arm["detail"]
    assert len(arm["results"]) == 1  # the second case never completed


def test_a_zero_ceiling_refuses_rather_than_calls():
    arm = run_arm(CASES[:1], extract=extractor, max_calls=0)
    assert arm["stopped"] == "call_ceiling"
    assert arm["calls"] == 0 and arm["results"] == []
    assert "no authorised provider calls" in arm["detail"]


def test_replay_reuses_the_frozen_extraction_without_calling_the_extractor(tmp_path):
    record: dict = {}
    first = run_arm(CASES, extract=extractor, max_calls=2, record=record)
    assert first["calls"] == 2
    path = tmp_path / "extra.json"
    write_record(path, record)

    calls: list[str] = []

    def exploding_extractor(payload):  # must never run in the verifier arm
        calls.append("extract")
        raise AssertionError("extractor called during replay")

    second = run_arm(CASES, extract=None, decide=verifier, max_calls=2, replay=read_record(path))
    assert calls == []
    assert second["calls"] == 2  # verifier only
    assert all(row["stage"] == "replayed_extraction" for row in second["results"])
    assert second["arm"].endswith("_replayed")
    # same frozen input, so any difference is Decision-1's
    assert [r["extraction"] for r in second["results"]] == [r["extraction"] for r in first["results"]]


def test_grading_counts_and_never_promotes_a_verdict():
    arm = run_arm(CASES, extract=extractor, decide=verifier, max_calls=4)
    scored = grade(arm["results"], KEY)
    # case a is a real target caught; case b is a control that must not be flagged
    assert scored["caught"] == 1
    assert scored["false_alarms"] == 1
    assert scored["abstained"] == 0
    assert scored["wrong_anchor"] == 0


KEY_MIXED = {
    "a": {"semantic_expected": "unsupported_conclusion", "held_out": True},
    "b": {"semantic_expected": "supported_control", "held_out": False},
}


def test_grading_never_merges_held_out_with_revised_cases():
    arm = run_arm(CASES, extract=extractor, decide=verifier, max_calls=4)
    held = grade(arm["results"], KEY_MIXED, subset="held_out")
    reg = grade(arm["results"], KEY_MIXED, subset="regression")
    every = grade(arm["results"], KEY_MIXED, subset="all")
    assert held["scored"] == 1 and reg["scored"] == 1 and every["scored"] == 2
    assert held["caught"] == 1 and reg["false_alarms"] == 1


def _run_cli(monkeypatch, tmp_path, argv, *, key_present, live_ports=None):
    import json as _json

    from scripts import run_holdout_arms as cli

    cases = tmp_path / "cases.json"
    cases.write_text(_json.dumps({"cases": CASES}), encoding="utf-8")
    if key_present:
        monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "test-key")
    else:
        monkeypatch.delenv("CASEPROOF_BENCH_REQUESTY_KEY", raising=False)
    if live_ports is not None:
        monkeypatch.setattr(cli, "live_ports", live_ports)
    monkeypatch.setattr("sys.argv", ["run_holdout_arms", *argv, "--cases", str(cases),
                                     "--out", str(tmp_path / "out.json")])
    return cli.main()


def test_live_providers_refuse_without_a_key(monkeypatch, tmp_path):
    code = _run_cli(monkeypatch, tmp_path, ["--providers", "live", "--arm", "extractor",
                                            "--authorize-billable-calls", "2",
                                            "--enable-live-providers"], key_present=False)
    assert code == 2


def test_live_providers_refuse_without_the_test_only_opt_in(monkeypatch, tmp_path):
    code = _run_cli(monkeypatch, tmp_path, ["--providers", "live", "--arm", "extractor",
                                            "--authorize-billable-calls", "2"], key_present=True)
    assert code == 2


def test_live_providers_refuse_without_an_authorisation(monkeypatch, tmp_path):
    code = _run_cli(monkeypatch, tmp_path, ["--providers", "live", "--arm", "extractor",
                                            "--enable-live-providers"], key_present=True)
    assert code == 2


def test_live_ports_run_through_a_mock_and_respect_the_ceiling(monkeypatch, tmp_path):
    calls: list[str] = []

    def mock_ports(api_key, model):
        assert api_key == "test-key"

        def extract(payload):
            calls.append("extraction")
            return {"claim_quote": payload["draft_context"]}

        def decide(payload):
            calls.append("verification")
            return {"disposition": "supports", "source_option": "0"}

        return extract, decide

    code = _run_cli(monkeypatch, tmp_path,
                    ["--providers", "live", "--arm", "extractor",
                     "--authorize-billable-calls", "1", "--enable-live-providers"],
                    key_present=True, live_ports=mock_ports)
    assert code == 0
    assert calls == ["extraction"]  # ceiling of one stops after the first case


def test_real_verifier_vocabulary_is_classified():
    results = [
        {"case_id": "t1", "verifier": {"disposition": "possible_overstatement", "source_option": "p1"}},
        {"case_id": "t2", "verifier": {"disposition": "insufficient_context", "source_option": "none"}},
        {"case_id": "c1", "verifier": {"disposition": "no_issue_suggested", "source_option": "p1"}},
        {"case_id": "c2", "verifier": {"disposition": "possible_overstatement", "source_option": "p1"}},
    ]
    key = {
        "t1": {"semantic_expected": "exception_ignored", "held_out": True},
        "t2": {"semantic_expected": "unsupported_conclusion", "held_out": True},
        "c1": {"semantic_expected": "supported_control", "held_out": True},
        "c2": {"semantic_expected": "supported_control", "held_out": True},
    }
    scored = grade(results, key, subset="held_out")
    assert scored["caught"] == 2
    assert scored["abstained"] == 1
    assert scored["false_alarms"] == 1
    assert scored["wrong_anchor"] == 0


class _ProviderError(Exception):
    def __init__(self, status):
        super().__init__(f"provider rejected request ({status})")
        self.http_status = status


def test_fallback_is_used_only_on_a_listed_provider_status():
    seen: list[str] = []

    def primary(payload):
        seen.append("primary")
        return {"claim_quote": "x"}

    def fallback(payload):
        seen.append("fallback")
        return {"claim_quote": "y"}

    used: list[str] = []
    port = with_extraction_fallback(primary, fallback, used=used)
    assert port({}) == {"claim_quote": "x"}
    assert seen == ["primary"] and used == ["primary"]

    def failing_403(payload):
        raise _ProviderError(403)

    port = with_extraction_fallback(failing_403, fallback, used=used)
    assert port({}) == {"claim_quote": "y"}
    assert used[-1] == "fallback:403"


def test_fallback_is_not_used_for_an_unlisted_status():
    def failing_400(payload):
        raise _ProviderError(400)

    def fallback(payload):  # pragma: no cover - must not run
        raise AssertionError("fallback used for an unlisted status")

    port = with_extraction_fallback(failing_400, fallback)
    with pytest.raises(_ProviderError):
        port({})

    def failing_503(payload):
        raise _ProviderError(503)

    # A 5xx is an outage, not a refusal: it must surface rather than switch models.
    port = with_extraction_fallback(failing_503, fallback)
    with pytest.raises(_ProviderError):
        port({})


def test_the_decision_port_is_never_wrapped_by_the_fallback():
    import inspect

    from scripts import run_holdout_arms as cli

    source = inspect.getsource(cli.main)
    assert "with_extraction_fallback(" in source
    assert "decide_live = with_extraction_fallback" not in source


def test_the_benchmark_model_pattern_accepts_eu_regions_only():
    from scripts.run_holdout_arms import EU_EXTRACTOR_PATTERN

    for model in (
        "azure/gpt-6-luna@francecentral",
        "azure/decision-1@swedencentral",
        "vertex/claude-haiku-4-5@europe-west1",
        "vertex/claude-haiku-5-5@eu",
    ):
        assert EU_EXTRACTOR_PATTERN.fullmatch(model), model
    for model in ("openai/gpt-6-luna", "vertex/claude-haiku-4-5@us-central1"):
        assert not EU_EXTRACTOR_PATTERN.fullmatch(model), model
