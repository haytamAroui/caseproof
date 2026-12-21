"""Deterministic FR/NL evidence-status guards for invoice payment and preliminary expert findings.

Pure module (no FastAPI, ORM, or LLM SDK imports). Strictly advisory cues:
never modifies exhibit_passages.status_mismatch() or frozen RULES markers
("status-cue-v2" / "status-cue-v3") used for historical export replay.

Each guard abstains (returns None) on:
- negations in the claim sentence
- conditional statements in the claim sentence
- partial payment wording (invoice guard) or claim-marked preliminary wording (expert guard)
- subsequent confirmation / actual payment proof or final expert report in the excerpt
- unrelated transactions (disjoint explicit invoice/report IDs or disjoint EUR amounts)
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

KIND_INVOICE_ISSUED_NOT_PAID = "invoice_issued_not_paid"
KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE = "preliminary_expert_not_definitive"
KIND_CONTRADICTORY_EVIDENCE = "contradictory_evidence"
RESOLUTION_NO_GUARD = "no_guard"
RESOLUTION_WARNING = "warning"
RESOLUTION_CONFIRMED_ACROSS_PASSAGES = "confirmed_across_passages"
RESOLUTION_CONTRADICTORY_EVIDENCE = "contradictory_evidence"
RULES = "evidence-status-guard-v4"

# Guarded claim negation: avoids suppressing affirmative wording such as "payé sans réserve".
_NEGATION = re.compile(
    r"(?<!\w)(?:ne|pas|jamais|non|aucun|aucune|rien|ni|niet|nooit|geen|nog\s+niet|geenszins)(?!\w)"
    r"|\bn['’]"
    r"|(?<!\w)sans\s+(?:payer|avoir\s+pay[ée]|r[èe]glement|paiement|conclure|avoir\s+conclu|preuver?|preuve)(?!\w)"
    r"|(?<!\w)zonder\s+(?:betaling|te\s+betalen|bewijs|besluit|vaststelling)(?!\w)",
    re.IGNORECASE,
)

# Conditional framing in the claim sentence.
_CONDITIONAL = re.compile(
    r"(?<!\w)(?:si|sous\s+r[ée]serve\s+(?:de|que)|[àa]\s+condition\s+que|pour\s+autant\s+que|"
    r"en\s+cas\s+de|dans\s+l['’]hypoth[èe]se\s+o[ùu]|selon\s+que|d[èe]s\s+lors\s+que|sauf\s+si|"
    r"indien|mits|voor\s+zover|in\s+zoverre|onder\s+voorbehoud\s+(?:van|dat)|"
    r"op\s+voorwaarde\s+dat|ingeval|tenzij)(?!\w)"
    r"|(?:^|[,;:])\s*als\s+",
    re.IGNORECASE,
)

# Invoice issuance vs payment cues.
_PAYMENT_CLAIM_CUES: tuple[str, ...] = (
    "a payé",
    "a paye",
    "payé",
    "payée",
    "payés",
    "payées",
    "a réglé",
    "réglé",
    "réglée",
    "réglés",
    "réglées",
    "a acquitté",
    "acquitté",
    "acquittée",
    "a versé",
    "versé",
    "versée",
    "a soldé",
    "soldé",
    "soldée",
    "paiement effectué",
    "facture payée",
    "facture réglée",
    "facture acquittée",
    "heeft betaald",
    "werd betaald",
    "is betaald",
    "betaalde",
    "betaald",
    "heeft voldaan",
    "voldaan",
    "heeft overgeschreven",
    "overgeschreven",
    "heeft overgemaakt",
    "overgemaakt",
    "vereffend",
    "betaling uitgevoerd",
    "factuur betaald",
    "factuur voldaan",
)

_INVOICE_ANCHOR = re.compile(r"(?<!\w)(?:factures?|factu(?:ur|ren))(?!\w)", re.IGNORECASE)

_INVOICE_ISSUED_CUES: tuple[str, ...] = (
    "émise",
    "émis",
    "établie",
    "établi",
    "envoyée",
    "adressée",
    "à payer",
    "payable",
    "reste à payer",
    "impayée",
    "impayé",
    "non payée",
    "non payé",
    "uitgereikt",
    "opgesteld",
    "verzonden",
    "verstuurd",
    "betaalbaar",
    "te betalen",
    "nog te betalen",
    "onbetaalde",
    "onbetaald",
    "niet betaald",
)

_PARTIAL_PAYMENT = re.compile(
    r"(?<!\w)(?:acomptes?|paiements?\s+partiels?|r[èe]glements?\s+partiels?|"
    r"partiellement|en\s+partie|partiel(?:le)?s?|tranches?|"
    r"voorschot(?:ten)?|gedeeltelijk(?:e)?|deelbetaling(?:en)?|ten\s+dele|schijf)(?!\w)",
    re.IGNORECASE,
)

# Phrases that mention payment/receipt only in a negated or unpaid sense inside an excerpt.
_UNPAID_PHRASE_SCRUB = re.compile(
    r"(?<!\w)(?:non\s+(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|sold[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"pas\s+(?:encore\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"impay[ée]e?s?|reste\s+[àa]\s+payer|[àa]\s+payer|payable|"
    r"nog\s+niet\s+(?:betaald|voldaan|vereffend|ontvangen)|"
    r"niet\s+(?:betaald|voldaan|vereffend|ontvangen)|"
    r"onbetaald(?:e)?|nog\s+te\s+betalen|te\s+betalen|betaalbaar)(?!\w)",
    re.IGNORECASE,
)

_PAYMENT_CONFIRMED = re.compile(
    r"(?<!\w)(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|sold[ée]e?s?|encaiss[ée]e?s?|"
    r"virement\s+re[çc]u|paiement\s+re[çc]u|paiement\s+confirm[ée]|"
    r"attestation\s+de\s+paiement|preuve\s+de\s+paiement|re[çc]ue?\s+(?:le|en\s+date)|"
    r"betaald(?:e)?|voldaan|vereffend|betaling\s+ontvangen|overschrijving\s+ontvangen|"
    r"betaling\s+bevestigd|betalingsbewijs|reeds\s+betaald|ontvangen\s+op)(?!\w)",
    re.IGNORECASE,
)

# Expert preliminary vs definitive conclusion cues.
_EXPERT_CONTEXT = re.compile(
    r"(?<!\w)(?:experts?|expertises?|deskundigen?(?:verslag|onderzoek)?|gerechtsdeskundigen?|"
    r"rapport\s+(?:d['’]expertise|pr[ée]liminaire|d[ée]finitif))(?!\w)",
    re.IGNORECASE,
)

_EXPERT_DEFINITIVE_CUES: tuple[str, ...] = (
    "a conclu",
    "conclu à",
    "conclut à",
    "établi définitivement",
    "définitivement établi",
    "responsabilité exclusive",
    "faute exclusive",
    "faute établie",
    "cause établie",
    "rapport définitif",
    "conclusions définitives",
    "besloot tot",
    "besluit tot",
    "besloot de deskundige tot",
    "besloot de gerechtsdeskundige tot",
    "besluit de deskundige tot",
    "besluit de gerechtsdeskundige tot",
    "heeft besloten",
    "definitief vastgesteld",
    "uitsluitende aansprakelijkheid",
    "exclusieve aansprakelijkheid",
    "aansprakelijkheid vastgesteld",
    "fout vastgesteld",
    "vastgestelde fout",
    "oorzaak vastgesteld",
    "vastgestelde oorzaak",
    "definitief verslag",
    "eindverslag",
    "definitieve conclusie",
)

_EXPERT_PRELIMINARY_CUES: tuple[str, ...] = (
    "préliminaire",
    "provisoire",
    "demeure à déterminer",
    "reste à déterminer",
    "essais complémentaires",
    "examens complémentaires",
    "investigations complémentaires",
    "analyses complémentaires",
    "non définitif",
    "non définitive",
    "en attente des résultats",
    "sous réserve d'essais",
    "voorlopige",
    "voorlopig",
    "kan pas",
    "nog te bepalen",
    "blijft te bepalen",
    "bijkomende labotests",
    "bijkomende testen",
    "bijkomend onderzoek",
    "aanvullend onderzoek",
    "niet definitief",
    "niet definitieve",
    "in afwachting van",
    "verdere analyse",
)

_NON_FINAL_SCRUB = re.compile(
    r"(?<!\w)(?:non\s+d[ée]finitif(?:ve)?|pas\s+(?:encore\s+)?d[ée]finitif(?:ve)?|"
    r"avant\s+(?:d[ée]p[ôo]t\s+du\s+)?rapport\s+d[ée]finitif|"
    r"niet\s+definitief(?:ve)?|nog\s+niet\s+definitief(?:ve)?|"
    r"voor(?:afgaand\s+aan)?\s+het\s+eindverslag)(?!\w)",
    re.IGNORECASE,
)

_EXPERT_FINAL_REPORT = re.compile(
    r"(?<!\w)(?:rapport\s+d[ée]finitif|conclusions\s+d[ée]finitives|"
    r"conclu\s+d[ée]finitivement|d[ée]finitivement\s+[ée]tabli|"
    r"eindverslag|definitief\s+verslag|definitieve\s+conclusie|definitief\s+vastgesteld)(?!\w)",
    re.IGNORECASE,
)

# Transaction/reference extraction for unrelated-item abstention.
_REF_ID = re.compile(
    r"(?<!\w)(?:facture|factuur|rapport|dossier|expertise|pi[èe]ce|stuk|lot|verslag)\s+"
    r"(?:n[°o]\.?|nr\.?|num[ée]ro|#)?\s*([A-Z]{0,4}\d{1,6}(?:[-/]\d{1,6})?)(?!\w)",
    re.IGNORECASE,
)

_PAYMENT_NEGATED_IN_SOURCE = re.compile(
    r"(?<!\w)(?:aucun(?:e)?\s+(?:en\s+)?(?:paiement|virement|r[èe]glement|versement|encaissement|preuve\s+de\s+paiement)|"
    r"pas\s+de\s+(?:paiement|virement|r[èe]glement|versement|preuve\s+de\s+paiement)|"
    r"jamais\s+(?:[ée]t[ée]\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"ne\s+(?:\w+\s+){0,2}(?:pas|jamais|aucun(?:e)?)\s+(?:[ée]t[ée]\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"n['’](?:a|ont)\s+(?:pas|jamais|rien)\s+(?:[ée]t[ée]\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"sans\s+(?:paiement|r[èe]glement)|absence\s+de\s+paiement|d[ée]faut\s+de\s+paiement|"
    r"geen\s+(?:enkele\s+)?(?:betaling|overschrijving|betalingsbewijs|ontvangst)|"
    r"nooit\s+(?:betaald|voldaan|vereffend|ontvangen)|"
    r"zonder\s+betaling|uitblijven\s+van\s+betaling|"
    r"heeft\s+(?:\w+\s+)?niet\s+(?:betaald|voldaan|vereffend|ontvangen)|"
    r"no\s+payment\s+received|never\s+paid|without\s+payment)(?!\w)",
    re.IGNORECASE,
)

_FUTURE_OR_CONDITIONAL_SOURCE = re.compile(
    r"(?<!\w)(?:sera|seront|va\s+[êe]tre|doit\s+[êe]tre|devra\s+[êe]tre|devrait|pourrait|"
    r"prochainement|ult[ée]rieurement|sous\s+peu|[àa]\s+venir|bient[ôo]t|"
    r"est\s+attendu(?:e)?|en\s+attente|en\s+cours\s+de\s+r[ée]daction|en\s+pr[ée]paration|"
    r"pr[ée]vu(?:e)?\s+(?:le|pour|en)|promis(?:e)?|annonc[ée](?:e)?|"
    r"sous\s+r[ée]serve\s+(?:de|que)|[àa]\s+condition\s+que|pour\s+autant\s+que|"
    r"en\s+cas\s+de|dans\s+l['’]hypoth[èe]se|sauf\s+si|"
    r"zal|zullen|binnenkort|later|wordt\s+verwacht|in\s+voorbereiding|in\s+opmaak|"
    r"nog\s+in\s+behandeling|moet\s+nog|zou|zouden|op\s+termijn|aangekondigd|in\s+afwachting|"
    r"indien|mits|voor\s+zover|in\s+zoverre|onder\s+voorbehoud\s+(?:van|dat)|"
    r"op\s+voorwaarde\s+dat|ingeval|tenzij|mocht(?:en)?|"
    r"will\s+be|soon|expected|forthcoming|pending|would|might|could|unless|subject\s+to)(?!\w)"
    r"|(?:^|[,;:])\s*(?:si|if)\s+",
    re.IGNORECASE,
)

_EXPERT_NEGATIVE_CONCLUSION = re.compile(
    r"(?<!\w)(?:aucune\s+(?:responsabilit[ée]|faute|cause|preuve|lien\s+causal)|"
    r"ne\s+peut\s+(?:[êe]tre\s+[ée]tabli(?:e)?|conclure)|"
    r"ne\s+retient\s+(?:aucune|pas\s+de)\s+(?:responsabilit[ée]|faute|cause)|"
    r"exclut\s+(?:toute\s+)?(?:responsabilit[ée]|faute|cause)|"
    r"pas\s+de\s+(?:responsabilit[ée]|faute|cause)|"
    r"sans\s+(?:responsabilit[ée]|faute)|non\s+responsable|non\s+fautif(?:ve)?|"
    r"non\s+[ée]tabli(?:e)?|impossible\s+(?:de\s+d[ée]terminer|d['’][ée]tablir)|"
    r"ind[ée]termin[ée](?:e)?|ne\s+permet\s+pas\s+d['’][ée]tablir|"
    r"geen\s+(?:enkele\s+)?(?:aansprakelijkheid|fout|oorzaak|bewijs|causaal\s+verband)|"
    r"niet\s+(?:kan|kunnen)\s+worden\s+vastgesteld|kan\s+niet\s+worden\s+vastgesteld|"
    r"sluit\s+(?:elke\s+|iedere\s+)?(?:aansprakelijkheid|fout)\s+uit|"
    r"niet\s+aansprakelijk|geen\s+schuld|niet\s+vastgesteld|"
    r"onmogelijk\s+(?:om\s+)?vast\s+te\s+stellen|onbepaald|"
    r"laat\s+niet\s+toe\s+.*vast\s+te\s+stellen|"
    r"no\s+(?:liability|fault|cause)|cannot\s+be\s+established|excludes?\s+liability|not\s+liable|inconclusive)(?!\w)",
    re.IGNORECASE,
)

_EXPERT_AFFIRMATIVE_CONCLUSION = re.compile(
    r"(?<!\w)(?:concluant|conclut|a\s+conclu|[ée]tablit|[ée]tablissant|[ée]tabli(?:e)?|"
    r"retient|retenant|confirme|confirmant|impute|imputant|attribue|attribuant|"
    r"d[ée]montre|d[ée]montrant|"
    r"vastgesteld|vaststelt|stelt\s+vast|besluit|besloot|heeft\s+besloten|"
    r"bevestigt|bevestigd|toeschrijft|wijt|concludeert|heeft\s+geconcludeerd|aangetoond|"
    r"concludes?|concluding|established|establishes|confirms?|confirmed|finds?|found)(?!\w)",
    re.IGNORECASE,
)

_TOPIC_LIABILITY = re.compile(r"(?<!\w)(?:responsabilit[ée]|aansprakelijk(?:heid)?|liabilit(?:y|ies)|liable)(?!\w)", re.IGNORECASE)
_TOPIC_FAULT = re.compile(r"(?<!\w)(?:fautes?|fout(?:vaststelling)?|faults?)(?!\w)", re.IGNORECASE)
_TOPIC_CAUSE = re.compile(r"(?<!\w)(?:causes?|origines?|oorzaa?k(?:en)?|origins?)(?!\w)", re.IGNORECASE)
_EXPERT_NEGATED_IN_PASSAGE = re.compile(
    r"(?<!\w)(?:aucun(?:e)?\s+rapport\s+d[ée]finitif|pas\s+de\s+rapport\s+d[ée]finitif|"
    r"geen\s+(?:definitief\s+verslag|eindverslag)|niet\s+ingediend|non\s+d[ée]pos[ée]|non\s+remis)(?!\w)",
    re.IGNORECASE,
)

# Reversal / dispute / contradiction markers for cross-passage reconciliation.
_PAYMENT_REVERSED = re.compile(
    r"(?<!\w)(?:virement\s+rejet[ée]|rejet\s+de\s+pr[ée]l[èe]vement|rejet[ée]e?s?|"
    r"paiement\s+annul[ée]|annul[ée]e?s?|rembours[ée]e?s?|contrepass[ée]e?s?|"
    r"sans\s+provision|provision\s+insuffisante|contest[ée]e?s?|"
    r"impay[ée]\s+constat[ée]|demeure\s+impay[ée]e?|reste\s+impay[ée]e?|"
    r"teruggeboekt|stornering|geweigerd(?:e)?|geannuleerd(?:e)?|terugbetaald(?:e)?|"
    r"onvoldoende\s+dekking|betwist(?:e)?|blijft\s+onbetaald|onbetaald\s+gebleven)(?!\w)",
    re.IGNORECASE,
)
_EXPERT_CONTRADICTED = re.compile(
    r"(?<!\w)(?:contredit(?:e)?|r[ée]voqu[ée]e?s?|contest[ée]e?s?|annul[ée]e?s?|"
    r"[ée]cart[ée]e?s?|responsabilit[ée]\s+partag[ée]e|nouvelle\s+expertise|"
    r"contre[- ]expertise|"
    r"tegenspreekt|weerlegd(?:e)?|betwist(?:e)?|vernietigd(?:e)?|"
    r"terzijde\s+geschoven|gedeelde\s+aansprakelijkheid|tegenexpertise|"
    r"nieuwe\s+deskundige)(?!\w)",
    re.IGNORECASE,
)

_MONTHS: dict[str, int] = {
    "janvier": 1, "januari": 1, "jan": 1, "january": 1,
    "février": 2, "fevrier": 2, "februari": 2, "feb": 2, "february": 2,
    "mars": 3, "maart": 3, "march": 3,
    "avril": 4, "april": 4,
    "mai": 5, "mei": 5, "may": 5,
    "juin": 6, "juni": 6, "june": 6,
    "juillet": 7, "juli": 7, "july": 7,
    "août": 8, "aout": 8, "augustus": 8, "august": 8,
    "septembre": 9, "september": 9,
    "octobre": 10, "oktober": 10, "october": 10,
    "novembre": 11, "november": 11,
    "décembre": 12, "decembre": 12, "december": 12,
}
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_DMY_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_DATE_DMY_WORD = re.compile(
    r"(?<!\d)(\d{1,2})\s+(" + "|".join(re.escape(m) for m in _MONTHS) + r")\.?\s+(\d{4})(?!\d)",
    re.IGNORECASE,
)
_BARE_INVOICE_NO = re.compile(r"(?<!\w)(?:n[°o]\.?|nr\.?|no\.?)\s*([A-Z]{0,4}\d{2,6}[-/]\d{1,6})(?!\w)", re.IGNORECASE)
_EUR_AMOUNT = re.compile(
    r"(?:EUR|€)\s*(\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"|(\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(?:EUR|€|euros?)",
    re.IGNORECASE,
)


def _find_cue(text: str, cues: tuple[str, ...]) -> str | None:
    low = text.casefold()
    for cue in cues:
        if re.search(r"(?<!\w)" + re.escape(cue) + r"(?!\w)", low) is not None:
            return cue
    return None


def _extract_amounts(text: str) -> set[Decimal]:
    out: set[Decimal] = set()
    for m in _EUR_AMOUNT.finditer(text):
        raw = (m.group(1) or m.group(2) or "").replace("\u00a0", "").replace(" ", "")
        if not raw:
            continue
        if "," in raw:
            norm = raw.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
            norm = raw.replace(".", "")
        else:
            norm = raw
        try:
            out.add(Decimal(norm))
        except InvalidOperation:
            continue
    return out


def _extract_refs(text: str) -> set[str]:
    refs = {m.group(1).upper() for m in _REF_ID.finditer(text)}
    refs.update(m.group(1).upper() for m in _BARE_INVOICE_NO.finditer(text))
    return refs


def _has_conflicting_identifiers(claim: str, excerpt: str) -> bool:
    claim_refs = _extract_refs(claim)
    excerpt_refs = _extract_refs(excerpt)
    if claim_refs and excerpt_refs and claim_refs.isdisjoint(excerpt_refs):
        return True
    claim_amounts = _extract_amounts(claim)
    excerpt_amounts = _extract_amounts(excerpt)
    if claim_amounts and excerpt_amounts and claim_amounts.isdisjoint(excerpt_amounts):
        return True
    return False


def invoice_payment_mismatch(claim: str, excerpt: str) -> dict[str, str] | None:
    """Flag when a claim asserts payment while the cited invoice passage only shows issuance/unpaid status."""
    claim_text = claim.strip()
    excerpt_text = excerpt.strip()
    if not claim_text or not excerpt_text:
        return None
    claim_cue = _find_cue(claim_text, _PAYMENT_CLAIM_CUES)
    if claim_cue is None:
        return None
    if _INVOICE_ANCHOR.search(excerpt_text) is None:
        return None
    passage_cue = _find_cue(excerpt_text, _INVOICE_ISSUED_CUES)
    if passage_cue is None:
        return None
    # Abstain when claim itself states unpaid/issued status, negation, conditionality, or partial payment.
    if (
        _find_cue(claim_text, _INVOICE_ISSUED_CUES) is not None
        or _NEGATION.search(claim_text)
        or _CONDITIONAL.search(claim_text)
        or _PARTIAL_PAYMENT.search(claim_text)
        or _PARTIAL_PAYMENT.search(excerpt_text)
    ):
        return None
    # Abstain when the excerpt also confirms payment or receipt (after scrubbing negated/unpaid phrases),
    # unless the excerpt negates payment or is future/conditional/hypothetical.
    if _is_invoice_confirmed_passage(excerpt_text):
        return None
    # Abstain on unrelated transaction IDs or EUR amounts.
    if _has_conflicting_identifiers(claim_text, excerpt_text):
        return None
    return {
        "kind": KIND_INVOICE_ISSUED_NOT_PAID,
        "claim_cue": claim_cue,
        "passage_cue": passage_cue,
    }


def expert_conclusion_mismatch(claim: str, excerpt: str) -> dict[str, str] | None:
    """Flag when a claim asserts a definitive expert conclusion while the cited report is preliminary."""
    claim_text = claim.strip()
    excerpt_text = excerpt.strip()
    if not claim_text or not excerpt_text:
        return None
    if not (_EXPERT_CONTEXT.search(claim_text) or _EXPERT_CONTEXT.search(excerpt_text)):
        return None
    claim_cue = _find_cue(claim_text, _EXPERT_DEFINITIVE_CUES)
    if claim_cue is None:
        return None
    passage_cue = _find_cue(excerpt_text, _EXPERT_PRELIMINARY_CUES)
    if passage_cue is None:
        return None
    # Abstain when claim itself qualifies the finding as preliminary, negated, or conditional.
    if (
        _find_cue(claim_text, _EXPERT_PRELIMINARY_CUES) is not None
        or _NEGATION.search(claim_text)
        or _CONDITIONAL.search(claim_text)
    ):
        return None
    # Abstain only when excerpt provides a completed, substantive affirmative final report supporting the claim.
    if _is_expert_confirmed_passage(excerpt_text, claim_text):
        return None
    # Abstain on unrelated dossier/report/exhibit identifiers or EUR amounts.
    if _has_conflicting_identifiers(claim_text, excerpt_text):
        return None
    return {
        "kind": KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE,
        "claim_cue": claim_cue,
        "passage_cue": passage_cue,
    }


def detect_evidence_status_guard(claim: str, excerpt: str) -> dict[str, str] | None:
    """Return the first matching advisory evidence-status guard cue, or None."""
    return invoice_payment_mismatch(claim, excerpt) or expert_conclusion_mismatch(claim, excerpt)


def _extract_dates(text: str) -> list[date]:
    out: list[date] = []
    for m in _DATE_ISO.finditer(text):
        try:
            out.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            continue
    for m in _DATE_DMY_NUM.finditer(text):
        try:
            out.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
        except ValueError:
            continue
    for m in _DATE_DMY_WORD.finditer(text):
        month = _MONTHS.get(m.group(2).casefold())
        if month is None:
            continue
        try:
            out.append(date(int(m.group(3)), month, int(m.group(1))))
        except ValueError:
            continue
    return out


def _latest_date(text: str) -> date | None:
    dates = _extract_dates(text)
    return max(dates) if dates else None


def _passage_identity_relation(
    claim_text: str,
    anchor_text: str,
    candidate_text: str,
) -> str:
    """Classify candidate passage relative to claim + anchor passage: 'disjoint', 'amount_conflict', 'unmatched', or 'match'."""
    claim_refs = _extract_refs(claim_text)
    anchor_refs = _extract_refs(anchor_text)
    cand_refs = _extract_refs(candidate_text)
    claim_amounts = _extract_amounts(claim_text)
    anchor_amounts = _extract_amounts(anchor_text)
    cand_amounts = _extract_amounts(candidate_text)

    if anchor_refs and cand_refs and anchor_refs.isdisjoint(cand_refs):
        return "disjoint"
    if claim_refs and cand_refs and claim_refs.isdisjoint(cand_refs):
        return "disjoint"

    shared_ref = bool((anchor_refs | claim_refs) & cand_refs)
    if shared_ref:
        ref_amounts = anchor_amounts or claim_amounts
        if ref_amounts and cand_amounts and ref_amounts.isdisjoint(cand_amounts):
            return "amount_conflict"
        return "match"

    if anchor_amounts and cand_amounts and anchor_amounts.isdisjoint(cand_amounts):
        return "disjoint"
    if claim_amounts and cand_amounts and claim_amounts.isdisjoint(cand_amounts):
        return "disjoint"

    shared_amount = bool((anchor_amounts | claim_amounts) & cand_amounts)
    if shared_amount:
        return "match"

    if anchor_refs or claim_refs or anchor_amounts or claim_amounts:
        return "unmatched"
    return "match"


def _is_invoice_confirmed_passage(text: str) -> bool:
    if (
        _PARTIAL_PAYMENT.search(text)
        or _PAYMENT_NEGATED_IN_SOURCE.search(text)
        or _FUTURE_OR_CONDITIONAL_SOURCE.search(text)
    ):
        return False
    scrubbed = _UNPAID_PHRASE_SCRUB.sub(" ", text)
    return _PAYMENT_CONFIRMED.search(scrubbed) is not None


def _is_expert_final_report_passage(text: str) -> bool:
    if _EXPERT_NEGATED_IN_PASSAGE.search(text) or _FUTURE_OR_CONDITIONAL_SOURCE.search(text):
        return False
    scrubbed = _NON_FINAL_SCRUB.sub(" ", text)
    return _EXPERT_FINAL_REPORT.search(scrubbed) is not None


def _expert_topics_supported(claim_text: str, passage_text: str) -> bool:
    matched_any_topic = False
    for topic_re in (_TOPIC_LIABILITY, _TOPIC_FAULT, _TOPIC_CAUSE):
        if topic_re.search(claim_text):
            matched_any_topic = True
            if topic_re.search(passage_text) is None:
                return False
    return matched_any_topic or (_EXPERT_AFFIRMATIVE_CONCLUSION.search(passage_text) is not None)


_ATTRIBUTION = re.compile(
    r"(?:^|[\s'’])(?:faute|responsabilité|fout|aansprakelijkheid)"
    r"(?:\s+(?:établie|exclusive|partagée|vastgesteld))?\s+"
    r"(?:du |de la |de l['’]|de |van de |van het |van )([^.;:\n]+)"
)


def _attributions(text: str) -> list[str]:
    return [
        re.sub(r"\s+(?:definitief )?(?:vastgesteld|bevestigd)(?: werd| is)?$", "", party.strip())
        for party in _ATTRIBUTION.findall(text)
    ]


def _supports_attribution(claim: str, report: str) -> bool:
    # A shared dossier and topic cannot identify the responsible party.
    draft, source = (" ".join(value.lower().split()) for value in (claim, report))
    parties = _attributions(draft)
    if _TOPIC_LIABILITY.search(draft) or _TOPIC_FAULT.search(draft):
        if len(parties) != 1 or parties != _attributions(source):
            return False
    exclusive = r"\b(?:exclusive|exclusivement|seule|uitsluitend|uitsluitende|exclusief|exclusieve|enige)\b"
    shared = r"\b(?:partagée|conjointe|solidaire|gedeelde?|gezamenlijke?|hoofdelijke?)\b"
    if re.search(exclusive, draft):
        return bool(re.search(exclusive, source) and not re.search(shared, source))
    if re.search(shared, draft):
        return bool(re.search(shared, source) and not re.search(exclusive, source))
    return True


def _is_expert_confirmed_passage(text: str, claim_text: str = "") -> bool:
    if not _is_expert_final_report_passage(text):
        return False
    if _EXPERT_NEGATIVE_CONCLUSION.search(text):
        return False
    if _EXPERT_AFFIRMATIVE_CONCLUSION.search(text) is None:
        return False
    if claim_text and not _expert_topics_supported(claim_text, text):
        return False
    return _supports_attribution(claim_text, text)


def _find_contradiction_in_passage(
    *,
    family: str,
    text: str,
    reversal_re: re.Pattern[str],
    check_negative_final: bool = True,
) -> str | None:
    if family == "expert" and check_negative_final and _is_expert_final_report_passage(text):
        neg = _EXPERT_NEGATIVE_CONCLUSION.search(text)
        if neg is not None:
            return neg.group(0)
    return _find_reversal(text, reversal_re)


_NEGATED_REVERSAL_SCRUB = re.compile(
    r"(?<!\w)(?:sans\s+contestation|non\s+(?:contest[ée]e?s?|rejet[ée]e?s?|annul[ée]e?s?|r[ée]voqu[ée]e?s?|contredit(?:e)?s?)|"
    r"pas\s+(?:contest[ée]e?s?|rejet[ée]e?s?|annul[ée]e?s?)|"
    r"zonder\s+betwisting|niet\s+(?:betwist(?:e)?|geweigerd(?:e)?|geannuleerd(?:e)?|weerlegd(?:e)?|vernietigd(?:e)?)|"
    r"nooit\s+betwist|geen\s+betwisting)(?!\w)",
    re.IGNORECASE,
)


def _find_reversal(text: str, reversal_re: re.Pattern[str]) -> str | None:
    scrubbed = _NEGATED_REVERSAL_SCRUB.sub(" ", text)
    m = reversal_re.search(scrubbed)
    return m.group(0) if m is not None else None


def _reconcile_family(
    *,
    family: str,
    claim_text: str,
    passages: list[str],
) -> dict[str, Any]:
    if family == "invoice":
        if (
            _find_cue(claim_text, _PAYMENT_CLAIM_CUES) is None
            or _find_cue(claim_text, _INVOICE_ISSUED_CUES) is not None
            or _NEGATION.search(claim_text)
            or _CONDITIONAL.search(claim_text)
            or _PARTIAL_PAYMENT.search(claim_text)
        ):
            return {"resolution": RESOLUTION_NO_GUARD}
        single_fn = invoice_payment_mismatch
        is_confirm = _is_invoice_confirmed_passage
        reversal_re = _PAYMENT_REVERSED
    else:
        if (
            _find_cue(claim_text, _EXPERT_DEFINITIVE_CUES) is None
            or _find_cue(claim_text, _EXPERT_PRELIMINARY_CUES) is not None
            or _NEGATION.search(claim_text)
            or _CONDITIONAL.search(claim_text)
        ):
            return {"resolution": RESOLUTION_NO_GUARD}
        single_fn = expert_conclusion_mismatch
        is_confirm = _is_expert_confirmed_passage
        reversal_re = _EXPERT_CONTRADICTED

    warning_idx: int | None = None
    warning_res: dict[str, str] | None = None
    for idx, p in enumerate(passages):
        hit = single_fn(claim_text, p)
        if hit is not None:
            warning_idx = idx
            warning_res = hit
            break

    confirm_indices = [
        idx
        for idx, p in enumerate(passages)
        if (
            (is_confirm(p) if family == "invoice" else _is_expert_confirmed_passage(p, claim_text))
            and (family == "invoice" or _EXPERT_CONTEXT.search(claim_text) or _EXPERT_CONTEXT.search(p))
        )
    ]

    if warning_idx is None:
        # Even without an issued/preliminary warning passage, surface explicit reversal/contradiction
        # or a negative definitive expert conclusion when a confirming passage exists for the same identity.
        for c_idx in confirm_indices:
            if _has_conflicting_identifiers(claim_text, passages[c_idx]):
                continue
            for r_idx, p in enumerate(passages):
                rev_cue = _find_contradiction_in_passage(family=family, text=p, reversal_re=reversal_re)
                if rev_cue is None and family == "invoice" and r_idx != c_idx:
                    neg_pay = _PAYMENT_NEGATED_IN_SOURCE.search(p)
                    if neg_pay is not None:
                        rev_cue = neg_pay.group(0)
                if rev_cue is None:
                    continue
                if r_idx != c_idx:
                    rel = _passage_identity_relation(claim_text, passages[c_idx], p)
                    if rel not in ("match", "amount_conflict"):
                        continue
                return {
                    "kind": KIND_CONTRADICTORY_EVIDENCE,
                    "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                    "claim_cue": _find_cue(
                        claim_text,
                        _PAYMENT_CLAIM_CUES if family == "invoice" else _EXPERT_DEFINITIVE_CUES,
                    ),
                    "passage_cue": rev_cue,
                    "warning_passage_index": None,
                    "confirming_passage_index": c_idx,
                    "contradicting_passage_index": r_idx,
                }
        return {"resolution": RESOLUTION_NO_GUARD}

    assert warning_res is not None
    anchor_text = passages[warning_idx]

    # A definitive expert report that explicitly denies/rejects liability/fault/cause contradicts the claim,
    # and an older final report superseded by a later preliminary report is a temporal contradiction.
    if family == "expert":
        d_warn = _latest_date(anchor_text)
        for idx, p in enumerate(passages):
            if idx == warning_idx or not _is_expert_final_report_passage(p):
                continue
            rel = _passage_identity_relation(claim_text, anchor_text, p)
            if rel not in ("match", "amount_conflict"):
                continue
            neg = _EXPERT_NEGATIVE_CONCLUSION.search(p)
            if neg is not None:
                return {
                    "kind": KIND_CONTRADICTORY_EVIDENCE,
                    "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                    "claim_cue": warning_res["claim_cue"],
                    "passage_cue": neg.group(0),
                    "warning_passage_index": warning_idx,
                    "confirming_passage_index": None,
                    "contradicting_passage_index": idx,
                }
            d_conf = _latest_date(p)
            if d_warn is not None and d_conf is not None and d_warn > d_conf:
                return {
                    "kind": KIND_CONTRADICTORY_EVIDENCE,
                    "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                    "claim_cue": warning_res["claim_cue"],
                    "passage_cue": warning_res["passage_cue"],
                    "warning_passage_index": warning_idx,
                    "confirming_passage_index": idx,
                    "contradicting_passage_index": warning_idx,
                }

    matched_confirm_idx: int | None = None
    for idx, p in enumerate(passages):
        if idx == warning_idx:
            continue
        confirmed = is_confirm(p) if family == "invoice" else _is_expert_confirmed_passage(p, claim_text)
        if confirmed:
            rel = _passage_identity_relation(claim_text, anchor_text, p)
            if rel == "amount_conflict":
                return {
                    "kind": KIND_CONTRADICTORY_EVIDENCE,
                    "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                    "claim_cue": warning_res["claim_cue"],
                    "passage_cue": warning_res["passage_cue"],
                    "warning_passage_index": warning_idx,
                    "confirming_passage_index": idx,
                    "contradicting_passage_index": idx,
                }
            if rel == "match":
                d_warn = _latest_date(anchor_text)
                d_conf = _latest_date(p)
                if d_warn is not None and d_conf is not None and d_warn > d_conf:
                    return {
                        "kind": KIND_CONTRADICTORY_EVIDENCE,
                        "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                        "claim_cue": warning_res["claim_cue"],
                        "passage_cue": warning_res["passage_cue"],
                        "warning_passage_index": warning_idx,
                        "confirming_passage_index": idx,
                        "contradicting_passage_index": warning_idx,
                    }
                matched_confirm_idx = idx
                break

    if matched_confirm_idx is not None:
        # Check if any matching passage (including the confirming passage itself) reverses, negates, or disputes it.
        for r_idx, p in enumerate(passages):
            rev_cue = _find_contradiction_in_passage(family=family, text=p, reversal_re=reversal_re)
            if rev_cue is None and family == "invoice" and r_idx != matched_confirm_idx:
                neg_pay = _PAYMENT_NEGATED_IN_SOURCE.search(p)
                if neg_pay is not None:
                    rev_cue = neg_pay.group(0)
            if rev_cue is None:
                continue
            if r_idx != matched_confirm_idx:
                rel = _passage_identity_relation(claim_text, passages[matched_confirm_idx], p)
                if rel not in ("match", "amount_conflict"):
                    continue
            return {
                "kind": KIND_CONTRADICTORY_EVIDENCE,
                "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                "claim_cue": warning_res["claim_cue"],
                "passage_cue": rev_cue,
                "warning_passage_index": warning_idx,
                "confirming_passage_index": matched_confirm_idx,
                "contradicting_passage_index": r_idx,
            }
        return {
            "kind": None,
            "resolution": RESOLUTION_CONFIRMED_ACROSS_PASSAGES,
            "claim_cue": warning_res["claim_cue"],
            "passage_cue": warning_res["passage_cue"],
            "warning_passage_index": warning_idx,
            "confirming_passage_index": matched_confirm_idx,
            "contradicting_passage_index": None,
        }

    # Even without a qualifying confirmation, preserve explicit reversal/contradiction on the same identity.
    for r_idx, p in enumerate(passages):
        if r_idx == warning_idx:
            continue
        rev_cue = _find_contradiction_in_passage(family=family, text=p, reversal_re=reversal_re)
        if rev_cue is None:
            continue
        rel = _passage_identity_relation(claim_text, anchor_text, p)
        if rel in ("match", "amount_conflict"):
            return {
                "kind": KIND_CONTRADICTORY_EVIDENCE,
                "resolution": RESOLUTION_CONTRADICTORY_EVIDENCE,
                "claim_cue": warning_res["claim_cue"],
                "passage_cue": rev_cue,
                "warning_passage_index": warning_idx,
                "confirming_passage_index": None,
                "contradicting_passage_index": r_idx,
            }

    return {
        "kind": warning_res["kind"],
        "resolution": RESOLUTION_WARNING,
        "claim_cue": warning_res["claim_cue"],
        "passage_cue": warning_res["passage_cue"],
        "warning_passage_index": warning_idx,
        "confirming_passage_index": None,
        "contradicting_passage_index": None,
    }


def reconcile_evidence_status_passages(
    claim: str,
    passages: Sequence[str],
) -> dict[str, Any]:
    """Reconcile evidence-status guards across multiple source passages for a single claim.

    Priority: contradictory_evidence > warning > confirmed_across_passages > no_guard.
    """
    claim_text = claim.strip()
    cleaned = [str(p).strip() for p in passages if str(p).strip()]
    if not claim_text or not cleaned:
        return {
            "kind": None,
            "resolution": RESOLUTION_NO_GUARD,
            "claim_cue": None,
            "passage_cue": None,
            "warning_passage_index": None,
            "confirming_passage_index": None,
            "contradicting_passage_index": None,
        }
    results = [
        _reconcile_family(family="invoice", claim_text=claim_text, passages=cleaned),
        _reconcile_family(family="expert", claim_text=claim_text, passages=cleaned),
    ]
    for priority in (
        RESOLUTION_CONTRADICTORY_EVIDENCE,
        RESOLUTION_WARNING,
        RESOLUTION_CONFIRMED_ACROSS_PASSAGES,
    ):
        for res in results:
            if res["resolution"] == priority:
                return res
    return {
        "kind": None,
        "resolution": RESOLUTION_NO_GUARD,
        "claim_cue": None,
        "passage_cue": None,
        "warning_passage_index": None,
        "confirming_passage_index": None,
        "contradicting_passage_index": None,
    }
