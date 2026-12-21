"""Offline regression tests for the synthetic regression & multi-assertion extraction benchmark (0 AI calls)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts.run_blind_claims_benchmark import (
    DEFAULT_CORPUS,
    DEFAULT_EXTRACTION,
    DEFAULT_FROZEN,
    DEFAULT_MANIFEST,
    DEFAULT_OTHER_MANIFEST,
    REQUIRED_CATEGORIES,
    audit_duplicate_content,
    classify_outcome,
    load_corpus_fixture,
    run_offline_benchmark,
    score_extraction_document,
    validate_extraction_documents,
    validate_manifest,
    verify_frozen_checksums,
)


def test_frozen_sha256_checksums_pass_and_reject_tamper(tmp_path: Path) -> None:
    status = verify_frozen_checksums(DEFAULT_FROZEN, base_dir=DEFAULT_MANIFEST.parent)
    assert status["verified"] is True
    assert set(status["files"]) == {"corpus.json", "extraction_documents.json", "manifest.json"}

    # Tampering a single byte must fail closed.
    tampered = tmp_path / "manifest.json"
    tampered.write_bytes(DEFAULT_MANIFEST.read_bytes() + b" ")
    (tmp_path / "corpus.json").write_bytes(DEFAULT_CORPUS.read_bytes())
    (tmp_path / "extraction_documents.json").write_bytes(DEFAULT_EXTRACTION.read_bytes())
    (tmp_path / "FROZEN_SHA256.json").write_bytes(DEFAULT_FROZEN.read_bytes())
    with pytest.raises(ValueError, match="FROZEN_SHA256_MISMATCH:manifest.json"):
        verify_frozen_checksums(tmp_path / "FROZEN_SHA256.json", base_dir=tmp_path)


def test_corpus_provenance_is_honestly_marked_unverified() -> None:
    raw, configs = load_corpus_fixture(DEFAULT_CORPUS)
    assert raw["provenance_verified"] is False
    assert set(configs) == {"fr", "nl"}
    for art in raw["articles"]:
        assert not str(art["source_uri"]).startswith("https://www.ejustice.just.fgov.be")


def test_duplicate_content_detection_catches_reworded_ids_and_cross_dataset_copies() -> None:
    manifest = json.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    other = json.loads(DEFAULT_OTHER_MANIFEST.read_text(encoding="utf-8"))

    # Real cross-dataset audit must have zero exact duplicate claims or non-corpus case sources.
    # Shared statutory corpus references (other_id starting with "corpus:") are explicitly reported.
    audit = audit_duplicate_content(manifest, other)
    assert audit["within_exact_duplicate_pairs"] == []
    assert audit["cross_exact_claims"] == []
    non_corpus_src_overlaps = [
        item for item in audit["cross_exact_sources"] if not item["other_id"].startswith("corpus:")
    ]
    assert non_corpus_src_overlaps == []
    assert len(audit["cross_exact_sources"]) == 6  # Shared Belgian Civil Code art. 8.4 text only
    assert all(item["other_id"] == "corpus:8.4" for item in audit["cross_exact_sources"])

    # Negative test: duplicating content under a DIFFERENT case_id MUST be caught.
    mutated = copy.deepcopy(manifest)
    dup_case = copy.deepcopy(mutated["cases"][0])
    dup_case["case_id"] = "BL-SYNTH-DIFFERENT-ID"
    mutated["cases"][1] = dup_case
    caught = audit_duplicate_content(mutated, other)
    assert len(caught["within_exact_duplicate_pairs"]) == 1
    assert caught["within_exact_duplicate_pairs"][0]["case_id"] == "BL-SYNTH-DIFFERENT-ID"

    # Negative test: copying an existing case from another dataset under a new ID MUST be caught.
    mutated_cross = copy.deepcopy(manifest)
    first_other_text = next(
        v
        for c in other["cases"]
        for v in c.get("input", {}).values()
        if isinstance(v, str) and len(v.strip()) >= 30
    )
    mutated_cross["cases"][0]["claim_quote"] = first_other_text
    caught_cross = audit_duplicate_content(mutated_cross, other)
    assert len(caught_cross["cross_exact_claims"]) >= 1


def test_confusion_matrix_metrics_never_hardcode_false_confirmations() -> None:
    # reservation_cue miss -> false_confirmation
    rc_miss = classify_outcome(check_type="reservation_cue", expected="cue_detected", actual="no_cue")
    assert rc_miss["false_confirmation"] is True
    assert rc_miss["passed"] is False

    # status_mismatch miss -> false_confirmation AND missed_contradiction
    sm_miss = classify_outcome(check_type="status_mismatch", expected="status_mismatch", actual="no_mismatch")
    assert sm_miss["false_confirmation"] is True
    assert sm_miss["missed_contradiction"] is True

    # conflict_pair miss -> false_confirmation AND missed_contradiction
    cp_miss = classify_outcome(check_type="conflict_pair", expected="conflict_detected", actual="no_conflict")
    assert cp_miss["false_confirmation"] is True
    assert cp_miss["missed_contradiction"] is True

    # false_alarm on faithful match
    fa = classify_outcome(check_type="fact_comparison", expected="value_match", actual="candidate_difference")
    assert fa["false_alarm"] is True
    assert fa["false_confirmation"] is False

    # unexpected abstention on definite legal PASS
    ab = classify_outcome(check_type="legal_reference", expected="PASS", actual="UNDETERMINED")
    assert ab["unexpected_abstention"] is True
    assert ab["expected_abstention"] is False

    # legal UNVERIFIED falsely passing as PASS -> false_confirmation
    leg_fc = classify_outcome(check_type="legal_reference", expected="UNVERIFIED", actual="PASS")
    assert leg_fc["false_confirmation"] is True


def test_multi_assertion_extraction_fixture_and_partial_recall_scoring() -> None:
    payload = json.loads(DEFAULT_EXTRACTION.read_text(encoding="utf-8"))
    summary = validate_extraction_documents(payload)
    assert summary["document_count"] == 2
    assert summary["multi_assertion_paragraphs"] == summary["total_paragraphs"] == 8
    assert summary["total_annotated_claims"] == 22

    # Simulate extracting only 1 assertion per paragraph + 1 hallucinated unanchored quote
    fr_doc = payload["documents"][0]
    partial_preds = []
    seen_paras: set[int] = set()
    for claim in fr_doc["expected_claims"]:
        if claim["paragraph_ordinal"] not in seen_paras:
            seen_paras.add(claim["paragraph_ordinal"])
            partial_preds.append({
                "part": claim["part"],
                "paragraph_ordinal": claim["paragraph_ordinal"],
                "start": claim["start"],
                "end": claim["end"],
                "exact_quote": claim["exact_quote"],
            })
    partial_preds.append({
        "part": "word/document.xml",
        "paragraph_ordinal": 1,
        "start": 0,
        "end": 25,
        "exact_quote": "HALLUCINATED QUOTE TEXT!!",
    })
    score = score_extraction_document(fr_doc, partial_preds)
    assert score["exact_span"]["tp"] == 4
    assert score["exact_span"]["fn"] == 7
    assert score["exact_span"]["recall"] == pytest.approx(4 / 11)
    assert score["exact_span"]["recall"] < 0.5  # Never falsely reported as 100%!
    assert score["multi_assertion_paragraphs_fully_recovered"] == 0
    assert score["unanchored_rejected"] == 1
    assert len(score["missed_assertion_ids"]) == 7


def test_offline_benchmark_separates_component_and_end_to_end_layers() -> None:
    report = run_offline_benchmark()
    assert report["paid_ai_calls"] == 0
    assert report["benchmark_role"] == "synthetic_regression_benchmark"
    assert report["independent_lawyer_review"] == "pending"
    assert report["frozen_integrity"]["verified"] is True
    assert report["corpus_provenance"]["provenance_verified"] is False
    assert set(report["by_category"]) == set(REQUIRED_CATEGORIES)

    comp = report["component_level"]
    assert comp["preextracted_only"]["cases"] == 6
    assert comp["raw_text_modules_only"]["cases"] == 66
    assert comp["overall"]["cases"] == 72
    assert comp["overall"]["passed"] == 72
    assert comp["overall"]["false_confirmations"] == 0
    assert comp["overall"]["missed_contradictions"] == 0
    assert comp["overall"]["false_alarms"] == 0
    assert comp["overall"]["unexpected_abstentions"] == 0
    assert comp["by_language"]["fr"]["passed"] == comp["by_language"]["fr"]["cases"] == 36
    assert comp["by_language"]["nl"]["passed"] == comp["by_language"]["nl"]["cases"] == 36

    e2e = report["end_to_end"]
    assert e2e["status"] == "not_run_requires_authorized_live_luna_and_decision1"
    assert e2e["semantic_only_cases_pending"] == 28
    assert e2e["luna_live_extraction"] == "not_run_zero_paid_ai"
    assert e2e["decision1_live_semantic"] == "not_run_zero_paid_ai"
    assert e2e["planned_live_budget"]["total_calls_claims_100_max"] == 126
    assert e2e["planned_live_budget"]["zero_automatic_retries"] is True
