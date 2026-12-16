from pathlib import Path

import pytest

from scripts.run_pleading_triage_benchmark import _document, _exact_targets, measure

REGISTER = Path(__file__).parent / "fixtures" / "pleading_triage_mixed_passages_v1.json"


def test_mixed_paragraph_never_gets_credit_for_its_unrelated_sentence() -> None:
    results = measure(REGISTER)
    assert results["exact_labelled_passages"] == 4
    assert results["queued_target_paragraphs"] == 2
    for dossier in results["dossiers"]:
        for order in ["document_order", "review_priority"]:
            metrics = dossier[order]
            assert metrics["hits"] == 1
            assert metrics["missed_paragraph_ids"] == ["p2"]
            assert metrics["wrong_passage_slots"] == 2
            assert metrics["non_target_slots"] == 2


@pytest.mark.parametrize("target", ["not present", "Repeated", " Repeated", ""])
def test_mixed_register_rejects_non_unique_or_unlocatable_targets(target: str) -> None:
    paragraphs = [{"id": "gold", "label": "material_gap", "text": "Repeated. Repeated.", "target_text": target}]
    _, _, spans = _document(paragraphs)
    with pytest.raises(ValueError, match="Exact target"):
        _exact_targets(paragraphs, spans)
