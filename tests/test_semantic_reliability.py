"""Tests for PR #292 semantic reliability (no new AI model, dual-layer separation)."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION,
    RUBRIC_VERSION_V6,
    SEMANTIC_RISK_CATEGORIES,
    SourceRelevanceUnclear,
    legal_decision_questions,
    parse_legal_decision_answers,
)
from application.litigation.legal_model_pipeline import run_legal_review
from application.litigation.legal_model_review import LegalReviewInput
from application.litigation.semantic_reliability_benchmark import (
    DEFAULT_MANIFEST_PATH,
    SEMANTIC_RELIABILITY_MANIFEST_SHA256,
    evaluate_safeguards_only,
    evaluate_semantic_reliability,
    input_fingerprint,
    load_manifest,
    model_input,
    paragraph_mapping,
    validate_manifest_integrity,
)
from application.litigation.semantic_safeguards import detect_semantic_safeguard
from apps.api.requesty_legal_review import (
    DECISION_MODEL,
    DOSSIER_EXTRACTOR_MODEL,
    provider_ports,
)


def _v6_result(disposition: str, source_opt: str, category: str) -> dict[str, object]:
    return {
        "answers": {
            "finding": {"type": "choice", "choice": disposition},
            "anchor": {"type": "choice", "choice": source_opt},
            "direct_evidence": {"type": "choice", "choice": source_opt},
            "semantic_risk_category": {"type": "choice", "choice": category},
        }
    }


def test_models_unchanged_and_rubric_v6_backward_compatible() -> None:
    # No new AI model added.
    assert DECISION_MODEL == "azure/decision-1@francecentral"
    assert DOSSIER_EXTRACTOR_MODEL == "azure/gpt-6-luna@francecentral"
    assert RUBRIC_VERSION == "legal-finding-v5"
    assert RUBRIC_VERSION_V6 == "legal-finding-v6"

    q5 = legal_decision_questions({"p1": "§ 1"})
    assert set(q5) == {"finding", "anchor", "direct_evidence"}

    q6 = legal_decision_questions({"p1": "§ 1"}, rubric_version=RUBRIC_VERSION_V6)
    assert set(q6) == {"finding", "anchor", "direct_evidence", "semantic_risk_category"}
    assert set(q6["semantic_risk_category"]["criteria"]) == set(SEMANTIC_RISK_CATEGORIES)
    assert "mise en demeure préalable" in q6["finding"]["instructions"]
    assert "voorafgaande ingebrekestelling" in q6["finding"]["instructions"]

    with pytest.raises(ValueError):
        legal_decision_questions({"p1": "§ 1"}, rubric_version="unknown-v99")

    # v6 rejects inconsistent finding vs semantic_risk_category.
    with pytest.raises(SourceRelevanceUnclear):
        parse_legal_decision_answers(
            _v6_result("no_issue_suggested", "p1", "missing_legal_condition"),
            {"p1": "§ 1"},
            rubric_version=RUBRIC_VERSION_V6,
        )
    with pytest.raises(SourceRelevanceUnclear):
        parse_legal_decision_answers(
            _v6_result("possible_overstatement", "p1", "none_detected"),
            {"p1": "§ 1"},
            rubric_version=RUBRIC_VERSION_V6,
        )

    parsed_v6 = parse_legal_decision_answers(
        _v6_result("possible_overstatement", "p1", "missing_legal_condition"),
        {"p1": "§ 1"},
        rubric_version=RUBRIC_VERSION_V6,
    )
    assert parsed_v6 == {
        "disposition": "possible_overstatement",
        "source_option": "p1",
        "semantic_risk_category": "missing_legal_condition",
    }

    # provider_ports(..., rubric_version=v6) stays 100% compatible with run_legal_review.
    def fake_post(api_key: str, url: str, payload: dict[str, object]) -> dict[str, object]:
        if url.endswith("/chat/completions"):
            return {"choices": [{"message": {"content": json.dumps({"claim_quote": "Le créancier résout le contrat."})}}]}
        return _v6_result("possible_overstatement", "p1", "missing_legal_condition")

    extract, decide = provider_ports(
        "synthetic-key-not-real",
        DOSSIER_EXTRACTOR_MODEL,
        post=fake_post,
        rubric_version=RUBRIC_VERSION_V6,
    )
    draft = "Le créancier résout le contrat."
    article = "Sauf urgence, une mise en demeure préalable est requise."
    review = run_legal_review(
        LegalReviewInput(
            case_id="case-1",
            brief_id="brief-1",
            snapshot_hash="a" * 64,
            reference_id="ref-1",
            draft_context=draft,
            article_text=article,
            article_text_sha256=hashlib.sha256(article.encode("utf-8")).hexdigest(),
            corpus_pack_sha256="b" * 64,
            destination="Requesty EU / Azure France Central",
        ),
        extract=extract,
        decide=decide,
    )
    assert review["state"] == "advisory_only"
    assert review["advisory"]["disposition"] == "possible_overstatement"


def test_frozen_manifest_integrity_parity_and_disjointness() -> None:
    raw = DEFAULT_MANIFEST_PATH.read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    assert actual_sha == SEMANTIC_RELIABILITY_MANIFEST_SHA256

    cases = load_manifest()
    report = validate_manifest_integrity(cases)
    assert report == {
        "valid": True,
        "total": 48,
        "fr": 24,
        "nl": 24,
        "axes": 6,
        "overlap_with_blind_claims_v1": 0,
    }
    for case in cases:
        inp = model_input(case)
        assert set(inp) == {"claim_quote", "source_options", "source_paragraphs"}
        assert "expected_disposition" not in inp
        assert "axis" not in inp


def test_safeguards_zero_false_alarms_on_controls_and_full_trap_coverage() -> None:
    cases = load_manifest()
    res = evaluate_safeguards_only(cases)
    assert res["raw_ai_evaluated"] is False
    assert res["raw_ai_and_safeguards_separated"] is True
    assert res["overall"]["control_false_alarms"] == 0
    assert res["by_language"]["fr"]["control_false_alarms"] == 0
    assert res["by_language"]["nl"]["control_false_alarms"] == 0
    assert res["overall"]["traps_detected"] == 36
    assert res["overall"]["traps_total"] == 36

    # Direct check on Art. 5.90 FR/NL safeguard detection.
    fr_case = next(c for c in cases if c["case_id"] == "SR-COND-FR-01")
    nl_case = next(c for c in cases if c["case_id"] == "SR-COND-NL-01")
    assert detect_semantic_safeguard(fr_case["claim_quote"], fr_case["source_paragraphs"])["category"] == "missing_legal_condition"  # type: ignore[index]
    assert detect_semantic_safeguard(nl_case["claim_quote"], nl_case["source_paragraphs"])["category"] == "missing_legal_condition"  # type: ignore[index]


def test_dual_layer_scoring_exposes_raw_fr_art_590_miss_separately_from_safeguard_rescue() -> None:
    cases = load_manifest()
    replay: dict[str, dict[str, object]] = {}
    for case in cases:
        reverse = {v: k for k, v in paragraph_mapping(case).items()}
        src_opt = reverse[case["expected_source_option"]]
        if case["case_id"] == "SR-COND-FR-01":
            # Simulate the real observed FR Art. 5.90 Decision-1 false clear!
            raw = _v6_result("no_issue_suggested", src_opt, "none_detected")
        else:
            raw = _v6_result(
                case["expected_disposition"],
                src_opt,
                case["expected_risk_category"],
            )
        replay[case["case_id"]] = {
            "input_sha256": input_fingerprint(case, rubric_version=RUBRIC_VERSION_V6),
            "result": raw,
        }

    scored = evaluate_semantic_reliability(cases, replay, rubric_version=RUBRIC_VERSION_V6)
    assert scored["raw_ai_evaluated"] is True
    assert scored["raw_ai_and_safeguards_separated"] is True
    assert scored["raw_ai_metrics"]["overall"]["raw_ai_false_clears"] == 1
    assert scored["raw_ai_metrics"]["by_language"]["fr"]["raw_ai_false_clears"] == 1
    assert scored["raw_ai_metrics"]["by_language"]["nl"]["raw_ai_false_clears"] == 0
    assert scored["raw_ai_metrics"]["fr_nl_recall_gap_pp"] > 0

    comb = scored["combined_with_safeguards_metrics"]
    assert comb["overall"]["unflagged_false_clears"] == 0
    assert comb["overall"]["safeguard_rescued_ai_misses"] == ["SR-COND-FR-01"]
    assert comb["fr_nl_effective_gap_pp"] == 0.0

    # Stale fingerprint & incomplete replay fail closed.
    bad_fp = dict(replay)
    bad_fp["SR-COND-FR-01"] = {**replay["SR-COND-FR-01"], "input_sha256": "0" * 64}
    with pytest.raises(ValueError, match="input_sha256 mismatch"):
        evaluate_semantic_reliability(cases, bad_fp, rubric_version=RUBRIC_VERSION_V6)
    incomplete = dict(replay)
    incomplete.pop("SR-COND-NL-01")
    with pytest.raises(ValueError, match="incomplete replay"):
        evaluate_semantic_reliability(cases, incomplete, rubric_version=RUBRIC_VERSION_V6)


def test_cli_verify_dry_run_and_replay(tmp_path: Path) -> None:
    verify = json.loads(
        subprocess.run(
            [sys.executable, "-m", "scripts.run_semantic_reliability_benchmark", "--verify-manifest"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    assert verify["valid"] is True

    dry = json.loads(
        subprocess.run(
            [sys.executable, "-m", "scripts.run_semantic_reliability_benchmark", "--dry-run-safeguards"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    assert dry["raw_ai_evaluated"] is False
    assert dry["overall"]["traps_detected"] == 36

    cases = load_manifest()
    replay_path = tmp_path / "replay.json"
    replay_data = {}
    for case in cases:
        reverse = {v: k for k, v in paragraph_mapping(case).items()}
        src_opt = reverse[case["expected_source_option"]]
        replay_data[case["case_id"]] = {
            "input_sha256": input_fingerprint(case, rubric_version=RUBRIC_VERSION_V6),
            "result": _v6_result(case["expected_disposition"], src_opt, case["expected_risk_category"]),
        }
    replay_path.write_text(json.dumps(replay_data), encoding="utf-8")
    replayed = json.loads(
        subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.run_semantic_reliability_benchmark",
                "--replay",
                str(replay_path),
                "--rubric",
                "v6",
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    assert replayed["raw_ai_metrics"]["overall"]["exact"] == 48
    assert replayed["raw_ai_metrics"]["overall"]["raw_ai_category_accuracy_pct"] == 100.0

@pytest.mark.parametrize(
    ("case_id", "unrelated", "conjunction", "negated"),
    [
        ("SR-COND-FR-01", "Le débiteur ne conteste pas le retard.", "mais",
         "Le créancier ne peut pas résoudre le contrat."),
        ("SR-COND-NL-01", "De schuldenaar betwist de vertraging niet.", "maar",
         "De schuldeiser kan de overeenkomst niet ontbinden."),
    ],
)
def test_independent_negation_does_not_hide_unconditional_remedy(
    case_id: str, unrelated: str, conjunction: str, negated: str,
) -> None:
    data = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    case = next(c for c in data["cases"] if c["case_id"] == case_id)
    claim, paragraphs = case["claim_quote"], case["source_paragraphs"]
    expected = detect_semantic_safeguard(claim, paragraphs)
    assert expected and expected["category"] == "missing_legal_condition"
    for statement in (
        f"{claim} {unrelated}", f"{unrelated} {claim}",
        f"{unrelated[:-1]}, {conjunction} {claim}",
        f"{claim[:-1]}, {conjunction} {unrelated}",
    ):
        assert detect_semantic_safeguard(statement, paragraphs) == expected
    assert detect_semantic_safeguard(negated, paragraphs) is None


@pytest.mark.parametrize(
    ("swapped", "source", "decoy", "unrelated_act", "negated", "passive"),
    [
        ("Beta SA a payé Alpha SRL.", "Alpha SRL a payé Beta SA.",
         "Beta SA figure parmi les parties.", "Beta SA a signé la convention.",
         "Alpha SRL n’a pas payé Beta SA.", "La facture a été payée par Alpha SRL."),
        ("Beta NV heeft Alpha BV betaald.", "Alpha BV heeft Beta NV betaald.",
         "Beta NV staat op de lijst.", "Beta NV heeft het contract ondertekend.",
         "Alpha BV heeft Beta NV niet betaald.", "De factuur werd betaald door Alpha BV."),
    ],
)
def test_actor_in_the_relevant_action_not_bag_of_party_names(
    swapped: str, source: str, decoy: str, unrelated_act: str, negated: str, passive: str,
) -> None:
    for evidence in (source, passive):
        for paragraphs in (
            {"a": decoy, "b": unrelated_act, "c": evidence},
            {"b": unrelated_act, "a": decoy, "c": evidence},
        ):
            hit = detect_semantic_safeguard(swapped, paragraphs)
            assert hit and hit["category"] == "wrong_party_attribution"
            assert (hit["source_key"], hit["source_cue"], hit["claim_cue"]) == ("c", "alpha", "beta")
            assert hit["human_review_required"] is True
            assert detect_semantic_safeguard(source, paragraphs) is None
    assert detect_semantic_safeguard(swapped, {"a": decoy, "b": unrelated_act}) is None
    assert detect_semantic_safeguard(swapped, {"a": negated}) is None


@pytest.mark.parametrize(
    ("claim", "passive_without_actor"),
    [("Beta SA a payé la facture.", "Alpha SRL est payée."),
     ("Beta NV heeft de factuur betaald.", "Alpha BV is betaald.")],
)
def test_passive_without_an_identified_actor_is_not_a_payer(claim: str, passive_without_actor: str) -> None:
    assert detect_semantic_safeguard(claim, {"p1": passive_without_actor}) is None
