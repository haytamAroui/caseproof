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
from decimal import Decimal, InvalidOperation

KIND_INVOICE_ISSUED_NOT_PAID = "invoice_issued_not_paid"
KIND_PRELIMINARY_EXPERT_NOT_DEFINITIVE = "preliminary_expert_not_definitive"
RULES = "evidence-status-guard-v1"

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
    "heeft besloten",
    "definitief vastgesteld",
    "uitsluitende aansprakelijkheid",
    "exclusieve aansprakelijkheid",
    "aansprakelijkheid vastgesteld",
    "fout vastgesteld",
    "oorzaak vastgesteld",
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
    r"(?<!\w)(?:facture|factuur|rapport|dossier|pi[èe]ce|stuk|lot|verslag)\s+"
    r"(?:n[°o]\.?|nr\.?|num[ée]ro|#)?\s*([A-Z]{0,4}\d{1,6}(?:[-/]\d{1,6})?)(?!\w)",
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
    # Abstain when the excerpt also confirms payment or receipt (after scrubbing negated/unpaid phrases).
    scrubbed_excerpt = _UNPAID_PHRASE_SCRUB.sub(" ", excerpt_text)
    if _PAYMENT_CONFIRMED.search(scrubbed_excerpt):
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
    # Abstain when excerpt also states a final/definitive report (subsequent confirmation).
    scrubbed_excerpt = _NON_FINAL_SCRUB.sub(" ", excerpt_text)
    if _EXPERT_FINAL_REPORT.search(scrubbed_excerpt):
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
