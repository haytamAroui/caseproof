"""Read-only, explicitly injected discovery. No corpus, verdict or review writes."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal, Protocol, TypeVar

from fastapi import APIRouter, Header, HTTPException, Response

from application.litigation.dossier_legal_check import _attached_legal_date
from application.litigation.legal_discovery import (
    DiscoveryIndex,
    DiscoveryQuery,
    DiscoveryRecord,
    DiscoveryResult,
)
from application.litigation.legal_references import draft_article_citations
from application.litigation.statutory_occurrence import (
    MAX_CHARS,
    MAX_ROWS,
    DraftArticleAnchor,
    UnassessedArticleInventory,
    UnassessedArticleLocation,
    document_article_routes,
)
from apps.api.access_control import AccessFailure, AccessRejected
from domains.disputes.statute_parser import StatuteCitation
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

_SCHEMA = "caseproof-legal-discovery-v1"


class _Reader(Protocol):
    def frozen_report(
        self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False,
    ) -> dict[str, Any]: ...

    def current_draft_version(self, bearer: str, case: str) -> str: ...

    def require_current_processing_scope(self, bearer: str, report: dict[str, Any]) -> None: ...


_Store = TypeVar("_Store", bound=_Reader)


def query_from_citation(citation: StatuteCitation, requested_date: str | None) -> DiscoveryQuery:
    """Map only precise, already parsed Belgian statutory citations.

    Generic integer Civil Code references do not choose old or new law. Modern
    article numbering in Books 5/8 is distinctive. Explicit old-code mentions
    have a separate exact discovery-only parser below.
    """
    sub = None
    if citation.code == "C.civ.":
        modern = re.match(r"^([58])\.", citation.article)
        explicit_new = re.search(
            r"\b(?:Nouveau\s+Code\s+civil|Nieuw\s+Burgerlijk\s+Wetboek|NBW)\b",
            citation.raw_text, re.IGNORECASE,
        )
        if modern is not None:
            act = "belgium:code-civil"
            sub = "book-" + modern.group(1)
        elif explicit_new is not None:
            act = "belgium:code-civil"
            sub = "unspecified"
        else:
            act = "belgium:civil-code-unspecified"
    elif citation.code == "Ger.W.":
        act = "belgium:code-judiciaire"
    else:
        act = "belgium:unsupported-act"
    return DiscoveryQuery(act, sub, citation.article, citation.language, requested_date)


# No broad historical-code alias: only the named old act immediately bound to
# the whole article locator. These discovery-only spans never enter the engine.
_OLD_ART = r"[1-9][0-9]{0,3}(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies)?"
_OLD_FR = re.compile(
    rf"(?<![\w.])(?:Art\.|Article)[ \t\u00a0]+(?P<article>{_OLD_ART})"
    r"[ \t\u00a0]+(?:de[ \t\u00a0]+l['’])?ancien[ \t\u00a0]+Code[ \t\u00a0]+civil(?![\w])",
    re.IGNORECASE,
)
_OLD_NL = re.compile(
    rf"(?<![\w.])(?:Art\.|Artikel)[ \t\u00a0]+(?P<article>{_OLD_ART})"
    r"[ \t\u00a0]+(?:van[ \t\u00a0]+het[ \t\u00a0]+)?oude?[ \t\u00a0]+Burgerlijk[ \t\u00a0]+Wetboek(?![\w])",
    re.IGNORECASE,
)


# The canonical legal parser deliberately stops at the instrument name. An
# explicit adjacent foreign jurisdiction is outside this Belgian index, even
# where the remainder of the citation looks like a supported article. Keep
# this guard in discovery only; do not reinterpret or change engine findings.
_FOREIGN_QUALIFIER = re.compile(
    r"^[ \t\u00a0]*(?:[,\[(][ \t\u00a0]*)?"
    r"(?:(?:de(?:[ \t]+la)?|du|des|van(?:[ \t]+het)?|of)[ \t\u00a0]+)?"
    r"(?:fran[çc]ais(?:e)?|france|luxembourgeois(?:e)?|luxembourg|"
    r"n[ée]erlandais(?:e)?|pays[- ]bas|nederland(?:s(?:e)?)?|"
    r"frankrijk|frans(?:e)?|luxemburg(?:s(?:e)?)?|"
    r"allemand(?:e)?|allemagne|duits(?:e|land)?|suisse|zwitsers(?:e)?|"
    r"espagnol(?:e)?|espagne|spaans(?:e)?|spanje|italien(?:ne)?|italie|"
    r"italiaans(?:e)?|itali[ëe]|portugais(?:e)?|portugal|"
    r"canadien(?:ne)?|canada|qu[ée]b[ée]cois(?:e)?|qu[ée]bec|"
    r"marocain(?:e)?|maroc|marokkaans(?:e)?|marokko|"
    r"tunisien(?:ne)?|tunisie|al[gj][ée]rien(?:ne)?|alg[ée]rie|"
    r"s[ée]n[ée]gal(?:ais(?:e)?)?|congolais(?:e)?|congo|"
    r"autrichien(?:ne)?|autriche|oostenrijk(?:s(?:e)?)?)(?![\w])",
    re.IGNORECASE,
)
_EXPLICIT_NON_BELGIAN_NAME = re.compile(
    r"^[ \t\u00a0]+(?:de|du|des|van)[ \t\u00a0]+(?:la[ \t]+|het[ \t]+)?"
    r"(?!(?:Belgique|Belgi[ëe]|Belgium)\b)[A-ZÀ-ÖØ-Þ][A-Za-zÀ-öø-ÿ-]+",
)


def _foreign_qualified(text: str, end: int) -> bool:
    # Restrict to the immediately adjacent qualifier, never search the wider
    # paragraph for a country (e.g. a party's address).
    suffix = text[end:end + 100].split("\n", 1)[0]
    return bool(_FOREIGN_QUALIFIER.match(suffix) or _EXPLICIT_NON_BELGIAN_NAME.match(suffix))


@dataclass(frozen=True)
class _Location:
    anchor: UnassessedArticleLocation
    query: DiscoveryQuery | None


def _requested_date(text: str, end: int) -> str | None:
    line_end = text.find("\n", end)
    requested = _attached_legal_date(
        text, start=end, end=len(text) if line_end < 0 else line_end,
        has_bound_quote=False,
    )
    if requested is not None:
        try:
            date.fromisoformat(requested)
        except ValueError:
            return None
    return requested


def _key(anchor: DraftArticleAnchor) -> tuple[str, int, int, str]:
    return anchor.region, anchor.start, anchor.end, anchor.article


def _locations(report: dict[str, Any], original: bytes) -> tuple[list[_Location], bool]:
    """Authorized frozen report rows plus strictly anchored discovery-only old-code spans."""
    check = report.get("legal_check")
    if not isinstance(check, dict):
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    allowed: dict[tuple[str, int, int, str], str | None] = {}
    partial = bool(check.get("omitted_rows") or check.get("skipped_regions"))
    raw_inventory = check.get("unassessed_article_inventory")
    if raw_inventory is not None:
        try:
            inventory = UnassessedArticleInventory.model_validate(raw_inventory)
        except ValueError:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        partial |= bool(inventory.omitted_locations or inventory.skipped_regions)
        allowed.update({_key(a): a.language for a in inventory.locations})
    for row in check.get("rows", []):
        if row.get("status") not in {"UNDETERMINED", "UNVERIFIED"} or row.get("edition_source") is not None:
            continue
        try:
            anchor = DraftArticleAnchor.model_validate({
                k: row.get(k) for k in ("region", "start", "end", "article")
            })
        except ValueError:
            continue
        allowed.setdefault(_key(anchor), None)  # derive language from the exact signed Word span below
    extraction = extract_docx_text_regions(original, count_paragraphs=True)
    partial |= not extraction.coverage_complete or bool(extraction.unscanned_parts)
    regions = {r.part: r.text for r in extraction.regions}
    _, starts = document_article_routes(regions)
    result: dict[tuple[str, int, int, str], _Location] = {}
    remaining = MAX_CHARS
    for part, text in regions.items():
        if len(text) > remaining:
            partial = True
            continue
        remaining -= len(text)
        for hit in draft_article_citations(text):
            key = (part, hit.span.start, hit.span.end, hit.citation.article)
            if (key not in allowed or allowed[key] not in {None, hit.citation.language}
                    or hit.span.start in starts.get(part, ())
                    or text[hit.span.start:hit.span.end] != hit.citation.raw_text):
                continue
            anchor = UnassessedArticleLocation(region=part, start=hit.span.start, end=hit.span.end,
                article=hit.citation.article, language=hit.citation.language)
            try:
                query = (None if _foreign_qualified(text, hit.span.end) else
                         query_from_citation(hit.citation, _requested_date(text, hit.span.end)))
            except ValueError:
                query = None
            if len(result) >= MAX_ROWS:
                partial = True
                break
            result[key] = _Location(anchor, query)
        # Exact old-code lead from the same authorized, hash-checked Word file.
        # Neither the index nor a free-form caller string can add a location.
        patterns: tuple[tuple[re.Pattern[str], Literal["fr", "nl"]], ...] = ((_OLD_FR, "fr"), (_OLD_NL, "nl"))
        for pattern, lang in patterns:
            for old_hit in pattern.finditer(text):
                if old_hit.start() in starts.get(part, ()):
                    continue
                if len(result) >= MAX_ROWS:
                    partial = True
                    break
                anchor = UnassessedArticleLocation(region=part, start=old_hit.start(), end=old_hit.end(),
                    article=old_hit["article"].lower(), language=lang)
                query = (None if _foreign_qualified(text, old_hit.end()) else
                         DiscoveryQuery("belgium:old-code-civil", None, anchor.article, lang,
                                        _requested_date(text, old_hit.end())))
                result[_key(anchor)] = _Location(anchor, query)
    return list(result.values()), partial


def bind_legal_discovery(
    router: APIRouter,
    base: str,
    active: Callable[[str | None], tuple[_Store, str]],
    read_draft: Callable[[_Store, str, str, str, dict[str, Any]], bytes],
    index: DiscoveryIndex,
    may_display: Callable[[DiscoveryRecord], bool],
) -> None:
    path = base + "/snapshots/{snapshot_hash}/legal-discovery"

    def scope(
        store: _Reader, bearer: str, case: str, brief: str, snapshot: str,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", snapshot):
            raise HTTPException(422, "invalid snapshot")
        report = store.frozen_report(bearer, case, brief, snapshot)
        if (report.get("case_id"), report.get("brief_id"), report.get("snapshot_hash")) != (
            case, brief, snapshot,
        ):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        # Unlike development fixtures that omit rights infrastructure, discovery
        # must never process a private Word file without a signed rights gate.
        if getattr(store, "rights_gate", None) is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if store.current_draft_version(bearer, case) != brief:
            raise HTTPException(412, "draft superseded")
        store.require_current_processing_scope(bearer, report)
        return report

    def metadata(case: str, brief: str, snapshot: str) -> dict[str, str]:
        return {
            "schema": _SCHEMA, "case_id": case, "brief_id": brief, "snapshot_hash": snapshot,
        }

    def protect(response: Response) -> None:
        response.headers.update({
            "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        })

    @router.get(path)
    def capability(
        case_id: str, brief_id: str, snapshot_hash: str, response: Response,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        store, bearer = active(authorization)
        report = scope(store, bearer, case_id, brief_id, snapshot_hash)
        original = read_draft(store, bearer, case_id, brief_id, report)
        locations, partial = _locations(report, original)
        scope(store, bearer, case_id, brief_id, snapshot_hash)
        protect(response)
        return {
            **metadata(case_id, brief_id, snapshot_hash), "available": True,
            "locations": [location.anchor.model_dump() for location in locations],
            "partial": partial,
        }

    @router.post(path)
    def lookup(
        case_id: str, brief_id: str, snapshot_hash: str, anchor: DraftArticleAnchor,
        response: Response, authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        store, bearer = active(authorization)
        report = scope(store, bearer, case_id, brief_id, snapshot_hash)
        original = read_draft(store, bearer, case_id, brief_id, report)
        locations, _ = _locations(report, original)
        matches = [location for location in locations if _key(location.anchor) == _key(anchor)]
        if len(matches) != 1:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        location = matches[0]
        if location.query is None:
            result = DiscoveryResult("NOT_FOUND", "unsupported_act")
        else:
            result = index.resolve(location.query)
        requested = location.query.requested_date if location.query else None
        # Never echo draft text, model output or legally relied-on source text.
        # Recheck current rights/snapshot after reading and resolving.
        scope(store, bearer, case_id, brief_id, snapshot_hash)
        # Import/retention rights do not grant display. This trusted port must
        # explicitly authorize current metadata display before any candidate
        # is serialized. No policy is supplied by the deployed app.
        if any(may_display(record) is not True for record in result.candidates):
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)
        protect(response)
        return {
            **metadata(case_id, brief_id, snapshot_hash),
            "anchor": anchor.model_dump(), "language": location.anchor.language,
            "requested_date": requested,
            **asdict(result),
        }
