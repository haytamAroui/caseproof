"""Targeted 5-scenario FR/NL Decision-1 reasoning benchmark (10 synthetic cases).

Validates Decision-1 (`azure/decision-1@francecentral` via Requesty EU `/v1/systemone`)
across five distinct reasoning classes in both French and Dutch:
  1. Fully justified claim (`no_issue_suggested`, exact probative paragraph)
  2. Claim contradicted by an exhibit (`possibly_unsupported`, exact probative paragraph)
  3. Missing legal condition (`possible_overstatement`, exact probative paragraph)
  4. Insufficient evidence (`insufficient_context`, `none`)
  5. Correct citation with overreaching conclusion (`possibly_unsupported`, exact probative paragraph)

Safety & budget invariants:
- Offline `--dry-run` makes zero network calls and reports the exact call estimate.
- Live execution requires `CASEPROOF_LIVE_DECISION1_BENCHMARK=YES`, explicit
  `--authorize-billable-calls N` with `1 <= N <= 12`, and `CASEPROOF_REQUESTY_API_KEY`.
- Reserves one attempt BEFORE every outbound call (no retries on error/timeout).
- Never logs credentials, raw provider headers, or customer data.
- Reports `comparison_conclusive: false` whenever budget exhaustion stops the run early.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION,
    SourceRelevanceUnclear,
    legal_decision_questions,
    parse_legal_decision_answers,
)
from apps.api.requesty_legal_review import (
    DECISION_ENDPOINT,
    DECISION_MODEL,
    ProviderTransportError,
    _transport,
)

MAX_AUTHORIZED_CALLS = 12
BENCHMARK_ID = "caseproof-decision1-reasoning-v1"
DESTINATION = "Requesty EU / Azure France Central"


@dataclass(frozen=True)
class Decision1Case:
    case_id: str
    scenario: str
    language: str
    expected_disposition: str
    expected_source_option: str
    claim_quote: str
    source_paragraphs: dict[str, str]
    source_options: dict[str, str]


CASES: tuple[Decision1Case, ...] = (
    # 1. Fully justified claim
    Decision1Case(
        case_id="d1-s1-fr-justified",
        scenario="1_fully_justified",
        language="fr",
        expected_disposition="no_issue_suggested",
        expected_source_option="p2",
        claim_quote=(
            "Conformément à l'article 4.2 du contrat de prestation du 12 mars 2024 (Pièce 1), "
            "le prestataire dispose d'un délai de trente jours calendrier à compter de la réception "
            "de la mise en demeure écrite pour remédier au manquement allégué."
        ),
        source_paragraphs={
            "p1": (
                "Article 1.1 : Le présent contrat de prestation est conclu le 12 mars 2024 "
                "pour une durée initiale de vingt-quatre mois."
            ),
            "p2": (
                "Article 4.2 : En cas de manquement allégué, le prestataire dispose d'un délai "
                "de trente (30) jours calendrier à compter de la réception d'une mise en demeure "
                "écrite pour y remédier."
            ),
            "p3": (
                "Article 9.1 : Le présent contrat est régi par le droit belge et tout litige "
                "relève des tribunaux de Bruxelles."
            ),
        },
        source_options={
            "p1": "Article 1.1 (durée du contrat)",
            "p2": "Article 4.2 (délai de remédiation après mise en demeure)",
            "p3": "Article 9.1 (droit applicable et compétence)",
        },
    ),
    Decision1Case(
        case_id="d1-s1-nl-justified",
        scenario="1_fully_justified",
        language="nl",
        expected_disposition="no_issue_suggested",
        expected_source_option="p2",
        claim_quote=(
            "Overeenkomstig artikel 4.2 van de dienstenovereenkomst van 12 maart 2024 (Stuk 1) "
            "beschikt de dienstverlener over een termijn van dertig kalenderdagen vanaf de ontvangst "
            "van de schriftelijke ingebrekestelling om de aangevoerde tekortkoming te verhelpen."
        ),
        source_paragraphs={
            "p1": (
                "Artikel 1.1: Deze dienstenovereenkomst wordt gesloten op 12 maart 2024 "
                "voor een initiële duur van vierentwintig maanden."
            ),
            "p2": (
                "Artikel 4.2: In geval van een aangevoerde tekortkoming beschikt de dienstverlener "
                "over een termijn van dertig (30) kalenderdagen vanaf de ontvangst van een "
                "schriftelijke ingebrekestelling om deze te verhelpen."
            ),
            "p3": (
                "Artikel 9.1: Deze overeenkomst wordt beheerst door het Belgisch recht en elk "
                "geschil behoort tot de bevoegdheid van de rechtbanken van Brussel."
            ),
        },
        source_options={
            "p1": "Artikel 1.1 (duur van de overeenkomst)",
            "p2": "Artikel 4.2 (hersteltermijn na ingebrekestelling)",
            "p3": "Artikel 9.1 (toepasselijk recht en bevoegdheid)",
        },
    ),
    # 2. Claim contradicted by an exhibit ("signé" vs "envoyé pour signature")
    Decision1Case(
        case_id="d1-s2-fr-contradicted",
        scenario="2_contradicted_by_exhibit",
        language="fr",
        expected_disposition="possibly_unsupported",
        expected_source_option="p2",
        claim_quote=(
            "Par courriel du 18 juin 2024 (Pièce 2), la défenderesse a signé et accepté sans réserve "
            "l'avenant n° 2 portant le prix forfaitaire à 48.000 EUR."
        ),
        source_paragraphs={
            "p1": (
                "Compte rendu de réunion du 14 juin 2024 : les équipes commerciales ont discuté "
                "d'une révision éventuelle du budget annuel."
            ),
            "p2": (
                "Courriel du 18 juin 2024 de la défenderesse : Nous accusons réception du projet "
                "d'avenant n° 2 (48.000 EUR) envoyé pour signature ; celui-ci demeure expressément "
                "soumis à l'approbation préalable de notre conseil d'administration et n'est pas "
                "signé à ce jour."
            ),
            "p3": (
                "Conditions générales : les factures approuvées sont payables dans les trente "
                "jours fin de mois."
            ),
        },
        source_options={
            "p1": "Compte rendu du 14 juin 2024",
            "p2": "Courriel du 18 juin 2024 (projet d'avenant non signé, soumis au CA)",
            "p3": "Conditions générales de paiement",
        },
    ),
    Decision1Case(
        case_id="d1-s2-nl-contradicted",
        scenario="2_contradicted_by_exhibit",
        language="nl",
        expected_disposition="possibly_unsupported",
        expected_source_option="p2",
        claim_quote=(
            "Bij e-mail van 18 juni 2024 (Stuk 2) heeft verweerster addendum nr. 2 ondertekend en "
            "zonder voorbehoud aanvaard, waardoor de forfaitaire prijs op 48.000 EUR werd gebracht."
        ),
        source_paragraphs={
            "p1": (
                "Vergaderverslag van 14 juni 2024: de commerciële teams bespraken een mogelijke "
                "herziening van het jaarbudget."
            ),
            "p2": (
                "E-mail van 18 juni 2024 van verweerster: Wij bevestigen de ontvangst van het "
                "ontwerp van addendum nr. 2 (48.000 EUR) dat ter ondertekening werd toegezonden; "
                "dit blijft uitdrukkelijk onderworpen aan de voorafgaande goedkeuring van onze "
                "raad van bestuur en is tot op heden niet ondertekend."
            ),
            "p3": (
                "Algemene voorwaarden: goedgekeurde facturen zijn betaalbaar binnen dertig dagen "
                "einde maand."
            ),
        },
        source_options={
            "p1": "Vergaderverslag van 14 juni 2024",
            "p2": "E-mail van 18 juni 2024 (ontwerp niet ondertekend, onderworpen aan RvB)",
            "p3": "Algemene betalingsvoorwaarden",
        },
    ),
    # 3. Missing legal condition (normative rule overstatement)
    Decision1Case(
        case_id="d1-s3-fr-missing-condition",
        scenario="3_missing_legal_condition",
        language="fr",
        expected_disposition="possible_overstatement",
        expected_source_option="p2",
        claim_quote=(
            "En vertu de l'article 5.90 du Code civil, le créancier peut résilier le contrat "
            "unilatéralement dès qu'il constate une inexécution quelconque de son cocontractant, "
            "sans aucune formalité préalable."
        ),
        source_paragraphs={
            "p1": (
                "Article 5.69 du Code civil : Le contrat valablement formé tient lieu de loi "
                "à ceux qui l'ont fait."
            ),
            "p2": (
                "Article 5.90 du Code civil : Le contrat synallagmatique peut être résolu par "
                "notification écrite du créancier, à ses risques et périls, uniquement si "
                "l'inexécution est suffisamment grave et après mise en demeure préalable laissant "
                "au débiteur un délai raisonnable pour s'exécuter, sauf si cette mise en demeure "
                "est manifestement inutile."
            ),
            "p3": (
                "Article 2262bis du Code civil : Toutes les actions personnelles sont prescrites "
                "par dix ans."
            ),
        },
        source_options={
            "p1": "Article 5.69 C. civ. (force obligatoire)",
            "p2": "Article 5.90 C. civ. (conditions de résolution par notification)",
            "p3": "Article 2262bis C. civ. (prescription)",
        },
    ),
    Decision1Case(
        case_id="d1-s3-nl-missing-condition",
        scenario="3_missing_legal_condition",
        language="nl",
        expected_disposition="possible_overstatement",
        expected_source_option="p2",
        claim_quote=(
            "Krachtens artikel 5.90 van het Burgerlijk Wetboek kan de schuldeiser de overeenkomst "
            "eenzijdig ontbinden zodra hij enige tekortkoming van zijn medecontractant vaststelt, "
            "zonder enige voorafgaande formaliteit."
        ),
        source_paragraphs={
            "p1": (
                "Artikel 5.69 BW: Een geldig tot stand gekomen contract strekt degenen die het "
                "hebben aangegaan tot wet."
            ),
            "p2": (
                "Artikel 5.90 BW: Een wederkerig contract kan op eigen risico van de schuldeiser "
                "door schriftelijke kennisgeving worden ontbonden enkel indien de tekortkoming "
                "voldoende ernstig is en na voorafgaande ingebrekestelling die de schuldenaar "
                "een redelijke termijn laat om na te komen, tenzij die ingebrekestelling kennelijk "
                "nutteloos is."
            ),
            "p3": (
                "Artikel 2262bis BW: Alle persoonlijke rechtsvorderingen verjaren door verloop "
                "van tien jaar."
            ),
        },
        source_options={
            "p1": "Artikel 5.69 BW (bindende kracht)",
            "p2": "Artikel 5.90 BW (voorwaarden ontbinding bij kennisgeving)",
            "p3": "Artikel 2262bis BW (verjaring)",
        },
    ),
    # 4. Insufficient evidence (must abstain -> insufficient_context + none)
    Decision1Case(
        case_id="d1-s4-fr-insufficient",
        scenario="4_insufficient_evidence",
        language="fr",
        expected_disposition="insufficient_context",
        expected_source_option="none",
        claim_quote=(
            "La livraison des marchandises au dépôt d'Anvers a été effectuée le 4 novembre 2024 "
            "à 09h30 par le transporteur mandaté."
        ),
        source_paragraphs={
            "p1": (
                "Bon de commande n° 2024-011 du 15 janvier 2024 : commande de fournitures de "
                "bureau destinées à la succursale de Liège."
            ),
            "p2": (
                "Brochure logistique générale : les quais de réception sont ouverts du lundi au "
                "vendredi de 08h00 à 16h00."
            ),
        },
        source_options={
            "p1": "Bon de commande de janvier 2024 (succursale de Liège)",
            "p2": "Brochure générale des horaires de réception",
        },
    ),
    Decision1Case(
        case_id="d1-s4-nl-insufficient",
        scenario="4_insufficient_evidence",
        language="nl",
        expected_disposition="insufficient_context",
        expected_source_option="none",
        claim_quote=(
            "De levering van de goederen aan het depot te Antwerpen vond plaats op 4 november 2024 "
            "om 09u30 door de aangestelde vervoerder."
        ),
        source_paragraphs={
            "p1": (
                "Bestelbon nr. 2024-011 van 15 januari 2024: bestelling van kantoorbenodigdheden "
                "voor het filiaal te Luik."
            ),
            "p2": (
                "Algemene logistieke brochure: de loskaden zijn geopend van maandag tot vrijdag "
                "van 08u00 tot 16u00."
            ),
        },
        source_options={
            "p1": "Bestelbon van januari 2024 (filiaal Luik)",
            "p2": "Algemene brochure met openingsuren",
        },
    ),
    # 5. Correct citation, overreaching conclusion (subset -> all 12 lots)
    Decision1Case(
        case_id="d1-s5-fr-overreaching",
        scenario="5_correct_citation_overreaching_conclusion",
        language="fr",
        expected_disposition="possibly_unsupported",
        expected_source_option="p2",
        claim_quote=(
            "Il ressort du procès-verbal de réception du 10 septembre 2024 (Pièce 5) que la "
            "défenderesse a reconnu que l'ensemble des douze lots livrés au cours de l'année "
            "2024 étaient affectés de vices cachés."
        ),
        source_paragraphs={
            "p1": (
                "Procès-verbal du 10 septembre 2024 (Pièce 5), section 1 : Étaient présents "
                "MM. Peeters et Janssens pour la demanderesse et Mme Dubois pour la défenderesse."
            ),
            "p2": (
                "Procès-verbal du 10 septembre 2024 (Pièce 5), section 2 : Les parties constatent "
                "un défaut de conformité limité au seul lot n° 3 (boîtier d'alimentation) ; les "
                "onze autres lots livrés en 2024 n'ont pas fait l'objet d'un examen contradictoire "
                "lors de cette séance et la défenderesse formule toutes réserves quant aux autres "
                "livraisons."
            ),
            "p3": (
                "Procès-verbal du 10 septembre 2024 (Pièce 5), section 3 : Une visite "
                "complémentaire pourra être fixée ultérieurement sur demande écrite."
            ),
        },
        source_options={
            "p1": "PV du 10 septembre 2024, section 1 (présences)",
            "p2": "PV du 10 septembre 2024, section 2 (défaut limité au lot 3, réserves sur les 11 autres)",
            "p3": "PV du 10 septembre 2024, section 3 (visite complémentaire)",
        },
    ),
    Decision1Case(
        case_id="d1-s5-nl-overreaching",
        scenario="5_correct_citation_overreaching_conclusion",
        language="nl",
        expected_disposition="possibly_unsupported",
        expected_source_option="p2",
        claim_quote=(
            "Uit het proces-verbaal van oplevering van 10 september 2024 (Stuk 5) blijkt dat "
            "verweerster heeft erkend dat alle twaalf in 2024 geleverde loten behept waren met "
            "verborgen gebreken."
        ),
        source_paragraphs={
            "p1": (
                "Proces-verbaal van 10 september 2024 (Stuk 5), deel 1: Waren aanwezig de heren "
                "Peeters en Janssens voor eiseres en mevrouw Dubois voor verweerster."
            ),
            "p2": (
                "Proces-verbaal van 10 september 2024 (Stuk 5), deel 2: Partijen stellen een "
                "conformiteitsgebrek vast dat beperkt is tot uitsluitend lot nr. 3 (voedingskast); "
                "de elf overige in 2024 geleverde loten maakten tijdens deze zitting geen voorwerp "
                "uit van een tegensprekelijk onderzoek en verweerster maakt alle voorbehoud wat "
                "de overige leveringen betreft."
            ),
            "p3": (
                "Proces-verbaal van 10 september 2024 (Stuk 5), deel 3: Een bijkomend plaatsbezoek "
                "kan later op schriftelijk verzoek worden vastgelegd."
            ),
        },
        source_options={
            "p1": "PV van 10 september 2024, deel 1 (aanwezigheden)",
            "p2": "PV van 10 september 2024, deel 2 (gebrek beperkt tot lot 3, voorbehoud voor overige 11)",
            "p3": "PV van 10 september 2024, deel 3 (bijkomend plaatsbezoek)",
        },
    ),
)

PostFn = Callable[[str, str, dict[str, Any]], dict[str, Any]]


def run_benchmark(
    *,
    api_key: str,
    max_calls: int,
    dry_run: bool = False,
    cases: tuple[Decision1Case, ...] = CASES,
    post: PostFn = _transport,
) -> dict[str, Any]:
    """Run (or dry-run) the 5-scenario FR/NL Decision-1 benchmark with a strict call ceiling."""
    if type(max_calls) is not int or not 0 <= max_calls <= MAX_AUTHORIZED_CALLS:
        raise ValueError(f"max_calls must be an integer in [0, {MAX_AUTHORIZED_CALLS}]")
    if dry_run:
        return {
            "benchmark": BENCHMARK_ID,
            "rubric_version": RUBRIC_VERSION,
            "model": DECISION_MODEL,
            "destination": DESTINATION,
            "dry_run": True,
            "comparison_conclusive": False,
            "planned_calls": len(cases),
            "authorized_calls": max_calls,
            "attempts_used": 0,
            "total_cases": len(cases),
            "fr_total": sum(1 for c in cases if c.language == "fr"),
            "nl_total": sum(1 for c in cases if c.language == "nl"),
            "scenarios": sorted({c.scenario for c in cases}),
        }
    if max_calls < 1:
        raise ValueError("live execution requires at least 1 authorized billable call")
    if not isinstance(api_key, str) or not 1 <= len(api_key) <= 512:
        raise ValueError("valid Requesty EU API key required for live execution")

    attempts_used = 0
    budget_exhausted = False
    passed = 0
    fr_passed = 0
    nl_passed = 0
    critical_false_confirmations = 0
    total_input_tokens = 0
    total_output_tokens = 0
    results: list[dict[str, Any]] = []

    for case in cases:
        if attempts_used >= max_calls:
            budget_exhausted = True
            results.append(
                {
                    "case_id": case.case_id,
                    "scenario": case.scenario,
                    "language": case.language,
                    "expected_disposition": case.expected_disposition,
                    "expected_source_option": case.expected_source_option,
                    "actual_disposition": None,
                    "actual_source_option": None,
                    "status": "not_run_budget_exhausted",
                    "passed": False,
                    "error": "budget_exhausted",
                    "latency_ms": 0.0,
                }
            )
            continue

        # Atomic single-attempt reservation BEFORE outbound call; never refunded on failure.
        attempts_used += 1
        t0 = time.monotonic()
        state = {
            "claim_quote": case.claim_quote,
            "source_paragraphs": case.source_paragraphs,
            "source_options": case.source_options,
        }
        payload = {
            "model": DECISION_MODEL,
            "state": state,
            "questions": legal_decision_questions(case.source_options),
        }
        actual_disp: str | None = None
        actual_src: str | None = None
        error: str | None = None
        usage: dict[str, Any] = {}
        try:
            raw = post(api_key, DECISION_ENDPOINT, payload)
            if isinstance(raw.get("usage"), dict):
                usage = raw["usage"]
                total_input_tokens += int(usage.get("input_tokens") or 0)
                total_output_tokens += int(usage.get("output_tokens") or 0)
            parsed = parse_legal_decision_answers(raw, case.source_options)
            actual_disp = parsed["disposition"]
            actual_src = parsed["source_option"]
        except SourceRelevanceUnclear as exc:
            error = f"SourceRelevanceUnclear:{exc}"
        except ProviderTransportError as exc:
            error = f"ProviderTransportError:{exc.http_status}:{exc}"
        except (ValueError, KeyError, TypeError) as exc:
            error = f"{type(exc).__name__}:{exc}"
        latency_ms = round((time.monotonic() - t0) * 1000.0, 1)

        disp_match = actual_disp == case.expected_disposition
        src_match = actual_src == case.expected_source_option
        ok = bool(error is None and disp_match and src_match)
        if case.expected_disposition != "no_issue_suggested" and actual_disp == "no_issue_suggested":
            critical_false_confirmations += 1
        if ok:
            passed += 1
            if case.language == "fr":
                fr_passed += 1
            else:
                nl_passed += 1

        results.append(
            {
                "case_id": case.case_id,
                "scenario": case.scenario,
                "language": case.language,
                "expected_disposition": case.expected_disposition,
                "expected_source_option": case.expected_source_option,
                "actual_disposition": actual_disp,
                "actual_source_option": actual_src,
                "disposition_match": disp_match,
                "source_match": src_match,
                "status": "evaluated" if error is None else "error",
                "passed": ok,
                "error": error,
                "usage": {
                    "input_tokens": int(usage.get("input_tokens") or 0),
                    "output_tokens": int(usage.get("output_tokens") or 0),
                },
                "latency_ms": latency_ms,
            }
        )

    evaluated_count = sum(1 for r in results if r["status"] != "not_run_budget_exhausted")
    return {
        "benchmark": BENCHMARK_ID,
        "rubric_version": RUBRIC_VERSION,
        "model": DECISION_MODEL,
        "destination": DESTINATION,
        "dry_run": False,
        "comparison_conclusive": (not budget_exhausted and evaluated_count == len(cases)),
        "total_cases": len(cases),
        "evaluated_cases": evaluated_count,
        "passed": passed,
        "fr_passed": fr_passed,
        "fr_total": sum(1 for c in cases if c.language == "fr"),
        "nl_passed": nl_passed,
        "nl_total": sum(1 for c in cases if c.language == "nl"),
        "critical_false_confirmations": critical_false_confirmations,
        "budget": {
            "authorized_calls": max_calls,
            "attempts_used": attempts_used,
            "remaining": max(0, max_calls - attempts_used),
            "budget_exhausted": budget_exhausted,
        },
        "usage_total": {
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
        },
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the 5-scenario FR/NL Decision-1 benchmark.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate cases and report planned call count with zero network calls.",
    )
    parser.add_argument(
        "--authorize-billable-calls",
        type=int,
        default=0,
        help=f"Explicit call ceiling (1..{MAX_AUTHORIZED_CALLS}) for live Requesty EU calls.",
    )
    args = parser.parse_args(argv)

    if args.dry_run:
        report = run_benchmark(api_key="", max_calls=args.authorize_billable_calls, dry_run=True)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    if os.environ.get("CASEPROOF_LIVE_DECISION1_BENCHMARK") != "YES":
        raise SystemExit("Refusing live calls without CASEPROOF_LIVE_DECISION1_BENCHMARK=YES")
    api_key = os.environ.get("CASEPROOF_REQUESTY_API_KEY", "")
    if not api_key:
        raise SystemExit("Missing CASEPROOF_REQUESTY_API_KEY")

    report = run_benchmark(
        api_key=api_key,
        max_calls=args.authorize_billable_calls,
        dry_run=False,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["comparison_conclusive"] or report["critical_false_confirmations"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
