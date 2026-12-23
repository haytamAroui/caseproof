"""Synthetic development controls; no real lawyer, remote publisher or AI is called."""
from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

import pytest

from application.litigation.statutory_benchmark import (
    CASE_PIN,
    DEFAULT,
    LABEL_PIN,
    blind_payload,
    digest,
    evaluate,
    freeze,
    holdout_check,
    input_id,
    read_pinned,
)
from scripts.prepare_statutory_dev_fixtures import build
from scripts.run_statutory_benchmark import engine_observations, main


def manifests():
    return read_pinned(DEFAULT / "cases.json", CASE_PIN), read_pinned(DEFAULT / "labels.json", LABEL_PIN)


def test_pins_pairing_no_labels_near_model_and_development_status(tmp_path: Path):
    inputs, labels = manifests()
    assert build() == (inputs, labels)  # reproducible without auditing the verifier's output
    cases, gold = freeze(inputs, labels)
    assert len(cases) == 100
    assert Counter(c["language"] for c in cases) == {"fr": 50, "nl": 50}
    assert Counter(v["category"] for v in gold.values()) == {
        "faithful": 20, "altered": 20, "historical": 16, "scope": 16, "false_positive": 14, "unsupported": 14,
    }
    assert {v["review_status"] for v in gold.values()} == {"developer_synthetic"}
    assert all(set(blind_payload(c)) == {"claim_quote", "source_options", "source_paragraphs"} for c in cases)
    assert len(gold["B010-fr"]["targets"]) == 2  # repeated citations are separate observations
    for language in ("fr", "nl"):
        assert gold[f"B046-{language}"]["targets"][0]["target"] == "UNDETERMINED"
    f = tmp_path / "manifest.json"
    f.write_text(json.dumps(inputs))
    with pytest.raises(ValueError, match="digest mismatch"):
        read_pinned(f, CASE_PIN)
    with pytest.raises(ValueError, match="held-out"):
        holdout_check(cases[:1], cases)


def test_real_engine_offline_and_missing_lanes_do_not_count_as_correct(tmp_path: Path):
    main(["--engine", "--output", str(tmp_path / "report.json")])
    result = json.loads((tmp_path / "report.json").read_text())
    assert result["inputs_sha256"] == CASE_PIN and result["labels_sha256"] == LABEL_PIN
    assert result["new_provider_calls"] == 0 and not result["release_approved"] and not result["practitioner_signoff_verified"]
    for lang in ("fr", "nl"):
        e = result["lanes"]["engine"][lang]
        assert e["states"]["evaluated"] == 50 and e["citation_recall_all_labeled"]["denominator"] == 44
        assert e["unavailable_scope_count"] >= 2
        for lane in ("raw_ai", "combined", "human"):
            unavailable = result["lanes"][lane][lang]
            assert unavailable["states"]["missing"] == 50 and unavailable["evaluated_outcome_accuracy"]["pct"] is None
            assert unavailable["false_clear_cases_per_evaluated"]["pct"] is None


def test_separate_lanes_do_not_mask_raw_false_clear_and_incomplete_denominators():
    cases, gold = freeze(*manifests())
    c = next(c for c in cases if gold[c["id"]]["category"] == "scope" and c["language"] == "fr")
    option = next(iter(blind_payload(c)["source_options"]))
    answers = {k: {"type": "choice", "choice": v} for k, v in
               {"finding": "no_issue_suggested", "anchor": option, "direct_evidence": option,
                "semantic_risk_category": "none_detected"}.items()}
    def rec(lane, result):
        return {"lane": lane, "id": c["id"], "input_sha256": input_id(c),
                "state": "evaluated", "evidence_ref": digest(result), "result": result}
    items = [rec("raw_ai", {"answers": answers}), rec("combined", {"disposition": "warning"}),
             {**rec("human", {}), "state": "refused"}]
    res = evaluate(cases, gold, items, origin="development_synthetic")["lanes"]
    assert res["raw_ai"]["fr"]["critical_false_clear_ids"] == [c["id"]]
    assert res["combined"]["fr"]["critical_false_clear_ids"] == []
    assert res["combined"]["fr"]["warning_recall_evaluated"]["pct"] == 100.0
    assert res["combined"]["fr"]["warning_recall_all_labeled"]["pct"] < 100.0
    assert res["human"]["fr"]["states"]["refused"] == 1
    assert res["raw_ai"]["matched_pairs"]["evaluated_both"] == 0
    with pytest.raises(ValueError, match="stale"):
        evaluate(cases, gold, [{**items[0], "input_sha256": "0"*64}], origin="development_synthetic")
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(cases, gold, [*items, items[0]], origin="development_synthetic")
    abstained = evaluate(cases, gold, [rec("raw_ai", {"state": "not_evaluated", "reason": "insufficient_context"})],
                         origin="development_synthetic")
    assert abstained["lanes"]["raw_ai"]["fr"]["abstentions"] == 1


def test_edition_swaps_cannot_score_faithful_quotes_and_unknown_is_not_native_pass():
    cases, gold = freeze(*manifests())
    c = cases[0]
    ref = engine_observations([c])[0]
    row = ref["result"]["rows"][0]
    assert row["status"] == "PASS"
    row["source_sha256"] = "0"*64
    report = evaluate([c], gold, [ref], origin="development_synthetic")["lanes"]["engine"]["fr"]
    assert report["source_edition_substitution_ids"] == report["critical_false_clear_ids"] == [c["id"]]
    assert report["exact_engine_outcome_all_targets"]["numerator"] == 0


def test_private_holdout_unadjudicated_excluded_and_no_implicit_practitioner_signoff():
    inp, lab = deepcopy(manifests())
    inp["origin"] = lab["origin"] = "private_for_review"
    for row in lab["labels"]:
        row["review_status"] = "pending"
    cases, gold = freeze(inp, lab)
    report = evaluate(cases, gold, [], origin="private_for_review")
    assert len(report["excluded"]) == 100
    assert report["lanes"]["engine"]["fr"]["citation_recall_all_labeled"]["pct"] is None
    assert not report["release_approved"] and not report["practitioner_signoff_verified"]
    lab["labels"][0]["review_status"] = "adjudicated"
    with pytest.raises(ValueError, match="receipt"):
        freeze(inp, lab)


def test_private_grounded_label_requires_both_digests_and_full_frozen_source_projection():
    inp, lab = deepcopy(manifests())
    inp["origin"] = lab["origin"] = "private_for_review"
    for row in lab["labels"]:
        row["review_status"] = "pending"
    label = lab["labels"][0]
    label.update({"review_status": "adjudicated", "adjudication_receipt": "a"*64})
    with pytest.raises(ValueError, match="identity"):
        freeze(inp, lab)
    tgt = label["targets"][0]
    binding = {"act": "synthetic-act", "article": tgt["article"], "edition": tgt["edition"], "language": "fr",
               "original_sha256": "b"*64, "derived_sha256": tgt["derived_sha256"], "source_kind": "fixture",
               "consolidated": False, "acquired_at": "2000-01-01"}
    tgt["edition_source"] = binding
    cases, gold = freeze(inp, lab)
    c = cases[0]
    ref = engine_observations([c])[0]
    row = ref["result"]["rows"][0]
    row["edition_source"] = {**binding, "original_sha256": "c"*64}
    report = evaluate([c], gold, [ref], origin="private_for_review")["lanes"]["engine"]["fr"]
    assert c["id"] in report["source_edition_substitution_ids"]


def test_foreign_corpus_pack_or_semantic_engine_upgrade_refused():
    cases, gold = freeze(*manifests())
    c = cases[0]
    for key, wrong in (("corpus_pack_sha256", "9"*64), ("claim_support", "confirmed")):
        ref = engine_observations([c])[0]
        ref["result"][key] = wrong
        with pytest.raises(ValueError):
            evaluate([c], gold, [ref], origin="development_synthetic")


def test_new_claim_reusing_normalized_source_text_is_not_blind():
    inputs, labels = manifests()
    cases, _ = freeze(inputs, labels)
    old = cases[0]
    new = deepcopy(old)
    new["input"]["claim_quote"] = "Unseen nonidentical claim"
    new["input"]["source_paragraphs"] = {"untrusted": "  " + next(iter(old["input"]["source_paragraphs"].values())).upper() + "\n"}
    with pytest.raises(ValueError, match="source content"):
        holdout_check([new], [old])
    new["input"]["source_paragraphs"] = {"allowed": "New independent wording"}
    holdout_check([new], [old])
