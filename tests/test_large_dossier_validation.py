"""Regression test for the 180-page realistic bilingual Belgian synthetic dossier (0 AI calls)."""

from __future__ import annotations

from scripts.run_large_dossier_validation import run_large_dossier_validation


def test_180_page_belgian_synthetic_dossier_passes_all_checkpoints() -> None:
    report = run_large_dossier_validation()
    assert report["paid_ai_calls"] == 0
    assert 150 <= report["pages"]["total_dossier_pages"] <= 200
    assert report["pages"]["scanned_ocr_pages_processed"] == 12
    failed = [name for name, ok in report["checkpoints"].items() if not ok]
    assert report["all_passed"], f"Failed 180p checkpoints: {failed}"
