"""Regional collection identity and authority filters. Language and address never resolve jurisdiction."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import MappingProxyType

from application.litigation.legal_source_registry import RegisteredSource, SourceRegistry

COLLECTION = "be.vlaamse-codex.bestuursdecreet.v1"
LEGISLATURE = "be.vlaams-parlement"
JURISDICTIONS = ("be.vlaamse-gemeenschap", "be.vlaams-gewest")
KIND = "decreet"
ACT = "be:vl:decreet:2018-12-07:2018032457"
AMENDMENT = "be:vl:decreet:2021-07-02:2021021275"
ARTICLE = "I.2"
BASE_ID = "be.vl.codex.1030009.nl"
AMEND_ID = "be.vl.codex.1035779.nl"
ERRATUM_NUMAC = "2019040049"

# Coverage metadata is not evidence that any article is applicable or currently in force.
COVERAGE = MappingProxyType({
    COLLECTION: "catalogued_not_enabled",
    "be.federal": "separate_collection",
    "be.wallonie.wallex": "not_reviewed",
    "be.bruxelles-capitale": "not_reviewed",
    "be.bruxelles-cocom": "not_reviewed",
    "be.bruxelles-cocof": "not_reviewed",
    "be.brussel-vgc": "not_reviewed",
    "be.communaute-francaise": "not_reviewed",
    "be.deutschsprachige-gemeinschaft": "not_reviewed",
})


@dataclass(frozen=True)
class CodexSource(RegisteredSource):
    """Reuse the operation-specific federal registry contract, not its federal URL allowlist."""

    def accepts_url(self, url: str) -> bool:
        return url == f"https://codex.vlaanderen.be/PrintDocument.ashx?geannoteerd=false&id={self.document_id}"


def _entry(rid: str, act: str, code: str, title: str) -> CodexSource:
    return CodexSource(rid, act, "titel-I" if rid == BASE_ID else "hoofdstuk-2", "nl", "Vlaamse Codex", "consolidated_text", code, title,
                       f"https://codex.vlaanderen.be/PrintDocument.ashx?geannoteerd=false&id={code}", (),
                       frozenset(), frozenset(), "Unreviewed operation-specific rights; identity only.",
                       date(2026, 12, 23), None)


REGISTRY = SourceRegistry(MappingProxyType({r.resource_id: r for r in (
    _entry(BASE_ID, ACT, "1030009", "Bestuursdecreet"),
    _entry(AMEND_ID, AMENDMENT, "1035779", "Decreet tot wijziging van het Bestuursdecreet van 7 december 2018"),
)}))


@dataclass(frozen=True, slots=True)
class SelectedProvision:
    collection: str
    act: str
    legislature: str
    jurisdictions: tuple[str, ...]
    instrument_type: str
    language: str
    article: str


def diagnose(sel: SelectedProvision) -> str | None:
    if sel.collection != COLLECTION:
        return "collection_outside_coverage"
    if sel.act != ACT or sel.legislature != LEGISLATURE or sel.instrument_type != KIND:
        return "instrument_or_issuer_not_selected"
    if tuple(sorted(sel.jurisdictions)) != tuple(sorted(JURISDICTIONS)):
        return "jurisdiction_selection_mismatch"
    if sel.language != "nl":
        return "language_outside_reviewed_coverage"
    if sel.article != ARTICLE:
        return "provision_outside_reviewed_coverage"
    return None


def filter_selections(rows: tuple[SelectedProvision, ...], *, legislature: str, jurisdiction: str) -> tuple[SelectedProvision, ...]:
    """Metadata-only filter reusable in a viewer/export. No bare article or language fallback."""
    return tuple(s for s in rows if s.legislature == legislature and jurisdiction in s.jurisdictions)


def coverage_panel() -> dict[str, object]:
    """Pre-verification projection for a client. Never advertise an uninstalled or unselected source as verified."""
    return {"schema": "caseproof-regional-coverage-v1", "active_by_default": False,
            "collection": COLLECTION, "issuer": LEGISLATURE, "jurisdictions": list(JURISDICTIONS), "act": ACT,
            "instrument_type": KIND, "language_versions_registered": ["nl"], "provisions_registered": [ARTICLE],
            "amending_act": AMENDMENT, "amending_article": "2", "coverage": dict(COVERAGE),
            "has_authenticated_official_text_bundled": False, "legal_applicability_assessed": False}
