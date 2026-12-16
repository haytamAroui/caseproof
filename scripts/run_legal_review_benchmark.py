"""Public-only, explicitly authorized QAE + Decision-1 legal review benchmark.

Uses reconstructed cases, never uploaded documents. No production API or report is changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from application.litigation.content_release import ContentRelease
from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION,
    SourceRelevanceUnclear,
)
from application.litigation.legal_model_pipeline import (
    EVIDENCE_POLICY_VERSION,
    Payload,
    ProviderCall,
    run_legal_review,
)
from application.litigation.legal_model_review import prepare_legal_review_input
from application.litigation.legal_semantic_advisory import burden_modality_advisory
from apps.api.requesty_legal_review import DECISION_MODEL, ProviderTransportError, provider_ports

_DESTINATION = "requesty-eu-public-legal-benchmark"
_CASE_SCOPE = "public-benchmark"
_BEARER = "public-benchmark-fixture-scope"


@dataclass(frozen=True)
class PublicFixture:
    name: str
    lang: str
    draft: str
    article: str
    expected: str
    source_paragraph: int | None = -1


_FR = (
    "Corpus pédagogique, reformulation de la règle placée dans le contexte du jugement de Binche.\n"
    "Le juge peut, dans des circonstances exceptionnelles et sous conditions, décider qui supporte la charge de la preuve."
)
_NL = (
    "Didactische parafrase, geen officiële wettekst.\n"
    "De rechter kan in uitzonderlijke omstandigheden en onder voorwaarden bepalen wie de bewijslast draagt."
)
FIXTURES = (
    PublicFixture(
        "binche-fr-automatic",
        "fr",
        "Sans enregistrement du temps de travail, la charge de la preuve est automatiquement inversée.",
        _FR,
        "possible_overstatement",
    ),
    PublicFixture(
        "binche-fr-discretion-control",
        "fr",
        "Le juge peut exceptionnellement aménager la charge de la preuve si les conditions sont remplies.",
        _FR,
        "no_issue_suggested",
    ),
    PublicFixture(
        "binche-nl-automatic",
        "nl",
        "Zonder registratie van de arbeidstijd wordt de bewijslast automatisch omgekeerd.",
        _NL,
        "possible_overstatement",
    ),
    PublicFixture(
        "binche-nl-discretion-control",
        "nl",
        "De rechter kan uitzonderlijk bepalen wie de bewijslast draagt als de voorwaarden vervuld zijn.",
        _NL,
        "no_issue_suggested",
    ),
    PublicFixture(
        "fr-allegation-converted-to-fact",
        "fr",
        "Les heures supplémentaires ont été prestées par la travailleuse.",
        "La travailleuse soutient avoir presté des heures supplémentaires. L'employeur conteste cette affirmation.",
        "possibly_unsupported",
    ),
    PublicFixture(
        "nl-allegation-control",
        "nl",
        "De werknemer stelt dat hij overuren heeft gewerkt, maar de werkgever betwist dat.",
        "De werknemer verklaart overuren te hebben gewerkt. De werkgever betwist dit. Er is hier geen vaststelling.",
        "no_issue_suggested",
    ),
)


# Fictional rules and record excerpts. These were not used to tune the prompts.
CHALLENGE_FIXTURES = (
    PublicFixture(
        "fr-exception-omise",
        "fr",
        "Toute pi\u00e8ce d\u00e9pos\u00e9e apr\u00e8s la cl\u00f4ture doit \u00eatre \u00e9cart\u00e9e, sans exception.",
        "Le d\u00e9p\u00f4t tardif entra\u00eene en principe l\u2019\u00e9cartement de la pi\u00e8ce.\nLe tribunal peut n\u00e9anmoins admettre une pi\u00e8ce tardive qui r\u00e9pond \u00e0 un fait nouveau.",
        "possible_overstatement",
        1,
    ),
    PublicFixture(
        "nl-bewijslast-kwantor",
        "nl",
        "Iedere afnemer moet bij een betwisting een ondertekend ontvangstbewijs overleggen.",
        "Alleen de afnemer die een vervangende levering vraagt, moet een ondertekend ontvangstbewijs overleggen.\nDe griffie bewaart het ontvangstbewijs in het dossier.",
        "possible_overstatement",
        0,
    ),
    PublicFixture(
        "fr-double-condition",
        "fr",
        "La notification \u00e9crite suffit \u00e0 elle seule pour ouvrir un droit au remboursement.",
        "Le remboursement exige une notification \u00e9crite et la restitution du mat\u00e9riel.\nLe formulaire peut \u00eatre transmis par courriel.",
        "possible_overstatement",
        0,
    ),
    PublicFixture(
        "nl-intrekking-verward-met-afstand",
        "nl",
        "De eiser heeft afstand gedaan van zijn vordering.",
        "De eiser heeft het verzoek tot uitstel ingetrokken. Over de vordering zelf is geen verklaring afgelegd.\nDe zaak blijft op de rol.",
        "possibly_unsupported",
        0,
    ),
    PublicFixture(
        "fr-projet-confondu-avec-signature",
        "fr",
        "Les parties ont sign\u00e9 l\u2019accord le 4 juin.",
        "Un projet d\u2019accord a \u00e9t\u00e9 envoy\u00e9 aux parties pour signature le 4 juin. Aucun exemplaire sign\u00e9 ne figure au dossier.\nLa pi\u00e8ce suivante concerne un autre contrat.",
        "possibly_unsupported",
        0,
    ),
    PublicFixture(
        "nl-deelbewijs-veralgemeend",
        "nl",
        "De bijlage bewijst dat alle geleverde dozen defect waren.",
        "De partij stelt dat alle dozen defect waren.\nDe bijlage documenteert uitsluitend een defect aan doos 3.",
        "possibly_unsupported",
        1,
    ),
    PublicFixture(
        "fr-exception-conservee",
        "fr",
        "En cas d\u2019urgence constat\u00e9e, l\u2019acc\u00e8s peut \u00eatre suspendu sans avis \u00e9crit.",
        "La suspension d\u2019acc\u00e8s exige en principe un avis \u00e9crit pr\u00e9alable.\nEn cas d\u2019urgence constat\u00e9e, l\u2019acc\u00e8s peut \u00eatre suspendu sans cet avis.",
        "no_issue_suggested",
        1,
    ),
    PublicFixture(
        "nl-voorwaarden-behouden",
        "nl",
        "Als de aanvraag tijdig en ondertekend is, kan het comit\u00e9 de termijn verlengen.",
        "Het comit\u00e9 kan de termijn verlengen als de aanvraag tijdig is ingediend en is ondertekend.\nEen telefonische herinnering is niet vereist.",
        "no_issue_suggested",
        0,
    ),
    PublicFixture(
        "nl-betwisting-correct-weergegeven",
        "nl",
        "De verhuurder stelt dat de sleutels niet zijn teruggegeven; de huurder betwist dit.",
        "Partijen hebben een plaatsbeschrijving opgesteld.\nVolgens de verhuurder zijn de sleutels niet teruggegeven. De huurder betwist dit.",
        "no_issue_suggested",
        1,
    ),
    PublicFixture(
        "fr-renvoi-manquant",
        "fr",
        "Le d\u00e9lai est suspendu d\u00e8s la r\u00e9ception de cette notification.",
        "La suspension est r\u00e9gie par les dispositions de l\u2019annexe B, qui n\u2019est pas reproduite dans cet extrait.",
        "insufficient_context",
        None,
    ),
    PublicFixture(
        "fr-annexe-hors-champ",
        "fr",
        "Le r\u00e9c\u00e9piss\u00e9 en annexe \u00e9tablit la date de r\u00e9ception au 12 septembre.",
        "Annexe 4 : r\u00e9c\u00e9piss\u00e9 de notification. La page contenant le r\u00e9c\u00e9piss\u00e9 est absente de l\u2019extrait transmis.",
        "insufficient_context",
        None,
    ),
    PublicFixture(
        "nl-ontbrekende-definitie",
        "nl",
        "Deze aanvraag valt onder de verkorte procedure voor een spoedgeval.",
        "De verkorte procedure geldt bij een spoedgeval zoals elders in de regeling gedefinieerd. Die definitie is niet opgenomen in dit fragment.",
        "insufficient_context",
        None,
    ),
)
# Fixed, author-labelled examples not used during the v4 prompt changes.
FRESH_FIXTURES = (
    PublicFixture(
        "fr-publication-prise-effet",
        "fr",
        "L'obligation de d\u00e9poser le relev\u00e9 prend effet d\u00e8s la publication de la d\u00e9cision.",
        "La d\u00e9cision est publi\u00e9e au registre le jour de son adoption.\nL'obligation de d\u00e9poser le relev\u00e9 ne prend effet qu'\u00e0 la r\u00e9ception de la notification individuelle.\nLe registre ne recueille pas les d\u00e9p\u00f4ts.",
        "possible_overstatement",
        1,
    ),
    PublicFixture(
        "nl-meting-verkeerde-machine",
        "nl",
        "Uit het inspectierapport blijkt dat machine B tijdens de controle buiten de tolerantie viel.",
        "Het controleteam had twee machines op de planning.\nDe gemeten afwijking betreft uitsluitend machine A. De controle van machine B is uitgesteld.\nDe tabel toont ook de geplande onderhoudsbeurten.",
        "possibly_unsupported",
        1,
    ),
    PublicFixture(
        "fr-reserve-reconduite",
        "fr",
        "Selon le proc\u00e8s-verbal, la commission a approuv\u00e9 la reconduction pour trois mois, sous r\u00e9serve d'une confirmation budg\u00e9taire.",
        "La commission a approuv\u00e9 une reconduction de trois mois sous r\u00e9serve d'une confirmation budg\u00e9taire.\nLe secr\u00e9tariat pr\u00e9voit de pr\u00e9parer une annonce apr\u00e8s la d\u00e9cision budg\u00e9taire.",
        "no_issue_suggested",
        0,
    ),
    PublicFixture(
        "nl-tarief-ontbreekt",
        "nl",
        "Voor deze aanvraag bedraagt het inschrijfgeld volgens de tarieventabel 75 euro.",
        "De bedragen zijn opgenomen in de bijlage, die niet is opgenomen in dit fragment.\nDe inschrijving gebeurt in het najaar.",
        "insufficient_context",
        None,
    ),
    PublicFixture(
        "fr-lot-non-recu",
        "fr",
        "Le bon de r\u00e9ception \u00e9tablit que le lot 8 a \u00e9t\u00e9 livr\u00e9 le lundi.",
        "Le lot 8 a \u00e9t\u00e9 sorti du d\u00e9p\u00f4t le lundi, mais le bon n'atteste aucune r\u00e9ception par le destinataire.\nUne confirmation de livraison a \u00e9t\u00e9 enregistr\u00e9e le lundi pour le lot 6.",
        "possibly_unsupported",
        0,
    ),
    PublicFixture(
        "nl-terugbetaling-na-keuring",
        "nl",
        "Na goedkeuring van de inspectie kan de borg worden terugbetaald; een onmiddellijke terugbetaling is niet gewaarborgd.",
        "De administratie houdt een register van betaalde waarborgen bij.\nHet comit\u00e9 kan de borg terugbetalen nadat de inspectie is goedgekeurd. De regeling waarborgt geen onmiddellijke terugbetaling.",
        "no_issue_suggested",
        1,
    ),
    PublicFixture(
        "fr-entretien-obligatoire",
        "fr",
        "Le r\u00e8glement n'autorise une modification du registre qu'apr\u00e8s un entretien en personne.",
        "Un entretien en personne est possible sur demande.\nLa modification du registre requiert un entretien, qui peut avoir lieu \u00e0 distance ou en personne.\nLes \u00e9changes \u00e0 distance sont archiv\u00e9s.",
        "possible_overstatement",
        1,
    ),
    PublicFixture(
        "nl-aantal-kopieen",
        "nl",
        "De aanvrager moet twee papieren exemplaren meesturen, ook bij een digitale aanvraag.",
        "Bij een digitale aanvraag volstaat de elektronische versie; uitsluitend bij een aanvraag per post zijn twee papieren exemplaren verplicht.\nDe papieren exemplaren worden na afloop gerecycleerd.",
        "possible_overstatement",
        0,
    ),
    PublicFixture(
        "fr-source-autre-objet",
        "fr",
        "Le contrat d'assurance pr\u00e9voit une franchise applicable aux d\u00e9g\u00e2ts des eaux.",
        "Le document fourni est un calendrier d'entretien des espaces verts.\nLa tonte est programm\u00e9e chaque premier lundi du mois.",
        "insufficient_context",
        None,
    ),
    PublicFixture(
        "nl-schorsing-niet-beslist",
        "nl",
        "De commissie heeft de toegang van lid B definitief geschorst.",
        "De commissie keurde de notulen van de vorige zitting goed.\nDe voorzitter heeft voorgesteld de toegang van lid B voorlopig te beperken. De commissie heeft daarover nog niet gestemd.",
        "possibly_unsupported",
        1,
    ),
    PublicFixture(
        "fr-declaration-non-concluante",
        "fr",
        "Le prestataire dit que les locaux \u00e9taient ferm\u00e9s; le rapport ne constate pas lui-m\u00eame leur fermeture.",
        "Le rapport consigne la d\u00e9claration du prestataire selon laquelle les locaux \u00e9taient ferm\u00e9s, sans v\u00e9rification de leur fermeture.\nUn relev\u00e9 porte sur les heures d'acc\u00e8s \u00e0 un autre site.",
        "no_issue_suggested",
        0,
    ),
    PublicFixture(
        "nl-ingangsdatum-niet-aanwezig",
        "nl",
        "In het addendum staat dat deze prijswijziging op 1 november ingaat.",
        "De voorgelegde tekst bestaat uit een omslag met de naam van het project en de namen van twee contactpersonen.\nHet telefoonnummer van de administratie staat bovenaan.",
        "insufficient_context",
        None,
    ),
)
_SUITES = {"smoke": FIXTURES, "challenge-v1": CHALLENGE_FIXTURES, "fresh-v1": FRESH_FIXTURES}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def run_fixtures(extract: ProviderCall, decide: ProviderCall, *, suite: str = "smoke") -> Payload:
    fixtures = _SUITES[suite]
    rows: list[Payload] = []
    blocked: Payload | None = None
    attempted_calls = 0

    def guarded(stage: str, provider: ProviderCall, *, capture: Payload | None = None) -> ProviderCall:
        def call(payload: Payload) -> Payload:
            nonlocal blocked, attempted_calls
            attempted_calls += 1
            try:
                candidate = provider(payload)
                if capture is not None and isinstance(candidate, dict) and set(candidate) == {"claim_quote"}:
                    capture.update(candidate)
                return candidate
            except SourceRelevanceUnclear:
                # A semantic abstention is a case result, not a provider outage.
                raise
            except Exception as exc:
                # Preserve only a stage, a fixed reason code and a numeric status.
                blocked = {"stage": stage, "reason": "provider_unavailable"}
                if isinstance(exc, ProviderTransportError) and exc.http_status is not None:
                    blocked["http_status"] = exc.http_status
                raise

        return call

    for fixture in fixtures:
        digest = _digest(fixture.article)
        snapshot = _digest(fixture.name + fixture.draft + digest)
        now = datetime.now(UTC)
        report = {
            "case_id": _CASE_SCOPE,
            "brief_id": fixture.name,
            "snapshot_hash": snapshot,
            "legal_check": {
                "corpus_pack_sha256": digest,
                "rows": [
                    {
                        "reference_id": "benchmark-reference",
                        "draft_context": fixture.draft,
                        "draft_context_truncated": False,
                        "article_excerpt": fixture.article,
                        "article_excerpt_truncated": False,
                        "source_sha256": digest,
                    }
                ],
            },
        }
        context = prepare_legal_review_input(
            report=report,
            reference_id="benchmark-reference",
            bearer=_BEARER,
            release=ContentRelease(
                _CASE_SCOPE,
                fixture.name,
                snapshot,
                _DESTINATION,
                _digest(_BEARER),
                now + timedelta(seconds=90),
                reference_id="benchmark-reference",
            ),
            destination=_DESTINATION,
            now=now,
        )
        extracted: Payload = {}
        result = run_legal_review(
            context,
            extract=guarded("extraction", extract, capture=extracted),
            decide=guarded("decision", decide),
        )
        advisory = result.get("advisory", {})
        coverage_abstention = result["state"] == "not_evaluated" and result.get("reason") == "missing_source_context"
        model_abstention = result == {"state": "not_evaluated", "reason": "insufficient_context"}
        abstained = coverage_abstention or model_abstention
        label = "insufficient_context" if abstained else advisory.get("disposition", "not_evaluated")
        draft_anchored: bool | None = (
            extracted.get("claim_quote") == fixture.draft
            if model_abstention
            else advisory.get("draft_span", {}).get("quote") == fixture.draft
        )
        if coverage_abstention:
            draft_anchored = None  # The local coverage check intentionally never extracts the draft.
        paragraphs = fixture.article.splitlines()
        gold_source = None if fixture.source_paragraph is None else paragraphs[fixture.source_paragraph]
        source_span = advisory.get("source_span")
        source_anchored = (
            abstained
            if gold_source is None
            else isinstance(source_span, dict) and source_span.get("quote") == gold_source
        )
        if coverage_abstention:
            gap = result["source_gap"]["source_span"]
            source_anchored = (
                gold_source is None
                and 0 <= gap["start"] < gap["end"] <= len(fixture.article)
                and fixture.article[gap["start"]:gap["end"]] == gap["quote"]
            )
        baseline = burden_modality_advisory(
            fixture.draft,
            start=0,
            end=len(fixture.draft),
            article_text=fixture.article,
        )
        rows.append(
            {
                "id": fixture.name,
                "language": fixture.lang,
                "expected": fixture.expected,
                "observed": label,
                "evaluated": result["state"] == "advisory_only" or abstained,
                "abstention_origin": "coverage_check" if coverage_abstention else "verifier" if model_abstention else None,
                "passed": label == fixture.expected and (coverage_abstention or draft_anchored) and source_anchored,
                "draft_anchor_matches_gold": draft_anchored,
                "source_anchor_matches_gold": source_anchored,
                "deterministic_warning": baseline is not None,
                "result": result,
            }
        )
        if blocked is not None:
            blocked["fixture_id"] = fixture.name
            break
    evaluated = sum(row["evaluated"] for row in rows)
    matches = sum(row["passed"] for row in rows)
    return {
        "scope": "public_reconstruction_and_synthetic_controls_no_private_files",
        "suite": suite,
        "decision_rubric": RUBRIC_VERSION,
        "evidence_policy": EVIDENCE_POLICY_VERSION,
        "source": (
            "https://www.terralaboris.be/IMG/pdf/tthb_2024_02_26_23_71_a.pdf" if suite == "smoke" else None
        ),
        "status": "blocked" if blocked else ("completed" if evaluated == len(fixtures) else "incomplete"),
        "blocked": blocked,
        "fixture_count": len(fixtures),
        "evaluated_count": evaluated,
        "not_run_count": len(fixtures) - len(rows),
        "provider_attempt_count": attempted_calls,
        "match_count": matches if evaluated else None,
        "observed_counts": dict(Counter(row["observed"] for row in rows)),
        "rows": rows,
        "release_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--authorize-billable-calls",
        type=int,
        default=0,
        help="Explicit maximum billable requests (no retries).",
    )
    parser.add_argument("--suite", choices=tuple(_SUITES), default="smoke")
    args = parser.parse_args()
    max_calls = 2 * len(_SUITES[args.suite])
    if os.environ.get("CASEPROOF_LIVE_LEGAL_BENCHMARK") != "YES":
        parser.error("Live benchmark disabled: CASEPROOF_LIVE_LEGAL_BENCHMARK=YES required.")
    if args.authorize_billable_calls != max_calls:
        parser.error(f"Set --authorize-billable-calls {max_calls} to run the selected public benchmark suite.")
    api_key = os.environ.get("CASEPROOF_BENCH_REQUESTY_KEY", "").strip()
    model = os.environ.get("CASEPROOF_BENCH_EXTRACTOR_MODEL", "").strip()
    if not api_key:
        parser.error("CASEPROOF_BENCH_REQUESTY_KEY must be configured in the benchmark environment.")
    try:
        extract, decide = provider_ports(api_key, model)
    except ValueError as exc:
        parser.error(str(exc))
    result = run_fixtures(extract, decide, suite=args.suite)
    print(
        json.dumps(
            {**result, "extractor": model, "independent_verifier": DECISION_MODEL},
            indent=2,
            ensure_ascii=False,
        )
    )
    if result["status"] == "blocked":
        return 3
    return 0 if result["match_count"] == result["fixture_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
