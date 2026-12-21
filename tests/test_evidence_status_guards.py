"""Balanced 40-case FR/NL regression suite for deterministic evidence-status guards."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.litigation import exhibit_passages
from application.litigation.evidence_status_guards import (
    KIND_CONTRADICTORY_EVIDENCE,
    KIND_INVOICE_ISSUED_NOT_PAID,
    KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    RESOLUTION_CONFIRMED_ACROSS_PASSAGES,
    RULES,
    detect_evidence_status_guard,
    expert_conclusion_mismatch,
    invoice_payment_mismatch,
    reconcile_evidence_status_passages,
)
from scripts.neutral_decision_benchmark import effective_engine

# (case_id, language, category, claim, excerpt, expected_kind)
CASES: list[tuple[str, str, str, str, str, str | None]] = [
    # --- Invoice vs Payment: FR (10 cases: 3 positive + 7 counterexamples) ---
    (
        "ESG-INV-FR-01",
        "fr",
        "invoice_positive",
        "Le client a payé 18.000 EUR le 12 avril 2024.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, mentionnant 'à payer sous 30 jours'.",
        KIND_INVOICE_ISSUED_NOT_PAID,
    ),
    (
        "ESG-INV-FR-02",
        "fr",
        "invoice_positive",
        "La société a réglé la facture n° 2024-215 de 7.500 EUR.",
        "Facture n° 2024-215 envoyée le 5 mai 2024 pour 7.500 EUR, demeurant impayée à ce jour.",
        KIND_INVOICE_ISSUED_NOT_PAID,
    ),
    (
        "ESG-INV-FR-03",
        "fr",
        "invoice_positive",
        "La facture n° 2024-301 a été acquittée sans réserve.",
        "Facture n° 2024-301 établie le 10 juin 2024, payable à 15 jours, non payée à l'échéance.",
        KIND_INVOICE_ISSUED_NOT_PAID,
    ),
    (
        "ESG-INV-FR-04",
        "fr",
        "invoice_negation",
        "Le client n'a pas payé la facture de 18.000 EUR.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours.",
        None,
    ),
    (
        "ESG-INV-FR-05",
        "fr",
        "invoice_partial_claim",
        "Le client a payé un acompte de 5.000 EUR.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 5.000 EUR, à payer sous 30 jours.",
        None,
    ),
    (
        "ESG-INV-FR-06",
        "fr",
        "invoice_partial_excerpt",
        "Le client a versé 18.000 EUR sur la facture.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR ; règlement partiel constaté, solde à payer.",
        None,
    ),
    (
        "ESG-INV-FR-07",
        "fr",
        "invoice_confirmed",
        "Le client a payé 18.000 EUR.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, payée le 15 avril 2024.",
        None,
    ),
    (
        "ESG-INV-FR-08",
        "fr",
        "invoice_unrelated_id",
        "Le client a payé la facture n° 2024-999 de 18.000 EUR.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours.",
        None,
    ),
    (
        "ESG-INV-FR-09",
        "fr",
        "invoice_unrelated_amount",
        "Le client a payé 5.000 EUR le 12 avril 2024.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours.",
        None,
    ),
    (
        "ESG-INV-FR-10",
        "fr",
        "invoice_conditional",
        "Si le client a payé 18.000 EUR, la pénalité n'est pas due.",
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours.",
        None,
    ),
    # --- Invoice vs Payment: NL (10 cases: 3 positive + 7 counterexamples) ---
    (
        "ESG-INV-NL-01",
        "nl",
        "invoice_positive",
        "De klant betaalde 18.000 EUR op 12 april 2024.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, met vermelding 'betaalbaar binnen 30 dagen'.",
        KIND_INVOICE_ISSUED_NOT_PAID,
    ),
    (
        "ESG-INV-NL-02",
        "nl",
        "invoice_positive",
        "De vennootschap heeft factuur nr. 2024-215 van 7.500 EUR voldaan.",
        "Factuur nr. 2024-215 verzonden op 5 mei 2024 voor 7.500 EUR, tot op heden onbetaald.",
        KIND_INVOICE_ISSUED_NOT_PAID,
    ),
    (
        "ESG-INV-NL-03",
        "nl",
        "invoice_positive",
        "De factuur nr. 2024-301 werd zonder voorbehoud vereffend.",
        "Factuur nr. 2024-301 opgesteld op 10 juni 2024, te betalen binnen 15 dagen, niet betaald op vervaldag.",
        KIND_INVOICE_ISSUED_NOT_PAID,
    ),
    (
        "ESG-INV-NL-04",
        "nl",
        "invoice_negation",
        "De klant heeft de factuur van 18.000 EUR niet betaald.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, betaalbaar binnen 30 dagen.",
        None,
    ),
    (
        "ESG-INV-NL-05",
        "nl",
        "invoice_partial_claim",
        "De klant betaalde een voorschot van 5.000 EUR.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 5.000 EUR, betaalbaar binnen 30 dagen.",
        None,
    ),
    (
        "ESG-INV-NL-06",
        "nl",
        "invoice_partial_excerpt",
        "De klant heeft 18.000 EUR overgeschreven.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR; gedeeltelijke betaling, saldo nog te betalen.",
        None,
    ),
    (
        "ESG-INV-NL-07",
        "nl",
        "invoice_confirmed",
        "De klant heeft 18.000 EUR betaald.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, betaling ontvangen op 15 april 2024.",
        None,
    ),
    (
        "ESG-INV-NL-08",
        "nl",
        "invoice_unrelated_id",
        "De klant betaalde factuur nr. 2024-999 van 18.000 EUR.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, betaalbaar binnen 30 dagen.",
        None,
    ),
    (
        "ESG-INV-NL-09",
        "nl",
        "invoice_unrelated_amount",
        "De klant betaalde 5.000 EUR op 12 april 2024.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, betaalbaar binnen 30 dagen.",
        None,
    ),
    (
        "ESG-INV-NL-10",
        "nl",
        "invoice_conditional",
        "Indien de klant 18.000 EUR heeft betaald, vervalt de vertragingsboete.",
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, betaalbaar binnen 30 dagen.",
        None,
    ),
    # --- Expert Preliminary vs Definitive: FR (10 cases: 3 positive + 7 counterexamples) ---
    (
        "ESG-EXP-FR-01",
        "fr",
        "expert_positive",
        "L'expert judiciaire a conclu à la responsabilité exclusive du sous-traitant électrique.",
        "Rapport préliminaire de l'expert du 19 mai 2024 : l'origine exacte du sinistre demeure à déterminer après essais complémentaires en laboratoire.",
        KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    ),
    (
        "ESG-EXP-FR-02",
        "fr",
        "expert_positive",
        "Le rapport d'expertise a définitivement établi une faute établie de l'entrepreneur.",
        "Avis provisoire d'expertise : des examens complémentaires sont nécessaires avant toute conclusion.",
        KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    ),
    (
        "ESG-EXP-FR-03",
        "fr",
        "expert_positive",
        "L'expert conclut à une cause établie du dégât des eaux.",
        "Note d'expertise non définitive : la cause reste à déterminer en attente des résultats techniques.",
        KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    ),
    (
        "ESG-EXP-FR-04",
        "fr",
        "expert_negation",
        "L'expert judiciaire n'a pas conclu à la responsabilité exclusive du sous-traitant.",
        "Rapport préliminaire de l'expert : origine demeure à déterminer.",
        None,
    ),
    (
        "ESG-EXP-FR-05",
        "fr",
        "expert_already_preliminary",
        "Le rapport préliminaire de l'expert a conclu à une piste technique à vérifier.",
        "Rapport préliminaire de l'expert du 19 mai 2024 : essais complémentaires requis.",
        None,
    ),
    (
        "ESG-EXP-FR-06",
        "fr",
        "expert_final_report",
        "L'expert a conclu à la responsabilité exclusive du sous-traitant.",
        "Après le rapport préliminaire, le rapport définitif de l'expert a conclu définitivement à la responsabilité exclusive du sous-traitant.",
        None,
    ),
    (
        "ESG-EXP-FR-07",
        "fr",
        "expert_conditional",
        "Si l'expert a conclu à la responsabilité exclusive, le dommage est intégralement réparé.",
        "Rapport préliminaire de l'expert du 19 mai 2024 : origine à déterminer.",
        None,
    ),
    (
        "ESG-EXP-FR-08",
        "fr",
        "expert_unrelated_ref",
        "Dans le dossier 2024-88, l'expert a conclu à la responsabilité exclusive.",
        "Dossier 2024-11 : rapport préliminaire de l'expert, essais complémentaires en cours.",
        None,
    ),
    (
        "ESG-EXP-FR-09",
        "fr",
        "expert_missing_context",
        "Le conseil d'administration a conclu à la cession du local.",
        "Décision provisoire du conseil d'administration, analyse complémentaire requise.",
        None,
    ),
    (
        "ESG-EXP-FR-10",
        "fr",
        "expert_unrelated_amount",
        "L'expert a conclu à un dommage définitivement établi de 12.000 EUR.",
        "Rapport préliminaire de l'expert : estimation provisoire de 45.000 EUR, reste à déterminer.",
        None,
    ),
    # --- Expert Preliminary vs Definitive: NL (10 cases: 3 positive + 7 counterexamples) ---
    (
        "ESG-EXP-NL-01",
        "nl",
        "expert_positive",
        "De gerechtsdeskundige besloot tot de uitsluitende aansprakelijkheid van de onderaannemer elektriciteit.",
        "Voorlopig deskundigenverslag van 19 mei 2024: de precieze oorzaak van de schade kan pas na bijkomende labotests worden vastgesteld.",
        KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    ),
    (
        "ESG-EXP-NL-02",
        "nl",
        "expert_positive",
        "De deskundige heeft een fout vastgesteld in het dakwerk.",
        "Voorlopig verslag: bijkomend onderzoek is vereist; oorzaak blijft te bepalen.",
        KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    ),
    (
        "ESG-EXP-NL-03",
        "nl",
        "expert_positive",
        "Het deskundigenverslag heeft de oorzaak vastgesteld van de lekkage.",
        "Niet definitief deskundigenonderzoek: nog te bepalen in afwachting van verdere analyse.",
        KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
    ),
    (
        "ESG-EXP-NL-04",
        "nl",
        "expert_negation",
        "De gerechtsdeskundige heeft niet besloten tot uitsluitende aansprakelijkheid.",
        "Voorlopig deskundigenverslag van 19 mei 2024: oorzaak nog te bepalen.",
        None,
    ),
    (
        "ESG-EXP-NL-05",
        "nl",
        "expert_already_preliminary",
        "Het voorlopig deskundigenverslag besloot tot een eerste hypothese.",
        "Voorlopig deskundigenverslag van 19 mei 2024: bijkomend onderzoek vereist.",
        None,
    ),
    (
        "ESG-EXP-NL-06",
        "nl",
        "expert_final_report",
        "De gerechtsdeskundige besloot tot uitsluitende aansprakelijkheid van de dakwerker.",
        "Na het voorlopig verslag heeft het definitief verslag de uitsluitende aansprakelijkheid van de dakwerker definitief vastgesteld.",
        None,
    ),
    (
        "ESG-EXP-NL-07",
        "nl",
        "expert_conditional",
        "Indien de gerechtsdeskundige besloot tot uitsluitende aansprakelijkheid, volgt volledige vergoeding.",
        "Voorlopig deskundigenverslag: bijkomende labotests vereist.",
        None,
    ),
    (
        "ESG-EXP-NL-08",
        "nl",
        "expert_unrelated_ref",
        "In dossier 2024-88 besloot de deskundige tot uitsluitende aansprakelijkheid.",
        "Dossier 2024-11: voorlopig deskundigenverslag, bijkomend onderzoek nodig.",
        None,
    ),
    (
        "ESG-EXP-NL-09",
        "nl",
        "expert_missing_context",
        "De raad van bestuur besloot tot de verkoop van het pand.",
        "Voorlopig verslag van de vergadering, nog te bepalen.",
        None,
    ),
    (
        "ESG-EXP-NL-10",
        "nl",
        "expert_unrelated_amount",
        "De deskundige heeft een schade van 12.000 EUR definitief vastgesteld.",
        "Voorlopig deskundigenverslag: raming van 45.000 EUR blijft te bepalen.",
        None,
    ),
]


def test_case_set_is_balanced_40_fr_nl() -> None:
    assert len(CASES) == 40
    assert sum(1 for _, lang, *_ in CASES if lang == "fr") == 20
    assert sum(1 for _, lang, *_ in CASES if lang == "nl") == 20
    assert len({cid for cid, *_ in CASES}) == 40
    assert RULES == "evidence-status-guard-v4"


@pytest.mark.parametrize(
    "case_id,language,category,claim,excerpt,expected_kind",
    CASES,
    ids=[c[0] for c in CASES],
)
def test_evidence_status_guard_cases(
    case_id: str,
    language: str,
    category: str,
    claim: str,
    excerpt: str,
    expected_kind: str | None,
) -> None:
    del case_id, language, category
    result = detect_evidence_status_guard(claim, excerpt)
    if expected_kind is None:
        assert result is None
    else:
        assert result is not None
        assert result["kind"] == expected_kind
        assert result["claim_cue"]
        assert result["passage_cue"]


def test_legacy_exhibit_passages_rules_remain_immutable() -> None:
    assert exhibit_passages.RULES_V2 == "status-cue-v2"
    assert exhibit_passages.RULES == "status-cue-v3"


def test_effective_engine_never_overrides_existing_deterministic_verdict() -> None:
    case = {
        "claim_quote": "Le client a payé 18.000 EUR le 12 avril 2024.",
        "source_paragraphs": {
            "p2": "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours."
        },
    }
    assert effective_engine(case, "FAIL") == "FAIL"
    assert effective_engine(case, "conflict_detected") == "conflict_detected"
    assert effective_engine(case, "status_mismatch") == "status_mismatch"
    assert effective_engine(case, "PASS") == "PASS"
    assert effective_engine(case, "not_assessed_by_deterministic") == KIND_INVOICE_ISSUED_NOT_PAID


def test_direct_guard_functions_match_expected_shapes() -> None:
    assert invoice_payment_mismatch("", "facture émise") is None
    assert expert_conclusion_mismatch("L'expert a conclu", "") is None


_PARITY_FIXTURE = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "evidence_status_reconciliation_parity.json").read_text(
        encoding="utf-8"
    )
)
_PARITY_CASES = _PARITY_FIXTURE["cases"]


def test_cross_passage_parity_fixture_is_balanced_56_fr_nl() -> None:
    assert len(_PARITY_CASES) == 56
    assert sum(1 for c in _PARITY_CASES if c["language"] == "fr") == 28
    assert sum(1 for c in _PARITY_CASES if c["language"] == "nl") == 28
    assert len({c["case_id"] for c in _PARITY_CASES}) == 56


@pytest.mark.parametrize("case", _PARITY_CASES, ids=[c["case_id"] for c in _PARITY_CASES])
def test_cross_passage_reconciliation_parity(case: dict[str, object]) -> None:
    claim = str(case["claim"])
    passages = [str(p) for p in case["passages"]]  # type: ignore[attr-defined]
    res = reconcile_evidence_status_passages(claim, passages)
    assert res["resolution"] == case["expected_resolution"]
    assert res["kind"] == case["expected_kind"]

    # Also verify benchmark effective_engine matches reconciliation when legacy deterministic did not assess.
    bench_case = {
        "claim_quote": claim,
        "source_paragraphs": {f"p{i + 1}": p for i, p in enumerate(passages)},
    }
    expected_engine = case["expected_kind"] or "not_assessed_by_deterministic"
    assert effective_engine(bench_case, "not_assessed_by_deterministic") == expected_engine
    # Never overrides existing deterministic verdict.
    assert effective_engine(bench_case, "FAIL") == "FAIL"


def test_cross_passage_reconciliation_handles_subsequent_confirmation_and_contradiction() -> None:
    confirmed = reconcile_evidence_status_passages(
        "Le client a payé la facture n° 2025-700 de 9.500 EUR.",
        [
            "Facture n° 2025-700 émise le 3 mars 2025 pour 9.500 EUR, à payer sous 30 jours.",
            "Virement bancaire reçu le 10 mars 2025 : facture n° 2025-700 de 9.500 EUR payée.",
        ],
    )
    assert confirmed["resolution"] == RESOLUTION_CONFIRMED_ACROSS_PASSAGES
    assert confirmed["kind"] is None
    assert confirmed["warning_passage_index"] == 0
    assert confirmed["confirming_passage_index"] == 1

    contradicted = reconcile_evidence_status_passages(
        "Le client a payé la facture n° 2025-700 de 9.500 EUR.",
        [
            "Facture n° 2025-700 payée le 10 mars 2025 pour 9.500 EUR.",
            "Virement rejeté le 14 mars 2025 pour la facture n° 2025-700, sans provision.",
        ],
    )
    assert contradicted["kind"] == KIND_CONTRADICTORY_EVIDENCE
    assert contradicted["contradicting_passage_index"] == 1
