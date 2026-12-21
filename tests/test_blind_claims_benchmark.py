"""Offline regression tests for the 100-claim blind FR/NL benchmark (0 paid AI calls)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.run_blind_claims_benchmark import (
    DEFAULT_MANIFEST,
    REQUIRED_CATEGORIES,
    run_offline_benchmark,
    validate_manifest,
)


def test_blind_100_claim_manifest_is_balanced_and_non_overlapping() -> None:
    manifest = json.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    blind_ids = {c["case_id"] for c in manifest["cases"]}
    acc_manifest = Path("tests/fixtures/accuracy_benchmark_v1/manifest.json")
    if acc_manifest.exists():
        acc_ids = {c["case_id"] for c in json.loads(acc_manifest.read_text(encoding="utf-8"))["cases"]}
        assert blind_ids.isdisjoint(acc_ids)
    assert len(blind_ids) == 100


def test_blind_100_claim_offline_deterministic_layer_has_zero_false_confirmations() -> None:
    report = run_offline_benchmark(DEFAULT_MANIFEST)
    assert report["paid_ai_calls"] == 0
    assert report["ai_layers"]["luna"] == "not_run_zero_paid_ai"
    assert report["ai_layers"]["decision1"] == "not_run_zero_paid_ai"
    assert report["total_cases"] == 100
    assert report["fr_total"] == 50
    assert report["nl_total"] == 50
    assert set(report["by_category"]) == set(REQUIRED_CATEGORIES)
    det = report["deterministic"]
    assert det["critical_false_confirmations"] == 0
    assert det["passed"] == det["applicable_cases"], f"Failures: {det['failures']}"
