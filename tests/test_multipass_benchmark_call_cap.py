"""Offline regression for one authorization across both subsets and every paid arm."""

import json
from typing import Any

import pytest

from application.litigation.legal_model_pipeline import ProviderCall
from application.litigation.luna_multipass_orchestrator import AtomicCallBudget, BudgetExhaustedError
from application.litigation.multipass_benchmark import builtin_synthetic_fr_nl_cases, run_three_arm_benchmark
from apps.api.requesty_legal_review import DOSSIER_EXTRACTOR_MODEL, provider_ports
from apps.api.requesty_multipass_adapter import multipass_provider_ports
from scripts import run_luna_multipass_benchmark as cli


@pytest.mark.parametrize("fails", [False, True])
def test_one_live_authorization_one_http_attempt_across_all_subsets_and_arms(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fails: bool
) -> None:
    monkeypatch.setenv("CASEPROOF_LIVE_MULTIPASS_BENCHMARK", "YES")
    monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "synthetic-token")
    monkeypatch.delenv("CASEPROOF_BENCH_EXTRACTOR_MODEL", raising=False)
    requests = []

    def offline_post(key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        requests.append(url)
        if fails:
            raise TimeoutError("synthetic transport timeout")
        return {"choices": [{"message": {"content": '{"claims":[]}'}}]}

    monkeypatch.setattr(cli, "_transport", offline_post)
    assert cli.main(["--mode", "live", "--subset", "all", "--authorize-billable-calls", "1"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(requests) == report["physical_attempts"]["used"] == report["call_budget"]["used"] == 1
    assert set(report["subsets"]) == {"held_out", "regression"}
    arms = [arm for sub in report["subsets"].values() for name, arm in sub.items() if name.startswith("arm_")]
    assert sum(arm["calls_used"] for arm in arms) == 1
    assert all(arm["calls_used"] == 0 for arm in arms if arm["arm"] == "engine_only")
    for sub in report["subsets"].values():
        assert sub["pass2_go_no_go"]["recommendation"] == "inconclusive_budget_exhausted"


def test_repeated_transport_attempts_across_both_factories_share_one_slot() -> None:
    attempts = []

    def timeout(key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempts.append(url)
        raise TimeoutError("synthetic transport timeout")

    budget = AtomicCallBudget(1)
    post = cli._budgeted_post(budget, timeout)
    p1, p2 = multipass_provider_ports("synthetic", DOSSIER_EXTRACTOR_MODEL, post=post)
    extract, decide = provider_ports("synthetic", DOSSIER_EXTRACTOR_MODEL, post=post)
    with pytest.raises(TimeoutError):
        p1({})
    # Attempts from another pass/model/endpoint (or an explicit retry) have no new credit.
    retries: list[tuple[ProviderCall, dict[str, Any]]] = [
        (p1, {}),
        (p2, {}),
        (extract, {}),
        (decide, {"source_options": {}}),
    ]
    for retry, payload in retries:
        with pytest.raises(BudgetExhaustedError):
            retry(payload)
    assert len(attempts) == 1
    assert budget.snapshot()["denied"] == 4


@pytest.mark.parametrize("ceiling", [0, 1, 3])
def test_explicit_simulated_cap_is_not_raised(ceiling: int, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--subset", "all", "--authorize-billable-calls", str(ceiling)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["call_budget"]["limit"] == report["call_budget"]["used"] == ceiling
    assert report["physical_attempts"] is None
    assert all(
        s["pass2_go_no_go"]["recommendation"] == "inconclusive_budget_exhausted"
        for s in report["subsets"].values()
    )


def test_engine_only_and_simulated_ports_report_actual_invocation_deltas() -> None:
    p1, p2, ext, dec = cli._simulated_ports()
    seen = []

    def counted(port: ProviderCall) -> ProviderCall:
        def dispatch(payload: dict[str, Any]) -> dict[str, Any]:
            seen.append(port)
            return port(payload)

        return dispatch

    result = run_three_arm_benchmark(
        builtin_synthetic_fr_nl_cases(),
        call_ceiling=1,
        pass1_extract=counted(p1),
        pass2_omissions=counted(p2),
        decision1_extract=counted(ext),
        decision1_decide=counted(dec),
    )
    assert len(seen) == 1
    assert result["call_budget"]["used"] == 1


@pytest.mark.parametrize(
    "flags", [[], ["--authorize-billable-calls", "0"], ["--authorize-billable-calls", "41"]]
)
def test_live_refuses_an_invalid_authorization_before_transport(
    flags: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CASEPROOF_LIVE_MULTIPASS_BENCHMARK", "YES")
    monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "synthetic-token")

    def unexpected_post(key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("invalid live authorization must not reach transport")

    monkeypatch.setattr(cli, "_transport", unexpected_post)
    assert cli.main(["--mode", "live", *flags]) == 2


def test_last_slot_used_without_truncating_the_comparison() -> None:
    # Use one clean-control fixture: one fresh P1, identical replay, no P2 or D1.
    case = next(c for c in builtin_synthetic_fr_nl_cases() if c.kind == "clean_control")
    p1, p2, ext, dec = cli._simulated_ports()
    report = run_three_arm_benchmark(
        [case],
        call_ceiling=1,
        pass1_extract=p1,
        pass2_omissions=p2,
        decision1_extract=ext,
        decision1_decide=dec,
    )
    assert report["call_budget"]["remaining"] == report["call_budget"]["denied"] == 0
    assert report["subsets"]["held_out"]["pass2_go_no_go"]["recommendation"] == "keep_on_demand_only"
