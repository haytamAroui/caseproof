"""Pure deterministic cross-exhibit chronological reconciliation (PR #290).

Reconciles authorized exhibit passages across distinct exhibits using:
- transaction/invoice/transfer/dossier/report/contract identifiers (incl. Belgian OGM)
- exact Decimal monetary amounts and ISO currency codes
- normalized calendar dates and event chronology
- canonicalized legal-entity/role party names

Strictly advisory: never mutates findings, never clears deterministic failures,
never overrides human review, and keeps `human_review_required: True` on every
cluster (including `corroborated_across_exhibits`). No FastAPI, ORM, or LLM imports.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

CROSS_EXHIBIT_SCHEMA = "caseproof-cross-exhibit-reconciliation-v1"
CROSS_EXHIBIT_RULES = "cross-exhibit-reconciliation-v1"
MAX_CROSS_EXHIBIT_SOURCES = 50
MAX_CROSS_EXHIBIT_PAGES = 1000
MAX_CROSS_EXHIBIT_CHARS_PER_PAGE = 8000
MAX_CROSS_EXHIBIT_EVENTS = 500
MAX_CROSS_EXHIBIT_CLUSTERS = 100
MAX_EXCERPT_CHARS = 320

TextOrigin = Literal["pdf_text_layer", "reliable_ocr_scan"]
EventFamily = Literal["payment", "expert", "contract"]
Resolution = Literal[
    "contradictory_evidence",
    "unresolved_warning",
    "corroborated_across_exhibits",
]
ChronologyStatus = Literal["dated_sequence", "partial_dates", "undated_order_uncertain"]


@dataclass(frozen=True)
class AuthorizedExhibitPage:
    exhibit_label: str
    source_id: str
    version_id: str
    source_sha256: str
    pdf_page: int
    text: str
    text_origin: TextOrigin


@dataclass(frozen=True)
class _Amount:
    value: Decimal
    currency: str

    def to_dict(self) -> dict[str, str]:
        return {"value": f"{self.value:.2f}", "currency": self.currency}


@dataclass(frozen=True)
class _ExtractedEvent:
    family: EventFamily
    role: str
    exhibit_label: str
    source_id: str
    version_id: str
    source_sha256: str
    pdf_page: int
    start: int
    end: int
    excerpt: str
    event_date: date | None
    amounts: tuple[_Amount, ...]
    transaction_ids: frozenset[str]
    parties: frozenset[str]
    text_origin: TextOrigin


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
_DATE_DMY_NUM = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")
_DATE_DMY_WORD = re.compile(
    r"(?<!\d)(\d{1,2})(?:er|e|st|nd|rd|th)?\s+("
    + "|".join(re.escape(m) for m in _MONTHS)
    + r")\.?\s+(\d{4})(?!\d)",
    re.IGNORECASE,
)

# Belgian structured communication (OGM/VCS): +++NNN/NNNN/NNNNN+++
_OGM_RE = re.compile(r"\+{2,3}\s*(\d{3})[\s/\-]?(\d{4})[\s/\-]?(\d{5})\s*\+{2,3}")

# Transaction / document identifiers (excludes bare exhibit labels such as "Pièce 4" / "Stuk 4").
_TX_ID_RE = re.compile(
    r"(?<!\w)(?:facture|factuur|invoice|virement|overschrijving|transfer|sepa|"
    r"r[ée]f(?:[ée]rence|\.)?|referentie|dossier|rapport|verslag|expertise|"
    r"contrat|overeenkomst|avenant|bijvoegsel|contract)"
    r"\s+(?:(?:n[°o]\.?|nr\.?|no\.?|num[ée]ro|#)\s*)?"
    r"([A-Z]{1,6}[-/]?\d[A-Z0-9/\-]{0,14}|\d[A-Z0-9/\-]{0,14})(?![A-Z0-9])",
    re.IGNORECASE,
)
_BARE_NO_ID_RE = re.compile(
    r"(?<!\w)(?:n[°o]\.?|nr\.?|no\.?|#)\s*([A-Z]{1,6}[-/]?\d{1,6}(?:[-/]\d{1,6})*|\d{2,6}[-/]\d{1,6})(?![A-Z0-9])",
    re.IGNORECASE,
)

_NUM_BODY = r"\d{1,3}(?:[.\s\u00a0,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_AMOUNT_PREFIX_RE = re.compile(
    rf"(?<!\w)(EUR|€|USD|\$|GBP|£)\s*({_NUM_BODY})(?!\w)",
    re.IGNORECASE,
)
_AMOUNT_SUFFIX_RE = re.compile(
    rf"(?<!\w)({_NUM_BODY})\s*(EUR|€|euros?|USD|\$|GBP|£)(?!\w)",
    re.IGNORECASE,
)

_LEGAL_ENTITY_RE = re.compile(
    r"\b([A-ZÀ-ÖØ-Þ][A-Za-zÀ-öø-ÿ0-9&'’\-]*(?:\s+(?:[A-ZÀ-ÖØ-Þ][A-Za-zÀ-öø-ÿ0-9&'’\-]*|de|du|des|van|der|den|het|en|et)){0,3})"
    r"\s+(?:SA|SRL|SPRL|BV|NV|ASBL|VZW|SC|CV|BVBA)\b"
)
_PARTY_ROLE_RE = re.compile(
    r"(?<!\w)(?:donneur\s+d['’]ordre|b[ée]n[ée]ficiaire|d[ée]biteur|cr[ée]ancier|"
    r"opdrachtgever|begunstigde|schuldenaar|schuldeiser|client|klant|"
    r"fournisseur|leverancier)\s*[:=\-]\s*([A-Za-zÀ-öø-ÿ0-9&'’.\- ]{2,60}?)(?=[,;.\n]|$)",
    re.IGNORECASE,
)
_BETWEEN_PARTIES_RE = re.compile(
    r"(?<!\w)(?:entre|tussen|between)\s+"
    r"([A-Za-zÀ-öø-ÿ0-9&'’.\- ]{2,40}?)\s+(?:et|en|and)\s+"
    r"([A-Za-zÀ-öø-ÿ0-9&'’.\- ]{2,40}?)(?=[,;.:(\n]|$)",
    re.IGNORECASE,
)
_PARTY_STOPWORDS = frozenset({
    "sa", "srl", "sprl", "bv", "nv", "asbl", "vzw", "sc", "cv", "bvba",
    "de", "du", "des", "la", "le", "les", "van", "der", "den", "het", "en", "et", "and",
    "societe", "société", "entreprise", "onderneming", "the",
})

# Shared PR #278 safety guards: negated / future / conditional / non-final / unpaid scrubs.
_FUTURE_OR_CONDITIONAL_RE = re.compile(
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

# Payment family regexes.
_INVOICE_ANCHOR_RE = re.compile(r"(?<!\w)(?:factures?|factu(?:ur|ren)|invoices?)(?!\w)", re.IGNORECASE)
_INVOICE_ISSUED_RE = re.compile(
    r"(?<!\w)(?:[ée]mise?s?|[ée]tablie?s?|envoy[ée]e?s?|adress[ée]e?s?|[àa]\s+payer|"
    r"payable|reste\s+[àa]\s+payer|impay[ée]e?s?|non\s+pay[ée]e?s?|"
    r"uitgereikt|opgesteld|verzonden|verstuurd|betaalbaar|te\s+betalen|nog\s+te\s+betalen|"
    r"onbetaalde?|niet\s+betaald|issued|unpaid)(?!\w)",
    re.IGNORECASE,
)
_PAYMENT_NEGATED_RE = re.compile(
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
_NEGATED_REVERSAL_SCRUB_RE = re.compile(
    r"(?<!\w)(?:sans\s+contestation|non\s+(?:contest[ée]e?s?|rejet[ée]e?s?|annul[ée]e?s?|r[ée]voqu[ée]e?s?|contredit(?:e)?s?|rembours[ée]e?s?|contrepass[ée]e?s?)|"
    r"pas\s+(?:contest[ée]e?s?|rejet[ée]e?s?|annul[ée]e?s?|rembours[ée]e?s?)|"
    r"zonder\s+betwisting|niet\s+(?:betwist(?:e)?|geweigerd(?:e)?|geannuleerd(?:e)?|weerlegd(?:e)?|vernietigd(?:e)?|teruggeboekt|terugbetaald)|"
    r"nooit\s+betwist|geen\s+betwisting|"
    r"not\s+(?:reversed|rejected|refunded|cancelled|canceled|disputed))(?!\w)",
    re.IGNORECASE,
)
_PAYMENT_REVERSED_RE = re.compile(
    r"(?<!\w)(?:virement\s+rejet[ée]|rejet\s+de\s+pr[ée]l[èe]vement|rejet[ée]e?s?|"
    r"paiement\s+annul[ée]|virement\s+annul[ée]|annul[ée]e?s?|"
    r"rembours[ée]e?s?|contrepass[ée]e?s?|contrepassation|"
    r"r[ée]trofactur[ée]e?s?|chargeback|extourn[ée]e?s?|"
    r"sans\s+provision|provision\s+insuffisante|impay[ée]\s+constat[ée]|"
    r"demeure\s+impay[ée]e?|reste\s+impay[ée]e?|retourn[ée]e?s?\s+(?:par\s+la\s+banque|impay[ée])|"
    r"teruggeboekt|terugboeking|stornering|gestorneerd|"
    r"geweigerd(?:e)?|geannuleerd(?:e)?|terugbetaald(?:e)?|terugbetaling|"
    r"onvoldoende\s+dekking|blijft\s+onbetaald|onbetaald\s+gebleven|"
    r"reversed|reversal|refunded|bounced|rejected|charged\s+back)(?!\w)",
    re.IGNORECASE,
)
_PARTIAL_PAYMENT_RE = re.compile(
    r"(?<!\w)(?:acomptes?|paiements?\s+partiels?|r[èe]glements?\s+partiels?|"
    r"partiellement|en\s+partie|partiel(?:le)?s?|tranches?|"
    r"voorschot(?:ten)?|gedeeltelijk(?:e)?|deelbetaling(?:en)?|ten\s+dele|schijf|"
    r"partial(?:ly)?\s+pay(?:ment|ed|ing)|installment|deposit)(?!\w)",
    re.IGNORECASE,
)
_UNPAID_SCRUB_RE = re.compile(
    r"(?<!\w)(?:non\s+(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|sold[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"pas\s+(?:encore\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|"
    r"impay[ée]e?s?|reste\s+[àa]\s+payer|[àa]\s+payer|payable|"
    r"nog\s+niet\s+(?:betaald|voldaan|vereffend|ontvangen)|"
    r"niet\s+(?:betaald|voldaan|vereffend|ontvangen)|"
    r"onbetaald(?:e)?|nog\s+te\s+betalen|te\s+betalen|betaalbaar|"
    r"unpaid|not\s+(?:yet\s+)?paid)(?!\w)",
    re.IGNORECASE,
)
_PAYMENT_CONFIRMED_RE = re.compile(
    r"(?<!\w)(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|sold[ée]e?s?|encaiss[ée]e?s?|"
    r"virement\s+(?:re[çc]u|effectu[ée]|ex[ée]cut[ée]|confirm[ée])|"
    r"paiement\s+(?:re[çc]u|effectu[ée]|ex[ée]cut[ée]|confirm[ée])|"
    r"attestation\s+de\s+paiement|preuve\s+de\s+paiement|re[çc]ue?\s+(?:le|en\s+date)|"
    r"betaald(?:e)?|voldaan|vereffend|"
    r"betaling\s+(?:ontvangen|uitgevoerd|bevestigd)|"
    r"overschrijving\s+(?:ontvangen|uitgevoerd|bevestigd)|"
    r"betalingsbewijs|reeds\s+betaald|ontvangen\s+op|"
    r"payment\s+(?:received|completed|confirmed)|transfer\s+(?:received|completed|executed)|paid|settled)(?!\w)",
    re.IGNORECASE,
)

# Expert family regexes.
_EXPERT_CONTEXT_RE = re.compile(
    r"(?<!\w)(?:experts?|expertises?|deskundigen?(?:verslag|onderzoek)?|gerechtsdeskundigen?|"
    r"rapport\s+(?:d['’]expertise|pr[ée]liminaire|d[ée]finitif)|"
    r"voorlopig\s+verslag|definitief\s+verslag|eindverslag|expert\s+report)(?!\w)",
    re.IGNORECASE,
)
_EXPERT_PRELIMINARY_RE = re.compile(
    r"(?<!\w)(?:pr[ée]liminaire|provisoire|demeure\s+[àa]\s+d[ée]terminer|reste\s+[àa]\s+d[ée]terminer|"
    r"essais\s+compl[ée]mentaires|examens\s+compl[ée]mentaires|investigations\s+compl[ée]mentaires|"
    r"analyses\s+compl[ée]mentaires|non\s+d[ée]finitif(?:ve)?|en\s+attente\s+des\s+r[ée]sultats|"
    r"voorlopig(?:e)?|kan\s+pas|nog\s+te\s+bepalen|blijft\s+te\s+bepalen|"
    r"bijkomend(?:e)?\s+(?:onderzoek|testen|labotests)|aanvullend\s+onderzoek|"
    r"niet\s+definitief(?:ve)?|verdere\s+analyse|"
    r"preliminary|provisional|remains\s+to\s+be\s+determined)(?!\w)",
    re.IGNORECASE,
)
_NON_FINAL_SCRUB_RE = re.compile(
    r"(?<!\w)(?:non\s+d[ée]finitif(?:ve)?|pas\s+(?:encore\s+)?d[ée]finitif(?:ve)?|"
    r"avant\s+(?:d[ée]p[ôo]t\s+du\s+)?rapport\s+d[ée]finitif|"
    r"niet\s+definitief(?:ve)?|nog\s+niet\s+definitief(?:ve)?|"
    r"voor(?:afgaand\s+aan)?\s+het\s+eindverslag|not\s+(?:yet\s+)?final)(?!\w)",
    re.IGNORECASE,
)
_EXPERT_FINAL_RE = re.compile(
    r"(?<!\w)(?:rapport\s+d[ée]finitif|conclusions\s+d[ée]finitives|"
    r"conclu\s+d[ée]finitivement|d[ée]finitivement\s+[ée]tabli|"
    r"eindverslag|definitief\s+verslag|definitieve\s+conclusie|definitief\s+vastgesteld|"
    r"final\s+report)(?!\w)",
    re.IGNORECASE,
)
_EXPERT_NEGATIVE_RE = re.compile(
    r"(?<!\w)(?:aucune\s+(?:responsabilit[ée]|faute|cause|preuve|lien\s+causal)|"
    r"ne\s+peut\s+(?:[êe]tre\s+[ée]tabli(?:e)?|conclure)|"
    r"ne\s+retient\s+(?:aucune|pas\s+de)\s+(?:responsabilit[ée]|faute|cause)|"
    r"exclut\s+(?:toute\s+)?(?:responsabilit[ée]|faute|cause)|"
    r"non\s+[ée]tabli(?:e)?|impossible\s+(?:de\s+d[ée]terminer|d['’][ée]tablir)|"
    r"geen\s+(?:enkele\s+)?(?:aansprakelijkheid|fout|oorzaak|bewijs|causaal\s+verband)|"
    r"niet\s+(?:kan|kunnen)\s+worden\s+vastgesteld|kan\s+niet\s+worden\s+vastgesteld|"
    r"sluit\s+(?:elke\s+|iedere\s+)?(?:aansprakelijkheid|fout)\s+uit|"
    r"niet\s+vastgesteld|onmogelijk\s+(?:om\s+)?vast\s+te\s+stellen|"
    r"no\s+(?:liability|fault|cause)|cannot\s+be\s+established|inconclusive)(?!\w)",
    re.IGNORECASE,
)
_EXPERT_AFFIRMATIVE_RE = re.compile(
    r"(?<!\w)(?:conclut|a\s+conclu|concluant|[ée]tablit|[ée]tabli(?:e)?|retient|confirme|impute|attribue|d[ée]montre|"
    r"vastgesteld|vaststelt|stelt\s+vast|besluit|besloot|heeft\s+besloten|bevestigt|bevestigd|concludeert|aangetoond|"
    r"concludes?|established|establishes|confirmed|confirms?|finds?|found)(?!\w)",
    re.IGNORECASE,
)
_EXPERT_CONTRADICTED_RE = re.compile(
    r"(?<!\w)(?:contredit(?:e)?|r[ée]voqu[ée]e?s?|annul[ée]e?s?|[ée]cart[ée]e?s?|"
    r"responsabilit[ée]\s+partag[ée]e|nouvelle\s+expertise|contre[- ]expertise|"
    r"tegenspreekt|weerlegd(?:e)?|vernietigd(?:e)?|terzijde\s+geschoven|"
    r"gedeelde\s+aansprakelijkheid|tegenexpertise|nieuwe\s+deskundige|"
    r"contradicted|annulled|counter[- ]expertise)(?!\w)",
    re.IGNORECASE,
)

# Contract family regexes.
_CONTRACT_CONTEXT_RE = re.compile(
    r"(?<!\w)(?:contrats?|avenants?|conventions?|accords?|bails?|baux|"
    r"overeenkomst(?:en)?|bijvoegsel(?:s)?|huurovereenkomst|akkoord|contracts?|agreements?|addend(?:um|a))(?!\w)",
    re.IGNORECASE,
)
_CONTRACT_DISPUTED_RE = re.compile(
    r"(?<!\w)(?:r[ée]voqu[ée]e?s?|r[ée]sili[ée]e?s?|annul[ée]e?s?|caduc|caduque|nul(?:le)?|"
    r"herroepen|ontbonden|vernietigd(?:e)?|opgezegd(?:e)?|nietig|"
    r"terminated|rescinded|revoked|annulled|void)(?!\w)",
    re.IGNORECASE,
)
_NEGATED_SIGNATURE = re.compile(
    r"\b(?:(?:pas|jamais|non|aucunement|nullement|sans)\s+(?:encore\s+)?(?:été\s+)?"
    r"(?:sign[ée]e?s?|conclu[es]*|ratifi[ée]e?s?)|"
    r"niet\s+(?:meer\s+)?(?:ondertekend[e]?|gesloten|bekrachtigd)|"
    r"(?:not|never)\s+(?:yet\s+)?(?:been\s+)?(?:signed|executed))\b",
    re.IGNORECASE,
)
_CONTRACT_UNSIGNED_RE = re.compile(
    r"(?<!\w)(?:envoy[ée]e?\s+pour\s+signature|pour\s+signature|non\s+sign[ée]e?|"
    r"projet\s+d['’](?:avenant|accord|contrat)|"
    r"ter\s+ondertekening|niet\s+ondertekend|ontwerp(?:overeenkomst|bijvoegsel)?|"
    r"sent\s+for\s+signature|unsigned|draft\s+only)(?!\w)",
    re.IGNORECASE,
)
_RESERVATION_RE = re.compile(
    r"(?<!\w)(?:sous\s+r[ée]serve(?:\s+de|\s+que)?|sauf\s+accord|"
    r"onder\s+voorbehoud(?:\s+van|\s+dat)?|behoudens|subject\s+to)(?!\w)",
    re.IGNORECASE,
)
_CONTRACT_SIGNED_RE = re.compile(
    r"(?<!\w)(?:sign[ée]e?s?|conclu(?:e|s)?|ratifi[ée]e?s?|"
    r"ondertekend(?:e)?|gesloten|bekrachtigd|signed|executed)(?!\w)",
    re.IGNORECASE,
)

_SEGMENT_SPLIT_RE = re.compile(r"[^\r\n]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ0-9«\"'])")
_ABBREV_END_RE = re.compile(
    r"(?<!\w)(?:r[ée]f|nr|no|art|al|cf|etc|p|pp|m|mme|me|dr|vol|ch|chap|sect|par|fig|bijl|t\.a\.v|i\.v\.m|m\.b\.t)\.$",
    re.IGNORECASE,
)


def _currency_code(raw: str) -> str:
    low = raw.casefold()
    if low in ("€", "eur", "euro", "euros"):
        return "EUR"
    if low in ("$", "usd"):
        return "USD"
    if low in ("£", "gbp"):
        return "GBP"
    return raw.upper()


def _parse_decimal(raw: str) -> Decimal | None:
    cleaned = raw.replace("\u00a0", "").replace(" ", "")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            norm = cleaned.replace(".", "").replace(",", ".")
        else:
            norm = cleaned.replace(",", "")
    elif "," in cleaned:
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", cleaned):
            norm = cleaned.replace(",", "")
        else:
            norm = cleaned.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", cleaned):
        norm = cleaned.replace(".", "")
    else:
        norm = cleaned
    try:
        val = Decimal(norm).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return val if val > Decimal("0.00") else None


def _extract_amounts(text: str) -> tuple[_Amount, ...]:
    found: dict[tuple[Decimal, str], _Amount] = {}
    for m in _AMOUNT_PREFIX_RE.finditer(text):
        dec = _parse_decimal(m.group(2))
        if dec is not None:
            cur = _currency_code(m.group(1))
            found[(dec, cur)] = _Amount(value=dec, currency=cur)
    for m in _AMOUNT_SUFFIX_RE.finditer(text):
        dec = _parse_decimal(m.group(1))
        if dec is not None:
            cur = _currency_code(m.group(2))
            found[(dec, cur)] = _Amount(value=dec, currency=cur)
    return tuple(found[k] for k in sorted(found))


def _extract_transaction_ids(text: str) -> frozenset[str]:
    ids: set[str] = set()
    for m in _OGM_RE.finditer(text):
        ids.add(f"OGM:{m.group(1)}{m.group(2)}{m.group(3)}")
    for m in _TX_ID_RE.finditer(text):
        token = m.group(1).strip("-/.").upper()
        if any(ch.isdigit() for ch in token):
            ids.add(token)
    for m in _BARE_NO_ID_RE.finditer(text):
        token = m.group(1).strip("-/.").upper()
        if any(ch.isdigit() for ch in token):
            ids.add(token)
    return frozenset(ids)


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


def _canonical_party(raw: str) -> str | None:
    tokens = [
        tok
        for tok in re.findall(r"[a-zà-öø-ÿ0-9]+", raw.casefold())
        if tok not in _PARTY_STOPWORDS and not tok.isdigit()
    ]
    if not tokens:
        return None
    joined = " ".join(tokens)
    return joined if len(joined) >= 2 else None


def _extract_parties(text: str) -> frozenset[str]:
    out: set[str] = set()
    for m in _LEGAL_ENTITY_RE.finditer(text):
        canon = _canonical_party(m.group(1))
        if canon:
            out.add(canon)
    for m in _PARTY_ROLE_RE.finditer(text):
        canon = _canonical_party(m.group(1))
        if canon:
            out.add(canon)
    for m in _BETWEEN_PARTIES_RE.finditer(text):
        for grp in (m.group(1), m.group(2)):
            canon = _canonical_party(grp)
            if canon:
                out.add(canon)
    return frozenset(out)


def _classify_segments(text: str) -> list[tuple[EventFamily, str]]:
    """Classify a single bounded sentence into zero or more (family, role) events."""
    events: list[tuple[EventFamily, str]] = []
    scrubbed_rev = _NEGATED_REVERSAL_SCRUB_RE.sub(" ", text)
    is_future = _FUTURE_OR_CONDITIONAL_RE.search(text) is not None

    # 1. Payment family (reversed / denied take precedence over confirmed / issued).
    if _PAYMENT_REVERSED_RE.search(scrubbed_rev):
        events.append(("payment", "payment_reversed"))
    elif _PAYMENT_NEGATED_RE.search(text):
        events.append(("payment", "payment_denied"))
    elif _PARTIAL_PAYMENT_RE.search(text) and not is_future:
        if _PAYMENT_CONFIRMED_RE.search(_UNPAID_SCRUB_RE.sub(" ", text)):
            events.append(("payment", "partial_payment"))
        elif _INVOICE_ANCHOR_RE.search(text) and _INVOICE_ISSUED_RE.search(text):
            events.append(("payment", "invoice_issued"))
        else:
            events.append(("payment", "partial_payment"))
    else:
        unpaid_scrubbed = _UNPAID_SCRUB_RE.sub(" ", text)
        has_confirmed = _PAYMENT_CONFIRMED_RE.search(unpaid_scrubbed) is not None and not is_future
        has_invoice = _INVOICE_ANCHOR_RE.search(text) is not None
        has_issued = _INVOICE_ISSUED_RE.search(text) is not None
        if has_invoice and has_issued and not has_confirmed:
            events.append(("payment", "invoice_issued"))
        elif has_confirmed and (
            has_invoice
            or re.search(
                r"(?<!\w)(?:virement|paiement|transfer|payment|overschrijving|betaling|r[èe]glement|sold[ée]|acquitt[ée]|vereffend|voldaan|betaald)(?!\w)",
                unpaid_scrubbed,
                re.IGNORECASE,
            )
            is not None
        ):
            events.append(("payment", "payment_confirmed"))

    # 2. Expert family.
    if _EXPERT_CONTEXT_RE.search(text):
        final_scrubbed = _NON_FINAL_SCRUB_RE.sub(" ", text)
        has_final = _EXPERT_FINAL_RE.search(final_scrubbed) is not None
        has_neg = _EXPERT_NEGATIVE_RE.search(text) is not None
        has_contra = _EXPERT_CONTRADICTED_RE.search(scrubbed_rev) is not None
        has_prelim = _EXPERT_PRELIMINARY_RE.search(text) is not None
        has_aff = _EXPERT_AFFIRMATIVE_RE.search(text) is not None
        if has_contra or (has_final and has_neg and not is_future):
            events.append(("expert", "expert_contradicted"))
        elif has_final and has_aff and not is_future and not has_prelim:
            events.append(("expert", "expert_definitive"))
        elif has_prelim:
            events.append(("expert", "expert_preliminary"))

    # 3. Contract family.
    if _CONTRACT_CONTEXT_RE.search(text):
        has_disputed = _CONTRACT_DISPUTED_RE.search(scrubbed_rev) is not None
        has_unsigned = bool(_CONTRACT_UNSIGNED_RE.search(text) or _NEGATED_SIGNATURE.search(text))
        has_reservation = _RESERVATION_RE.search(text) is not None
        has_signed = _CONTRACT_SIGNED_RE.search(text) is not None and not is_future
        if has_disputed:
            events.append(("contract", "contract_disputed"))
        elif has_unsigned:
            events.append(("contract", "contract_unsigned"))
        elif has_reservation and (has_signed or _CONTRACT_CONTEXT_RE.search(text)):
            events.append(("contract", "reservation"))
        elif has_signed:
            events.append(("contract", "contract_signed"))

    return events


def _iter_sentences_with_offsets(text: str) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for line_match in _SEGMENT_SPLIT_RE.finditer(text):
        line = line_match.group()
        if not line.strip():
            continue
        base = line_match.start()
        cursor = 0
        for split_match in _SENTENCE_SPLIT_RE.finditer(line):
            if _ABBREV_END_RE.search(line[cursor : split_match.start()]):
                continue
            seg = line[cursor : split_match.start()]
            if seg.strip():
                ltrim = len(seg) - len(seg.lstrip())
                rtrim = len(seg) - len(seg.rstrip())
                out.append((base + cursor + ltrim, base + split_match.start() - rtrim, seg.strip()))
            cursor = split_match.end()
        tail = line[cursor:]
        if tail.strip():
            ltrim = len(tail) - len(tail.lstrip())
            rtrim = len(tail) - len(tail.rstrip())
            out.append((base + cursor + ltrim, base + len(line) - rtrim, tail.strip()))
    return out


def _events_compatible(a: _ExtractedEvent, b: _ExtractedEvent) -> bool:
    if a.family != b.family:
        return False
    if a.transaction_ids and b.transaction_ids and a.transaction_ids.isdisjoint(b.transaction_ids):
        return False
    currencies_a = {amt.currency for amt in a.amounts}
    currencies_b = {amt.currency for amt in b.amounts}
    if currencies_a and currencies_b and currencies_a.isdisjoint(currencies_b):
        return False
    if a.parties and b.parties and a.parties.isdisjoint(b.parties):
        return False
    return True


def _events_linkable(a: _ExtractedEvent, b: _ExtractedEvent) -> bool:
    if not _events_compatible(a, b):
        return False
    if a.transaction_ids and b.transaction_ids and (a.transaction_ids & b.transaction_ids):
        return True
    if a.family == "payment":
        if a.amounts and b.amounts:
            amt_a = {(x.value, x.currency) for x in a.amounts}
            amt_b = {(x.value, x.currency) for x in b.amounts}
            if amt_a & amt_b:
                return True
        return False
    # Expert or contract families link by shared party when neither has conflicting IDs.
    return bool(a.parties and b.parties and (a.parties & b.parties))


def _clusters_compatible(left: list[_ExtractedEvent], right: list[_ExtractedEvent]) -> bool:
    return all(_events_compatible(a, b) for a in left for b in right)


def _exhibit_identity(ev: _ExtractedEvent) -> str:
    return f"{ev.exhibit_label}|{ev.version_id}"


def _evaluate_cluster(events: list[_ExtractedEvent]) -> tuple[Resolution, list[str], ChronologyStatus] | None:
    exhibit_keys = {_exhibit_identity(e) for e in events}
    if len(exhibit_keys) < 2:
        return None
    distinct_versions = {e.version_id for e in events}
    distinct_labels = {e.exhibit_label for e in events}
    if len(distinct_versions) < 2 and len(distinct_labels) < 2:
        return None

    ordered = sorted(
        events,
        key=lambda e: (e.event_date is None, e.event_date or date.max, e.exhibit_label, e.version_id, e.pdf_page, e.start),
    )
    dated_count = sum(e.event_date is not None for e in ordered)
    if dated_count == len(ordered):
        chronology: ChronologyStatus = "dated_sequence"
    elif dated_count > 0:
        chronology = "partial_dates"
    else:
        chronology = "undated_order_uncertain"

    family = ordered[0].family
    roles = {e.role for e in ordered}
    reasons: list[str] = []
    warnings: list[str] = []

    if family == "payment":
        if "payment_reversed" in roles:
            reasons.append("payment_reversed")
        if "payment_denied" in roles:
            reasons.append("payment_denied")
        all_amounts = {(a.value, a.currency) for e in ordered for a in e.amounts}
        if len(all_amounts) > 1 and "partial_payment" not in roles:
            # Same transaction ID carrying different full Decimal amounts.
            currencies = {cur for _, cur in all_amounts}
            if len(currencies) == 1:
                reasons.append("amount_conflict")
        if "partial_payment" in roles and "payment_confirmed" in roles:
            reasons.append("partial_vs_full_payment")
        inv_dates = [e.event_date for e in ordered if e.role == "invoice_issued" and e.event_date is not None]
        pay_dates = [e.event_date for e in ordered if e.role == "payment_confirmed" and e.event_date is not None]
        if inv_dates and pay_dates and min(pay_dates) < min(inv_dates):
            reasons.append("chronology_conflict")
        if reasons:
            return "contradictory_evidence", sorted(set(reasons)), chronology
        if "partial_payment" in roles:
            warnings.append("partial_payment_only")
            return "unresolved_warning", warnings, chronology
        if "invoice_issued" in roles and "payment_confirmed" in roles:
            return "corroborated_across_exhibits", ["corroborated_payment_sequence"], chronology
        return None

    if family == "expert":
        if "expert_contradicted" in roles:
            reasons.append("expert_contradicted")
        prelim_dates = [e.event_date for e in ordered if e.role == "expert_preliminary" and e.event_date is not None]
        final_dates = [e.event_date for e in ordered if e.role == "expert_definitive" and e.event_date is not None]
        if prelim_dates and final_dates and max(prelim_dates) > min(final_dates):
            reasons.append("chronology_conflict")
        if reasons:
            return "contradictory_evidence", sorted(set(reasons)), chronology
        if "expert_preliminary" in roles and "expert_definitive" in roles:
            return "corroborated_across_exhibits", ["corroborated_expert_sequence"], chronology
        return None

    # Contract family.
    if "contract_disputed" in roles:
        reasons.append("contract_disputed")
    unsigned_dates = [e.event_date for e in ordered if e.role == "contract_unsigned" and e.event_date is not None]
    signed_dates = [e.event_date for e in ordered if e.role == "contract_signed" and e.event_date is not None]
    if unsigned_dates and signed_dates and max(unsigned_dates) > min(signed_dates):
        reasons.append("chronology_conflict")
    if reasons:
        return "contradictory_evidence", sorted(set(reasons)), chronology
    if "reservation" in roles:
        warnings.append("contract_reservation_present")
        return "unresolved_warning", warnings, chronology
    if "contract_unsigned" in roles and "contract_signed" in roles:
        return "corroborated_across_exhibits", ["corroborated_contract_sequence"], chronology
    return None


def _clip_excerpt(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= MAX_EXCERPT_CHARS:
        return collapsed
    return collapsed[: MAX_EXCERPT_CHARS - 1] + "…"


def _cluster_id(family: str, ordered: list[_ExtractedEvent]) -> str:
    key_parts = [
        family,
        "|".join(f"{e.version_id}:{e.pdf_page}:{e.start}:{e.end}:{e.role}" for e in ordered),
    ]
    digest = hashlib.sha256("\n".join(key_parts).encode("utf-8")).hexdigest()[:16]
    return f"xrec-{digest}"


def build_cross_exhibit_reconciliation(
    pages: Sequence[AuthorizedExhibitPage],
    *,
    excluded_sources: Sequence[Mapping[str, Any]] = (),
    findings: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build deterministic cross-exhibit reconciliation across authorized exhibit pages."""
    bounded_pages = list(pages[:MAX_CROSS_EXHIBIT_PAGES])
    events: list[_ExtractedEvent] = []
    truncated = len(pages) > MAX_CROSS_EXHIBIT_PAGES
    distinct_sources: set[str] = set()

    for page in bounded_pages:
        if len(distinct_sources) >= MAX_CROSS_EXHIBIT_SOURCES and page.version_id not in distinct_sources:
            truncated = True
            continue
        distinct_sources.add(page.version_id)
        bounded_text = page.text[:MAX_CROSS_EXHIBIT_CHARS_PER_PAGE]
        if len(page.text) > MAX_CROSS_EXHIBIT_CHARS_PER_PAGE:
            truncated = True
        for start, end, sentence in _iter_sentences_with_offsets(bounded_text):
            classified = _classify_segments(sentence)
            if not classified:
                continue
            tx_ids = _extract_transaction_ids(sentence)
            amounts = _extract_amounts(sentence)
            parties = _extract_parties(sentence)
            dates = _extract_dates(sentence)
            event_date = max(dates) if dates else None
            for family, role in classified:
                if len(events) >= MAX_CROSS_EXHIBIT_EVENTS:
                    truncated = True
                    break
                events.append(
                    _ExtractedEvent(
                        family=family,
                        role=role,
                        exhibit_label=page.exhibit_label,
                        source_id=page.source_id,
                        version_id=page.version_id,
                        source_sha256=page.source_sha256,
                        pdf_page=page.pdf_page,
                        start=start,
                        end=end,
                        excerpt=_clip_excerpt(sentence),
                        event_date=event_date,
                        amounts=amounts,
                        transaction_ids=tx_ids,
                        parties=parties,
                        text_origin=page.text_origin,
                    )
                )

    # Disjoint-set clustering with pairwise cluster-compatibility guards to avoid bogus chaining.
    parent = list(range(len(events)))
    members: dict[int, list[_ExtractedEvent]] = {i: [ev] for i, ev in enumerate(events)}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(events)):
        for j in range(i + 1, len(events)):
            if not _events_linkable(events[i], events[j]):
                continue
            ri, rj = find(i), find(j)
            if ri == rj:
                continue
            if not _clusters_compatible(members[ri], members[rj]):
                continue
            if ri > rj:
                ri, rj = rj, ri
            parent[rj] = ri
            members[ri].extend(members.pop(rj))

    finding_index: dict[tuple[str, int], list[str]] = {}
    for row in findings:
        ver = row.get("version_id")
        pg = row.get("pdf_page")
        rid = row.get("reference_id")
        if isinstance(ver, str) and isinstance(pg, int) and isinstance(rid, str):
            finding_index.setdefault((ver, pg), []).append(rid)

    clusters: list[dict[str, Any]] = []
    for root in sorted(members):
        cluster_events = members[root]
        evaluated = _evaluate_cluster(cluster_events)
        if evaluated is None:
            continue
        resolution, reason_codes, chronology = evaluated
        ordered = sorted(
            cluster_events,
            key=lambda e: (e.event_date is None, e.event_date or date.max, e.exhibit_label, e.version_id, e.pdf_page, e.start),
        )
        matched_ids = sorted({tid for e in ordered for tid in e.transaction_ids})
        matched_parties = sorted({p for e in ordered for p in e.parties})
        matched_amounts = sorted(
            {(a.value, a.currency) for e in ordered for a in e.amounts},
            key=lambda pair: (pair[1], pair[0]),
        )
        linked_findings = sorted({
            rid
            for e in ordered
            for rid in finding_index.get((e.version_id, e.pdf_page), ())
        })
        clusters.append(
            {
                "cluster_id": _cluster_id(ordered[0].family, ordered),
                "family": ordered[0].family,
                "resolution": resolution,
                "human_review_required": True,
                "chronology_status": chronology,
                "reason_codes": reason_codes,
                "matched_transaction_ids": matched_ids,
                "matched_amounts": [
                    {"value": f"{val:.2f}", "currency": cur} for val, cur in matched_amounts
                ],
                "matched_parties": matched_parties,
                "linked_finding_ids": linked_findings,
                "events": [
                    {
                        "exhibit_label": e.exhibit_label,
                        "source_id": e.source_id,
                        "version_id": e.version_id,
                        "source_sha256": e.source_sha256,
                        "pdf_page": e.pdf_page,
                        "start": e.start,
                        "end": e.end,
                        "excerpt": e.excerpt,
                        "role": e.role,
                        "event_date": e.event_date.isoformat() if e.event_date else None,
                        "amounts": [a.to_dict() for a in e.amounts],
                        "transaction_ids": sorted(e.transaction_ids),
                        "parties": sorted(e.parties),
                        "text_origin": e.text_origin,
                    }
                    for e in ordered
                ],
            }
        )

    severity = {
        "contradictory_evidence": 0,
        "unresolved_warning": 1,
        "corroborated_across_exhibits": 2,
    }
    clusters.sort(key=lambda c: (severity[c["resolution"]], c["cluster_id"]))
    omitted_clusters = max(0, len(clusters) - MAX_CROSS_EXHIBIT_CLUSTERS)
    clusters = clusters[:MAX_CROSS_EXHIBIT_CLUSTERS]

    sanitized_excluded = [
        {
            "version_id": str(item.get("version_id", "")),
            "exhibit_label": str(item.get("exhibit_label", "")),
            "pdf_page": int(item["pdf_page"]) if isinstance(item.get("pdf_page"), int) else None,
            "reason": str(item.get("reason", "excluded")),
        }
        for item in excluded_sources[:MAX_CROSS_EXHIBIT_PAGES]
    ]
    contradictory = sum(c["resolution"] == "contradictory_evidence" for c in clusters)
    warnings = sum(c["resolution"] == "unresolved_warning" for c in clusters)
    corroborated = sum(c["resolution"] == "corroborated_across_exhibits" for c in clusters)

    return {
        "schema": CROSS_EXHIBIT_SCHEMA,
        "rules": CROSS_EXHIBIT_RULES,
        "sources_scanned": len(distinct_sources),
        "pages_scanned": len(bounded_pages),
        "events_extracted": len(events),
        "truncated": truncated,
        "contradictory_clusters": contradictory,
        "warning_clusters": warnings,
        "corroborated_clusters": corroborated,
        "omitted_clusters": omitted_clusters,
        "excluded_sources": sanitized_excluded,
        "clusters": clusters,
    }
