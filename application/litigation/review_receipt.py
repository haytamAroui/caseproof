"""Read-only presentation of frozen receipt data; no authority or legal reassessment."""
from __future__ import annotations

from typing import Any

PARTS = (
    "Part 1 — Cover summary / Résumé / Overzicht",
    "Part 2 — Findings & human decisions / Constats et décisions humaines / Vaststellingen en menselijke beslissingen",
    "Part 3 — Statutory evidence provenance / Sources légales / Wettelijke bronnen",
    "Part 4 — Integrity block / Bloc d’intégrité / Integriteitsblok",
)

INTEGRITY_NOTICES = (
    ("Integrity notice (EN)", "Verify the downloaded bytes against the separate frozen manifest's SHA-256 and validate its Server-Signed HMAC Receipt with CaseProof. The DOCX alone does not establish verification. This is NOT a qualified electronic signature (eIDAS QES), lawyer approval, or constat d'huissier."),
    ("Avis d’intégrité (FR)", "Comparez l’empreinte SHA-256 des octets téléchargés à celle du manifeste figé séparé et faites vérifier son reçu HMAC signé par le serveur CaseProof. Le DOCX seul ne suffit pas. Ni signature électronique qualifiée (eIDAS), ni approbation par un avocat, ni constat d’huissier."),
    ("Integriteitsverklaring (NL)", "Vergelijk de SHA-256 van de gedownloade bytes met het afzonderlijke bevroren manifest en laat CaseProof het serverondertekende HMAC-bewijs verifiëren. De DOCX alleen volstaat niet. Geen gekwalificeerde elektronische handtekening (eIDAS), geen goedkeuring door een advocaat en geen gerechtsdeurwaardersvaststelling."),
)


def receipt_counts(report: dict[str, Any]) -> dict[str, int]:
    """Counts apply to non-legal exhibit findings only, never all claims."""
    counts = dict(ecart=0, impossible=0, appreciation=0, correspondance=0,
                  legal=0, uncategorized=0, total=0)
    findings = report.get("findings")
    if not isinstance(findings, list):
        return counts
    for item in findings:
        counts["total"] += 1
        if not isinstance(item, dict):
            counts["uncategorized"] += 1
            continue
        if item.get("finding_kind") == "legal":
            counts["legal"] += 1
            continue
        if item.get("finding_kind") not in (None, "exhibit"):
            counts["uncategorized"] += 1
            continue
        ident, pmap, fid, supp = (item.get(key) for key in ("identity", "page_mapping", "fidelity", "support"))
        if (ident == "not_in_inventory" or pmap == "conflicting"
                or fid in ("quote_not_found", "representation_conflict") or supp == "contradicted"):
            counts["ecart"] += 1
        elif (ident in ("source_missing", "ambiguous", "not_assessed") or pmap == "unmapped"
                or fid in ("ocr_unreliable", "not_assessed")):
            counts["impossible"] += 1
        elif fid in ("translation_review_required", "multiple_matches") or supp == "qualified":
            counts["appreciation"] += 1
        elif ident == "resolved" and pmap == "mapped" and fid == "exact_match" and supp in ("supported", "not_assessed"):
            counts["correspondance"] += 1
        else:
            counts["impossible"] += 1
    return counts


def count_line(report: dict[str, Any]) -> tuple[str, str]:
    counts = receipt_counts(report)
    categories = [counts[k] for k in ("ecart", "impossible", "appreciation", "correspondance")]
    return ("Exhibit category counts (écart · impossible · appréciation · correspondance)",
            " · ".join(str(n) for n in categories))


def count_scope_lines(report: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    c = receipt_counts(report)
    exhibits = c["total"] - c["legal"] - c["uncategorized"]
    return (
        ("Count scope (EN)", f"{exhibits} exhibit findings; {c['legal']} legal references; {c['uncategorized']} uncategorized; {c['total']} total detected findings. Correspondence is not legal support."),
        ("Périmètre des comptes (FR)", f"{exhibits} constats sur pièces ; {c['legal']} références juridiques ; {c['uncategorized']} non classés ; {c['total']} constats détectés au total. La correspondance ne prouve pas le bien-fondé juridique."),
        ("Telbereik (NL)", f"{exhibits} vaststellingen op stukken; {c['legal']} juridische verwijzingen; {c['uncategorized']} niet ingedeeld; {c['total']} gedetecteerde vaststellingen in totaal. Overeenkomst bewijst geen juridische onderbouwing."),
    )


def receipt_locale(report: dict[str, Any]) -> str:
    contract = report.get("verification_contract")
    language = contract.get("language_context") if isinstance(contract, dict) else None
    declared = language.get("draft_language") if isinstance(language, dict) else None
    # Explicit frozen declaration only; never guess language from evidence.
    return str(declared) if declared in ("fr", "nl") else "en"


def localized_scope_lines(report: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """Human-readable FR/NL scope without changing the existing EN preamble."""
    scope = report.get("review_completeness")
    scope = scope if isinstance(scope, dict) else {}
    coverage = report.get("coverage")
    coverage = coverage if isinstance(coverage, dict) else {}
    n = scope.get("total_findings")
    done = scope.get("reviewed_findings")
    pending = scope.get("unreviewed_findings")
    valid = (type(n) is int and type(done) is int and type(pending) is int
             and all(0 <= x <= 10000 for x in (n, done, pending)) and done + pending == n)
    fr = (f"{done} sur {n} constats détectés examinés, {pending} sans décision enregistrée. " if valid and n
          else "Aucun constat détecté : cela ne prouve pas une vérification complète. " if valid
          else "Le nombre de décisions figé n’est pas disponible. ")
    nl = (f"{done} van {n} gedetecteerde vaststellingen beoordeeld, {pending} zonder opgeslagen beslissing. " if valid and n
          else "Geen vaststellingen gedetecteerd: dit bewijst geen volledige controle. " if valid
          else "Het bevroren aantal beslissingen is niet beschikbaar. ")
    if scope.get("release_type") == "partial_review":
        fr += "Revue partielle. " + ("Périmètre partiel expressément accepté. " if scope.get("partial_acknowledged") is True else "Acceptation explicite non enregistrée. ")
        nl += "Gedeeltelijke beoordeling. " + ("Gedeeltelijke vrijgave uitdrukkelijk bevestigd. " if scope.get("partial_acknowledged") is True else "Uitdrukkelijke bevestiging niet geregistreerd. ")
    if coverage.get("text_coverage_complete") is not True:
        fr += "Couverture Word incomplète ou non mesurée. "
        nl += "Word-dekking onvolledig of niet gemeten. "
    if coverage.get("reference_recall_measured") is not True:
        fr += "Rappel des références non mesuré. "
        nl += "Volledigheid van referentiedetectie niet gemeten. "
    fr += "Trace confidentielle pour destinataires autorisés. Aucune revue humaine paragraphe par paragraphe n’est attestée. Le contrôle automatique ne prouve pas le bien-fondé juridique et n’autorise pas le dépôt."
    nl += "Vertrouwelijk beoordelingsverslag voor bevoegde ontvangers. Geen menselijke beoordeling per alinea vastgesteld. Automatische controle bewijst geen juridische onderbouwing en keurt indiening niet goed."
    return (("Périmètre et limites (FR)", fr), ("Bereik en beperkingen (NL)", nl))


# Human-facing labels for declared FR/NL drafts. English technical wording
# remains available alongside the translation in DOCX and frozen JSON/Markdown.
_LABELS: dict[str, tuple[str, str]] = {
    "Derivative notice": ("Note sur le dérivé", "Afgeleide versie"),
    "Snapshot SHA-256": ("Empreinte de la révision SHA-256", "Revisie SHA-256"),
    "Reviewed release scope": ("Périmètre de revue diffusé", "Vrijgegeven beoordelingsbereik"),
    "Reviewed detected findings": ("Constats détectés examinés", "Beoordeelde vaststellingen"),
    "Total detected findings": ("Total des constats détectés", "Totaal gedetecteerde vaststellingen"),
    "Unreviewed detected findings": ("Constats sans décision", "Vaststellingen zonder beslissing"),
    "Partial release expressly acknowledged": ("Revue partielle expressément acceptée", "Gedeeltelijke vrijgave uitdrukkelijk bevestigd"),
    "Scope warning": ("Limite du périmètre", "Beperking van het bereik"),
    "Matter": ("Dossier", "Dossier"),
    "Draft source version": ("Version Word source", "Word-bronversie"),
    "Bundle signature": ("Empreinte du lot", "Bundelvingerafdruk"),
    "Inventory confirmation": ("Confirmation de l’inventaire", "Inventarisbevestiging"),
    "Verification scope and limitations": ("Périmètre et limites des contrôles", "Controlebereik en beperkingen"),
    "Verification contract": ("Contrat de vérification", "Verificatiecontract"),
    "Number of detected references": ("Nombre de références détectées", "Aantal gedetecteerde verwijzingen"),
    "Literal citation": ("Citation littérale", "Letterlijke aanhaling"),
    "Finding type": ("Type de constat", "Type vaststelling"),
    "Legal text check": ("Contrôle du texte juridique", "Controle wettekst"),
    "Legal text check reason": ("Motif du contrôle juridique", "Reden controle wettekst"),
    "Pinned law version": ("Version juridique figée", "Bevroren wetsversie"),
    "Pinned law text SHA-256": ("Empreinte du texte juridique", "SHA-256 wettekst"),
    "Identity": ("Identité de la pièce", "Identiteit van het stuk"),
    "Identity reason": ("Motif d’identité", "Identiteitsreden"),
    "Page mapping": ("Localisation de page", "Paginakoppeling"),
    "Page reason": ("Motif de localisation", "Reden paginakoppeling"),
    "Physical PDF page": ("Page PDF physique", "Fysieke PDF-pagina"),
    "Printed page": ("Page imprimée", "Gedrukte pagina"),
    "Bundle page": ("Page du bordereau", "Bundelpagina"),
    "Literal fidelity": ("Fidélité littérale", "Letterlijke overeenstemming"),
    "Human support state": ("Appréciation humaine", "Menselijke beoordeling"),
    "Preserved source version": ("Version source conservée", "Bewaarde bronversie"),
    "Source SHA-256": ("Empreinte SHA-256 de la source", "SHA-256 van de bron"),
    "OCR uncertainty": ("Incertitude OCR", "OCR-onzekerheid"),
    "Draft language": ("Langue des conclusions", "Taal van de conclusies"),
    "Source language": ("Langue de la source", "Taal van de bron"),
    "Quoted text": ("Texte cité", "Geciteerde tekst"),
    "Source representation context": ("Contexte extrait de la source", "Geëxtraheerde broncontext"),
    "Context was partial": ("Contexte partiel", "Context gedeeltelijk"),
    "Automated legal support": ("Bien-fondé juridique automatisé", "Automatische juridische onderbouwing"),
    "Number of decision receipts": ("Nombre de reçus de décisions", "Aantal beslissingsbewijzen"),
    "Decision": ("Décision", "Beslissing"),
    "Reviewer identity": ("Identité du réviseur", "Identiteit beoordelaar"),
    "Review timestamp": ("Horodatage de la revue", "Tijdstip beoordeling"),
    "Review request ID": ("ID de demande de revue", "ID beoordelingsverzoek"),
    "Rationale": ("Motivation", "Motivering"),
    "Released by authenticated account": ("Diffusé par le compte authentifié", "Vrijgegeven door account"),
    "Release actor ID": ("ID du diffuseur", "ID vrijgever"),
    "Release operation ID": ("ID de diffusion", "ID vrijgave"),
    "Release snapshot": ("Révision diffusée", "Vrijgegeven revisie"),
    "Review scope": ("Périmètre de revue", "Beoordelingsbereik"),
    "Acknowledged (UTC)": ("Accepté (UTC)", "Bevestigd (UTC)"),
    "Limitation": ("Limite", "Beperking"),
    "Preserved source count": ("Nombre de sources conservées", "Aantal bewaarde bronnen"),
    "Preserved source": ("Source conservée", "Bewaarde bron"),
    "Law corpus SHA-256": ("Empreinte du corpus juridique", "SHA-256 wetscorpus"),
    "Statutory reference": ("Référence juridique", "Wetsverwijzing"),
    "Statutory evidence": ("Preuve juridique", "Juridisch bewijs"),
    "Omitted legal observations": ("Observations juridiques omises", "Weggelaten juridische observaties"),
    "Citation metadata only": ("Métadonnées de citation uniquement", "Alleen citatiemetadata"),
    "Evidence status (advisory only)": ("Avis sur les preuves (consultatif)", "Bewijsstatus (adviserend)"),
    "Bounded legal advisory (human review required)": ("Avis juridique limité (revue humaine requise)", "Beperkt juridisch advies (menselijke controle vereist)"),
}


def localized_label(label: str, language: str) -> str:
    if language not in ("fr", "nl") or label not in _LABELS:
        return label
    return f"{_LABELS[label][0 if language == 'fr' else 1]} ({label})"

# The technical enum is retained in parentheses; only its reader-facing
# description is translated. Evidence strings and user decisions stay verbatim.
_STATE_COPY: dict[str, tuple[str, str]] = {
    "not_assessed": ("Non évalué", "Niet beoordeeld"),
    "not_in_inventory": ("Pièce absente de l’inventaire", "Stuk ontbreekt in inventaris"),
    "source_missing": ("Source indisponible", "Bron onbeschikbaar"),
    "ambiguous": ("Identité ambiguë", "Identiteit dubbelzinnig"),
    "resolved": ("Pièce identifiée", "Stuk geïdentificeerd"),
    "mapped": ("Page localisée", "Pagina gelokaliseerd"),
    "unmapped": ("Page non localisée", "Pagina niet gelokaliseerd"),
    "conflicting": ("Pagination contradictoire", "Tegenstrijdige paginering"),
    "ocr_unreliable": ("OCR non fiable", "OCR onbetrouwbaar"),
    "representation_conflict": ("Représentations contradictoires", "Tegenstrijdige representaties"),
    "translation_review_required": ("Traduction à examiner", "Vertaling te beoordelen"),
    "multiple_matches": ("Plusieurs occurrences", "Meerdere overeenkomsten"),
    "exact_match": ("Correspondance littérale", "Letterlijke overeenkomst"),
    "quote_not_found": ("Citation non retrouvée", "Citaat niet gevonden"),
    "supported": ("Soutien humain enregistré", "Menselijke onderbouwing geregistreerd"),
    "qualified": ("Avec réserve humaine", "Met menselijk voorbehoud"),
    "contradicted": ("Contradiction humaine enregistrée", "Menselijke tegenspraak geregistreerd"),
    "CONFIRMED_SUPPORTED": ("Soutien confirmé par le réviseur", "Onderbouwing bevestigd door beoordelaar"),
    "CONFIRMED_QUALIFIED": ("Réserve confirmée par le réviseur", "Voorbehoud bevestigd door beoordelaar"),
    "CONFIRMED_CONTRADICTED": ("Contradiction confirmée par le réviseur", "Tegenspraak bevestigd door beoordelaar"),
    "PASS": ("Correspondance du texte contrôlé", "Overeenkomst gecontroleerde tekst"),
    "FAIL": ("Écart du texte contrôlé", "Afwijking gecontroleerde tekst"),
    "UNVERIFIED": ("Non vérifié", "Niet geverifieerd"),
    "UNDETERMINED": ("Indéterminé", "Onbepaald"),
    "partial_review": ("Revue partielle", "Gedeeltelijke beoordeling"),
    "complete_review": ("Tous les constats détectés examinés", "Alle gedetecteerde vaststellingen beoordeeld"),
}


def localized_state(label: str, value: Any, language: str) -> Any:
    if (language not in ("fr", "nl") or not isinstance(value, str)
            or label not in ("Identity", "Page mapping", "Literal fidelity", "Human support state",
                             "Legal text check", "Automated legal support", "Decision",
                             "Reviewed release scope", "Review scope")):
        return value
    copy = _STATE_COPY.get(value)
    return f"{copy[0 if language == 'fr' else 1]} ({value})" if copy else value


def readable_findings(report: dict[str, Any]) -> tuple[str, ...]:
    """Independent dimensions and attributable review near each finding.

    Render these strings ONLY as inert text, never as Markdown/HTML syntax.
    Technical detail remains in canonical JSON and separate evidence blocks.
    """
    language = receipt_locale(report)
    not_recorded = {"en": "No saved decision for this finding.",
                    "fr": "Aucune décision enregistrée pour ce constat.",
                    "nl": "Geen opgeslagen beslissing voor deze vaststelling."}[language]
    labels = (
        ("reference_id", "Reference ID"), ("literal", "Literal citation"),
        ("identity", "Identity"), ("page_mapping", "Page mapping"),
        ("fidelity", "Literal fidelity"), ("support", "Human support state"),
        ("version_id", "Preserved source version"), ("source_sha256", "Source SHA-256"),
        ("pdf_page", "Physical PDF page"), ("printed_page", "Printed page"), ("bundle_page", "Bundle page"),
        ("quoted_text", "Quoted text"), ("legal_status", "Legal text check"),
        ("legal_reason", "Legal text check reason"), ("legal_corpus_version", "Pinned law version"),
        ("legal_corpus_text_sha256", "Pinned law text SHA-256"),
    )
    by_ref: dict[str, list[dict[str, Any]]] = {}
    for decision in report.get("human_decisions", []):
        if isinstance(decision, dict) and isinstance(decision.get("reference_id"), str):
            by_ref.setdefault(decision["reference_id"], []).append(decision)
    rows: list[str] = []
    for finding in report.get("findings", []):
        if not isinstance(finding, dict):
            raise ValueError("invalid readable finding")
        lines = [f"{localized_label(label, language)}: {localized_state(label, finding[key], language)}"
                 for key, label in labels if key in finding and finding[key] is not None]
        lines.append(f"{localized_label('Automated legal support', language)}: "
                     f"{localized_state('Automated legal support', 'not_assessed', language)}")
        decisions = by_ref.get(str(finding.get("reference_id")), [])
        if not decisions:
            lines.append(not_recorded)
        for decision in decisions:
            for field, label in (("decision", "Decision"), ("reviewer_id", "Reviewer identity"),
                                 ("timestamp", "Review timestamp"), ("request_id", "Review request ID"),
                                 ("rationale", "Rationale")):
                if field in decision and decision[field] is not None:
                    lines.append(f"{localized_label(label, language)}: {localized_state(label, decision[field], language)}")
        rows.append("\n".join(lines))
    return tuple(rows)
