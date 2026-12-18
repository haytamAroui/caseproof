"""The three-arm runner: ceiling, replay and grading, all with simulated providers."""
from __future__ import annotations

import pytest

from bench.holdout_arms import (
    CallCeilingExceeded,
    grade,
    read_record,
    run_arm,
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
