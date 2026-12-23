"""An article mentioned in a draft is not proof of its existence, currency or legal support."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import pytest

from application.litigation.belgian_corpus_reference import build_belgian_reference_pack
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.frontend_contract import DossierLegalCheckView
from application.litigation.statutory_benchmark import (
    CASE_PIN,
    DEFAULT,
    LABEL_PIN,
    evaluate,
    freeze,
    read_pinned,
)
from application.litigation.statutory_release import statutory_evidence
from scripts.run_statutory_benchmark import engine_observations

REGION = "word/document.xml"


@pytest.mark.parametrize("language,ref", [("fr", "Article 8.999 du Code civil"), ("nl", "Artikel 8.999 BW")])
@pytest.mark.parametrize("mode", ["no_pack", "empty_pack", "quarantined_pack"])
def test_unavailable_source_still_locates_each_draft_reference_without_a_finding_or_corpus_access(language, ref, mode):
    base = build_belgian_reference_pack().config
    config = None if mode == "no_pack" else (replace(base, records=()) if mode == "empty_pack"
                                              else replace(base, failures=("unapproved fixture",)))
    draft = f"Une formule / een formule: {ref}.\n{ref}.\nArticle 8.4 du contrat. Wet van 12 maart 1999."
    regions = {REGION: draft}
    with patch("application.litigation.dossier_legal_check.check_legal_references", side_effect=AssertionError):
        report = build_dossier_legal_check(regions, config)
    assert report["status"] == ("not_configured" if mode == "no_pack" else "corpus_unavailable")
    assert report["rows"] == [] and report["claim_support"] == "not_assessed"
    inv = report["unassessed_article_inventory"]
    assert inv["basis"] == "draft_syntax_only" and inv["source_check"] == "not_performed"
    assert inv["locations"] == [dict(region=REGION, start=start, end=start+len(ref), article="8.999",
                                     language=language) for start in [draft.index(ref), draft.rindex(ref)]]
    assert DossierLegalCheckView.model_validate(report).unassessed_article_inventory is not None
    assert reviewable_legal_findings(report, regions) == []
    record = statutory_evidence({"legal_check": report, "findings": []})
    assert record["rows"] == [] and record["unassessed_article_inventory"] == inv
    assert "Une formule" not in str(record)
    # Legacy reports stay exactly as frozen; do not graft in locators after signature.
    del report["unassessed_article_inventory"]
    assert "unassessed_article_inventory" not in statutory_evidence({"legal_check": report})


def test_damage_to_inventory_cannot_be_signaled_as_legal_evidence_and_limits_are_disclosed():
    ref = "Article 8.5 du Code civil."
    report = build_dossier_legal_check({"word/header1.xml": "x"*300001, REGION: "\n".join([ref]*203)}, None)
    inv = report["unassessed_article_inventory"]
    assert len(inv["locations"]) == 200 and inv["omitted_locations"] == 3
    assert inv["skipped_regions"] == ["word/header1.xml"] and inv["scanned_regions"] == [REGION]
    duplicate = deepcopy(report)
    duplicate["unassessed_article_inventory"]["locations"][1] = inv["locations"][0]
    with pytest.raises(ValueError):
        statutory_evidence({"legal_check": duplicate})
    with pytest.raises(ValueError):
        statutory_evidence({"legal_check": {**report, "status": "checked_scope", "corpus_pack_sha256": "a"*64}})
    inv["locations"][0]["source_sha256"] = "a"*64
    with pytest.raises(ValueError):
        statutory_evidence({"legal_check": report})


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_missed_wrong_and_missing_locators_remain_misses_not_fictional_success(language):
    c, gold = freeze(read_pinned(DEFAULT / "cases.json", CASE_PIN), read_pinned(DEFAULT / "labels.json", LABEL_PIN))
    subset = [case for case in c if case["language"] == language and case["id"].startswith(("B048", "B049", "B050"))]
    observed = engine_observations(subset)
    def score(obs):
        return evaluate(subset, gold, obs, origin="development_synthetic")["lanes"]["engine"][language]
    good = score(observed)
    assert good["citation_recall_all_labeled"]["numerator"] == good["locations_identified_without_source"] == 3
    assert good["correct_unavailable_source_abstentions_all_expected"]["numerator"] == 3
    assert good["exact_decisive_source_outcome_all_decisive_targets"]["denominator"] == 0
    assert good["missed_occurrence_case_ids"] == []
    # Remove a location, move a different location by a character, and omit a case entirely.
    bad = deepcopy(observed)
    del bad[0]["result"]["unassessed_article_inventory"]
    bad[1]["result"]["unassessed_article_inventory"]["locations"][0]["start"] += 1
    failed = score(bad[:2])
    assert failed["citation_recall_all_labeled"]["denominator"] == 3
    assert failed["citation_recall_all_labeled"]["numerator"] == failed["exact_engine_outcome_all_targets"]["numerator"] == 0
    assert failed["correct_unavailable_source_abstentions_all_expected"]["numerator"] == 0
    assert failed["missed_occurrence_case_ids"] == [case["id"] for case in subset]
    assert failed["extra_occurrence_case_ids"] == [subset[1]["id"]]


def test_refusing_a_case_that_should_be_decisive_never_counts_as_a_correct_source_check():
    c, gold = freeze(read_pinned(DEFAULT / "cases.json", CASE_PIN), read_pinned(DEFAULT / "labels.json", LABEL_PIN))
    c = c[:1]
    obs = engine_observations(c)
    inp = c[0]["input"]
    obs[0]["result"] = build_dossier_legal_check({inp["region"]: inp["claim_quote"]}, None)
    scored = evaluate(c, gold, obs, origin="development_synthetic")["lanes"]["engine"]["fr"]
    assert scored["citation_recall_all_labeled"]["numerator"] == 1
    assert scored["correct_unavailable_source_abstentions_all_expected"]["denominator"] == 0
    assert scored["exact_decisive_source_outcome_all_decisive_targets"]["denominator"] == 1
    assert scored["exact_engine_outcome_all_targets"]["numerator"] == scored["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 0
