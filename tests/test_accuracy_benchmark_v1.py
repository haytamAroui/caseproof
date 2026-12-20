"""Permanent integrity & regression tests for the 100-case deterministic FR/NL accuracy benchmark.

Does NOT weaken any expected answer to pass: verifies manifest integrity, zero paid AI
calls, zero silent exclusions, layer separation, controlled recheck/export consistency,
and pins the permanent fabricated FR art. 8.5 quotation regression.
"""

from __future__ import annotations

from scripts.run_accuracy_benchmark import (
    DEFAULT_MANIFEST,
    REQUIRED_CATEGORIES,
    load_manifest,
    render_markdown_report,
    run_benchmark,
)


def test_manifest_integrity_balance_and_provenance() -> None:
    manifest, sha = load_manifest(DEFAULT_MANIFEST)
    assert len(sha) == 64
    assert manifest["engine_generated_expected_answers"] is False
    assert manifest["live_ai_enabled"] is False
    assert len(manifest["dossiers"]) == 10
    assert sum(1 for d in manifest["dossiers"] if d["language"] == "fr") == 5
    assert sum(1 for d in manifest["dossiers"] if d["language"] == "nl") == 5
    assert len(manifest["cases"]) == 100
    assert tuple(manifest["categories"]) == REQUIRED_CATEGORIES
    for cat in REQUIRED_CATEGORIES:
        rows = [c for c in manifest["cases"] if c["category"] == cat]
        assert len(rows) == 10
        assert sum(1 for c in rows if c["language"] == "fr") == 5
        assert sum(1 for c in rows if c["language"] == "nl") == 5


def test_benchmark_runs_zero_paid_ai_with_zero_silent_exclusions() -> None:
    report = run_benchmark(DEFAULT_MANIFEST)
    assert report["live_ai_enabled"] is False
    assert report["paid_ai_calls"] == 0
    assert report["engine_generated_expected_answers"] is False
    assert report["luna"]["status"] == "not_run_zero_paid_ai"
    assert report["decision_1"]["status"] == "not_run_zero_paid_ai"

    det = report["deterministic_engine"]
    assert det["total"] == 100
    assert len(report["results"]) == 100
    assert det["passed"] + det["failed"] == 100
    assert det["by_language"]["fr"]["total"] == 50
    assert det["by_language"]["nl"]["total"] == 50

    md = render_markdown_report(report)
    assert "CaseProof Deterministic Accuracy Benchmark" in md
    assert "not_run_zero_paid_ai" in md


def test_permanent_fabricated_fr_art_8_5_regression() -> None:
    report = run_benchmark(DEFAULT_MANIFEST)
    pinned = report["deterministic_engine"]["pinned_regressions"]
    assert "fabricated_fr_art_8_5" in pinned
    reg = pinned["fabricated_fr_art_8_5"]
    assert reg["passed"] is True
    assert reg["status"] == "FAIL"


def test_zero_critical_false_confirmations_regression_guard() -> None:
    report = run_benchmark(DEFAULT_MANIFEST)
    cfc = report["deterministic_engine"]["acceptance_metrics"]["critical_false_confirmations"]
    assert cfc["critical_cases"] == 45
    assert cfc["observed"] == 0
    assert report["deterministic_engine"]["passed"] == 100
    assert report["deterministic_engine"]["by_language"]["parity_gap_pct"] == 0.0


def test_controlled_recheck_and_export_layers_pass() -> None:
    report = run_benchmark(DEFAULT_MANIFEST)
    assert report["recheck_consistency"]["total"] == 2
    assert report["recheck_consistency"]["passed"] == 2
    assert all(c["review_transfer"] == "never" for c in report["recheck_consistency"]["checks"])

    assert report["export_fidelity"]["total"] == 2
    assert report["export_fidelity"]["passed"] == 2


def test_benchmark_is_deterministic_across_runs() -> None:
    first = run_benchmark(DEFAULT_MANIFEST)
    second = run_benchmark(DEFAULT_MANIFEST)
    assert first == second
