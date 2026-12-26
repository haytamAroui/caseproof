from scripts.run_pleading_triage_benchmark import measure


def test_frozen_register_is_measurable_and_preserves_every_gold_denominator():
    result = measure()
    assert result["dossier_count"] == 8
    assert result["paragraphs_by_label"] == {"control": 32, "material_gap": 16, "other_layer": 8}
    assert result["slots_per_dossier"] == 3
    assert result["practitioner_review_minutes"] is None
    assert all(row["omitted_candidate_segments"] == 0 for row in result["dossiers"])
    # Verified python-docx default non-story template parts are no longer
    # reported as partial unscanned story regions.
    assert result["dossiers_with_partial_scan"] == 0
    assert all(row["unscanned_parts"] == [] for row in result["dossiers"])
    assert all(not row["paragraphs_without_matched_candidate"] for row in result["dossiers"])
    assert all(row["unlocated_candidate_count"] == 0 for row in result["dossiers"])
    for method in ("document_order", "review_priority"):
        metrics = result[method]
        assert metrics["hits"] + metrics["misses"] == 16
        assert metrics["slots_used"] == 24
        assert metrics["hits"] + metrics["non_target_slots"] == metrics["slots_used"]
        assert metrics["other_layer_slots"] == 0
        assert metrics["unlocated_slots"] == 0
        for language in ("fr", "nl"):
            language_metrics = result["by_language"][language][method]
            assert language_metrics["hits"] + language_metrics["misses"] == 8
