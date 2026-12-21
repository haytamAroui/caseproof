from typing import Any

import pytest

from application.litigation.luna_measurement import language_metrics, score_reviewed_spans
from application.litigation.luna_multipass_orchestrator import AtomicCallBudget
from scripts.run_luna_multipass_benchmark import CHAT_ENDPOINT, _budgeted_post


def test_language_denominators_include_misses_and_do_not_invent_negatives() -> None:
    base = {"language": "nl", "decision1_expected": "contradicted_or_unsupported_lead",
            "omission_labelled": True, "recovered_by_pass2_only": False}
    report = language_metrics([
        {**base, "case_id": "miss", "decision1_observed": "no_candidate", "omission_recovered": False},
        {**base, "case_id": "hit", "decision1_observed": base["decision1_expected"],
         "omission_recovered": True, "recovered_by_pass2_only": True},
    ])
    assert report["nl"]["pipeline_adverse_detection"]["recall"] == 0.5
    assert report["nl"]["missed_case_ids"] == ["miss"]
    assert report["nl"]["pass2_only"] == 1
    assert report["fr"]["omission_recall"] is None
    assert report["fr"]["pipeline_adverse_detection"]["precision"] is None


def test_transport_records_only_metering_values() -> None:
    samples: list[dict[str, Any]] = []
    post = _budgeted_post(AtomicCallBudget(1), lambda *_: {"usage": {"total_tokens": 42}, "text": "secret"},
                          samples=samples)
    post("secret", CHAT_ENDPOINT, {})
    assert samples[0]["tokens"] == 42
    assert samples[0]["cost_usd"] is None
    assert "secret" not in str(samples)


def test_independent_labels_count_duplicate_predictions_and_refuse_stale_revisions() -> None:
    scope = {"snapshot_hash": "a" * 64, "draft_sha256": "b" * 64}
    span = {"part": "word/document.xml", "paragraph_ordinal": 1, "start": 2, "end": 18}
    labels = {**scope, "language": "fr", "complete": True, "claims": [span, {**span, "end": 40}]}
    queue = {**scope, "claims": [span, span]}
    scored = score_reviewed_spans(queue, labels)
    assert scored["exact_span"] == {"tp": 1, "fp": 1, "fn": 1, "precision": 0.5, "recall": 0.5, "f1": 0.5}
    with pytest.raises(ValueError, match="revision"):
        score_reviewed_spans(queue, {**labels, "draft_sha256": "c" * 64})
    with pytest.raises(ValueError, match="complete"):
        score_reviewed_spans(queue, {**labels, "complete": False})
