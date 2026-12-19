"""Offline selected-claim transport, accounting and explicit abstention controls."""

import json
from typing import Any

import pytest

from apps.api.requesty_legal_review import DECISION_ENDPOINT, ProviderTransportError
from scripts import run_luna_multipass_benchmark as cli
from scripts.selected_decision1_benchmark import run_selected_decision1_probes


def test_six_selected_controls_use_zero_extraction() -> None:
    _, _, _, decide = cli._simulated_ports()
    report = run_selected_decision1_probes(call_ceiling=6, decide=decide)
    assert report["external_extraction_calls"] == 0
    assert report["call_budget"]["by_stage"] == {"selected_decision1_verification": 6}
    assert report["expected_signals_observed"] == 6
    assert report["status_counts"] == {"advisory": 4, "abstained": 2}
    assert {row["reason"] for row in report["per_case"]} == {
        "no_issue_suggested",
        "possible_overstatement",
        "insufficient_context",
    }
    assert {row["language"] for row in report["per_case"]} == {"fr", "nl"}


def test_selected_mode_does_not_send_luna_and_stops_at_cap(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CASEPROOF_LIVE_MULTIPASS_BENCHMARK", "YES")
    monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "synthetic-token")
    seen: list[dict[str, Any]] = []

    def post(_: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert url == DECISION_ENDPOINT
        state = payload["state"]
        assert state["draft_claim"] == state["draft_context"]
        assert state["draft_claim"].startswith(("Article 1", "Artikel 1"))
        seen.append(state)
        return {
            "answers": {
                "finding": {"type": "choice", "choice": "no_issue_suggested"},
                "anchor": {"type": "choice", "choice": "p1"},
                "direct_evidence": {"type": "choice", "choice": "p1"},
            }
        }

    monkeypatch.setattr(cli, "_transport", post)
    assert (
        cli.main(["--benchmark", "selected-decision1", "--mode", "live", "--authorize-billable-calls", "2"])
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert len(seen) == report["physical_attempts"]["used"] == 2
    assert report["transport_outcomes"] == {"decision1:json_received": 2}
    assert report["scorable_controls"] == 2
    assert report["expected_signals_observed"] == 1
    assert report["status_counts"]["not_dispatched"] == 4


def test_missing_or_changed_pin_prevents_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import selected_decision1_benchmark as bench

    def missing(_: object, __: object, ___: object, ____: object) -> Any:
        raise bench.SelectionUnavailable

    monkeypatch.setattr(bench, "frozen_source", missing)

    def unexpected(_: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("No sensitive data or calls when the source cannot be bound")

    report = run_selected_decision1_probes(call_ceiling=6, decide=unexpected)
    assert report["call_budget"]["used"] == report["scorable_controls"] == 0
    assert report["status_counts"] == {"not_dispatched": 6}


def test_unknown_provider_outcome_is_not_model_abstention_or_retried(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CASEPROOF_LIVE_MULTIPASS_BENCHMARK", "YES")
    monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "synthetic-token")

    def unavailable(_: str, __: str, ___: dict[str, Any]) -> dict[str, Any]:
        raise ProviderTransportError("fixture timeout")

    monkeypatch.setattr(cli, "_transport", unavailable)
    assert (
        cli.main(["--benchmark", "selected-decision1", "--mode", "live", "--authorize-billable-calls", "6"])
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["physical_attempts"]["used"] == 1
    assert report["transport_outcomes"] == {"decision1:transport_unknown": 1}
    assert report["status_counts"] == {"provider_error": 1, "not_dispatched": 5}
    assert report["expected_signals_observed"] == 0
