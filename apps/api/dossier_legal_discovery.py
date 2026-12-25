"""Read-only, explicitly injected discovery. No corpus, verdict or review writes."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import date
from typing import Any, Literal, Protocol, TypeVar

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import Field

from application.litigation.dossier_legal_check import _attached_legal_date
from application.litigation.legal_discovery import (
    DiscoveryIndex,
    DiscoveryQuery,
    DiscoveryRecord,
    DiscoveryResult,
)
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogIndex,
    CatalogQuery,
    CatalogResult,
    normalize_article_identifier,
)
from application.litigation.legal_discovery_history import (
    HistoricalDisplayDenied,
    HistoricalMappingReceipt,
    HistoricalResearchPort,
    HistoricalResearchResult,
    HistoricalTimingNotice,
    HistoricalVersionLead,
    HistoryDisplayPolicy,
    ReviewedHistoricalBinding,
)
from application.litigation.legal_discovery_locators import (
    LocatorDisplayPolicy,
    ResearchLocatorIndex,
    ResearchLocatorRecord,
)
from application.litigation.legal_references import draft_article_citations
from application.litigation.statutory_occurrence import (
    MAX_CHARS,
    MAX_ROWS,
    DraftArticleAnchor,
    UnassessedArticleInventory,
    document_article_routes,
)
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_legal_catalog_discovery import (
    FOREIGN_JURISDICTION,
    catalog_mentions,
    explicit_numac_suffix,
    foreign_owner_scope_starts,
)
from apps.api.dossier_legal_coverage import CoverageReason, coverage_mentions
from apps.api.legal_discovery_dates import CitationSpan, DateCapture, capture_requested_dates
from apps.api.legal_locator_qualifiers import LocatorQualifier
from domains.disputes.statute_parser import StatuteCitation
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

_SCHEMA = "caseproof-legal-discovery-v1"
_CATALOG_SCHEMA = "caseproof-legal-discovery-v2"


class DiscoveryAnchor(DraftArticleAnchor):
    """Siblings only: preserve the engine's immutable, narrower anchor schema."""
    article: str = Field(pattern=r"^(?:unique|[0-9A-Z][0-9A-Za-z.:/-]{0,95})$")


class DiscoveryLocation(DiscoveryAnchor):
    language: Literal["fr", "nl"]


class CoverageAnchor(DraftArticleAnchor):
    """A bounded display token, not a resolved article identifier.

    This separate one-way schema is needed for malformed Unicode tokens. A
    caller cannot make it a lookup: the exact signed span must be rederived
    and only the server-generated query may reach the catalog.
    """
    article: str = Field(pattern=r"^[\p{L}\p{N}][\p{L}\p{N}.:/-]{0,95}$")


class CoverageLocation(CoverageAnchor):
    # A bare 'art.' is mixed-language notation. Do not invent its language.
    language: Literal["fr", "nl"] | None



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
    r"^[ \t\u00a0\u202f\u2009]*(?:[,/\[(–—−\-][ \t\u00a0\u202f\u2009]*)?"
    r"(?:(?:de(?:[ \t\u00a0\u202f\u2009]+la)?|du|des|van(?:[ \t\u00a0\u202f\u2009]+het)?|of)"
    r"[ \t\u00a0\u202f\u2009]+)?"
    rf"{FOREIGN_JURISDICTION}(?![\w])",
    re.IGNORECASE,
)
_EXPLICIT_NON_BELGIAN_NAME = re.compile(
    r"^[ \t\u00a0\u202f\u2009]+(?:de|du|des|van)[ \t\u00a0\u202f\u2009]+"
    r"(?:la[ \t\u00a0\u202f\u2009]+|het[ \t\u00a0\u202f\u2009]+)?"
    r"(?!(?:Belgique|Belgi[ëe]|Belgium)\b)[A-ZÀ-ÖØ-Þ][A-Za-zÀ-öø-ÿ-]+",
)


def _foreign_qualified(text: str, end: int) -> bool:
    # Restrict to the immediately adjacent qualifier, never search the wider
    # paragraph for a country (e.g. a party's address).
    suffix = text[end:end + 100].split("\n", 1)[0]
    return bool(_FOREIGN_QUALIFIER.match(suffix) or _EXPLICIT_NON_BELGIAN_NAME.match(suffix))


@dataclass(frozen=True)
class _Location:
    anchor: DiscoveryLocation | CoverageLocation
    query: DiscoveryQuery | CatalogQuery | None
    coverage_reason: CoverageReason | None = None
    date_capture: DateCapture | None = None
    qualifier: LocatorQualifier | None = None
    # None on a qualified span means complex or unsupported, never unqualified.
    research_paragraph: int | None = None

    def unexamined_view(self) -> dict[str, Any]:
        if self.coverage_reason is None or self.query is not None:
            raise ValueError("only an unresolved coverage location may be unexamined")
        return {**self.anchor.model_dump(), "status": "NOT_EXAMINED", "reason": self.coverage_reason}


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


def _explicit_numac(text: str, end: int) -> tuple[str | None, int, bool]:
    # Narrow spaces are normal Word typography. The existing strict selector
    # parser still decides syntax; this length-preserving projection ensures
    # that an adjacent NUMAC marker cannot be silently ignored.
    tail = text[end:end + 100].replace("\u202f", "\u00a0").replace("\u2009", "\u00a0")
    numac, offset, valid = explicit_numac_suffix(tail, 0)
    return numac, end + offset, valid


def _key(anchor: DraftArticleAnchor) -> tuple[str, int, int, str]:
    return anchor.region, anchor.start, anchor.end, anchor.article


def _locations(report: dict[str, Any], original: bytes, *, catalog: bool = False) -> tuple[list[_Location], bool]:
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
    bound_starts: set[tuple[str, int]] = set()
    for row in check.get("rows", []):
        if row.get("status") in {"PASS", "FAIL"} or row.get("edition_source") is not None:
            if isinstance(row.get("region"), str) and type(row.get("start")) is int:
                bound_starts.add((row["region"], row["start"]))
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
            # The engine's legacy paragraph parser permits mixed-locale
            # abbreviations and vertical whitespace. In catalog mode, only
            # the bounded, language-specific grammar may locate a qualified
            # article. Otherwise keep a visible coverage-only mention.
            if catalog and hit.citation.paragraph is not None:
                continue
            key = (part, hit.span.start, hit.span.end, hit.citation.article)
            if (key not in allowed or allowed[key] not in {None, hit.citation.language}
                    or hit.span.start in starts.get(part, ())
                    or text[hit.span.start:hit.span.end] != hit.citation.raw_text):
                continue
            end = hit.span.end
            query: DiscoveryQuery | CatalogQuery | None
            try:
                if catalog:
                    numac, expanded_end, valid = _explicit_numac(text, end)
                    foreign = _foreign_qualified(text, end) or _foreign_qualified(text, expanded_end)
                    end = expanded_end
                    citation = hit.citation
                    act = "belgium:unsupported-act"
                    subdivision = None
                    if citation.code == "C.civ.":
                        modern = re.match(r"^([1-9])\.", citation.article)
                        if modern:
                            act = "belgium:code-civil"
                            subdivision = "book-" + modern.group(1)
                        else:
                            act = "belgium:civil-code-unspecified"
                    elif citation.code == "Ger.W.":
                        act = "belgium:code-judiciaire"
                    elif citation.code == "WER":
                        act = "belgium:code-economique"
                    query = (CatalogQuery(language=citation.language, article=citation.article,
                                          act=act, subdivision=subdivision, numac=numac,
                                          requested_date=None)
                             if valid and not foreign else None)
                else:
                    legacy = query_from_citation(hit.citation, _requested_date(text, end))
                    query = None if _foreign_qualified(text, end) else legacy
            except ValueError:
                query = None
            anchor = DiscoveryLocation(region=part, start=hit.span.start, end=end,
                article=hit.citation.article, language=hit.citation.language)
            if len(result) >= MAX_ROWS:
                partial = True
                break
            result[_key(anchor)] = _Location(anchor, query)
        # Exact old-code lead from the same authorized, hash-checked Word file.
        # Neither the index nor a free-form caller string can add a location.
        patterns: tuple[tuple[re.Pattern[str], Literal["fr", "nl"]], ...] = ((_OLD_FR, "fr"), (_OLD_NL, "nl"))
        for pattern, lang in patterns:
            for old_hit in pattern.finditer(text):
                if old_hit.start() in starts.get(part, ()) or (catalog and (part, old_hit.start()) in bound_starts):
                    continue
                if len(result) >= MAX_ROWS:
                    partial = True
                    break
                anchor = DiscoveryLocation(region=part, start=old_hit.start(), end=old_hit.end(),
                    article=old_hit["article"].lower(), language=lang)
                end = old_hit.end()
                if catalog:
                    numac, expanded_end, valid = _explicit_numac(text, end)
                    foreign = _foreign_qualified(text, end) or _foreign_qualified(text, expanded_end)
                    anchor = anchor.model_copy(update={"end": expanded_end})
                    query = (CatalogQuery(language=lang, article=anchor.article, act="belgium:old-code-civil",
                                          numac=numac, requested_date=None)
                             if valid and not foreign else None)
                else:
                    query = (None if _foreign_qualified(text, end) else
                             DiscoveryQuery("belgium:old-code-civil", None, anchor.article, lang,
                                            _requested_date(text, end)))
                result[_key(anchor)] = _Location(anchor, query)
        if catalog:
            # Broader exact anchors come only from the same signed draft. A
            # longer full citation supersedes the canonical parser's prefix
            # instead of allowing an unqualified shorter query to bypass it.
            for mention in catalog_mentions(text, requested_date=lambda _text, _end: None, foreign_qualified=_foreign_qualified):
                if (mention.start in starts.get(part, ())
                        or (part, mention.start) in bound_starts):
                    continue
                try:
                    anchor = DiscoveryLocation(region=part, start=mention.start, end=mention.end,
                                               article=mention.article, language=mention.language)
                except ValueError:
                    partial = True
                    continue
                overlapping = [k for k in result if k[0] == part and k[1] == mention.start]
                if any(k[2] > mention.end for k in overlapping):
                    continue
                identical = [result[k].query for k in overlapping if k[2] == mention.end]
                _, further_end, valid = _explicit_numac(text, mention.end)
                replacement = mention.query
                if (not valid or further_end != mention.end or _foreign_qualified(text, mention.end)):
                    # The exact expanded generic selector was not parsed.
                    # Never use the shorter identity instead.
                    replacement = None
                if identical and all(q == replacement for q in identical) and mention.qualifier is None:
                    continue
                # A generic exact form may supersede an unsupported canonical
                # prefix; conflicting equal-length interpretations abstain.
                if identical and any(
                    isinstance(q, CatalogQuery) and q.act not in (None, "belgium:unsupported-act")
                    and q != replacement for q in identical
                ):
                    replacement = None
                for k in overlapping:
                    del result[k]
                if len(result) >= MAX_ROWS:
                    partial = True
                    break
                paragraph = None
                if mention.qualifier is not None:
                    q = mention.qualifier
                    if anchor.start <= q.start < q.end <= anchor.end:
                        label = "paragraphe" if anchor.language == "fr" else "paragraaf"
                        m = re.fullmatch(rf"(?:§|par\.|{label})[ \t\u00a0\u202f\u2009]*([1-9][0-9]{{0,2}})",
                                         text[q.start:q.end], re.IGNORECASE | re.ASCII)
                        paragraph = int(m[1]) if m is not None else None
                result[_key(anchor)] = _Location(anchor, replacement, qualifier=mention.qualifier,
                                                 research_paragraph=paragraph)

            # Coverage-only fallback uses the same authorized extracted text,
            # current region/row bounds and exact span validation. It cannot
            # create a query, bypass an existing legal result, or duplicate a
            # document-owned citation. A recognised single-article prefix of
            # an explicit range must not appear as a candidate for the range.
            for coverage in coverage_mentions(text):
                partial |= coverage.truncated
                if (coverage.cue_start in starts.get(part, ())
                        or (part, coverage.cue_start) in bound_starts):
                    continue
                start = coverage.start
                all_overlaps = [k for k in result if k[0] == part
                                and k[1] < coverage.end and start < k[2]]
                if start < coverage.cue_start and any(k[2] <= coverage.cue_start for k in all_overlaps):
                    # A code-shaped suffix belonging to a preceding citation
                    # is not the owner of the next citation. Keep the second
                    # exact occurrence visible without stealing the first.
                    start = coverage.cue_start
                overlapping = [k for k in result if k[0] == part
                               and k[1] < coverage.end and start < k[2]]
                same_cue = bool(overlapping) and all(
                    k[1] == coverage.cue_start and k[2] <= coverage.end and result[k].coverage_reason is None
                    for k in overlapping)
                safe_range = (coverage.reason == "range_unresolved" and same_cue
                              and all(not _foreign_qualified(text, k[2]) and _explicit_numac(text, k[2])[2]
                                      for k in overlapping))
                conflicting_reversed_owner = (start < coverage.cue_start and same_cue
                                               and any(isinstance(result[k].query, CatalogQuery)
                                                       for k in overlapping))
                replaces_prefix = safe_range or conflicting_reversed_owner
                if overlapping and not replaces_prefix:
                    continue
                try:
                    coverage_anchor = CoverageLocation(region=part, start=start, end=coverage.end,
                                                       article=coverage.article, language=coverage.language)
                except ValueError:
                    partial = True  # Never manufacture a token or truncate an invalid locator.
                    continue
                if replaces_prefix:
                    for k in overlapping:
                        del result[k]
                if len(result) >= MAX_ROWS:
                    partial = True
                    break
                result[_key(coverage_anchor)] = _Location(coverage_anchor, None, coverage.reason)
                partial = True

            # Temporal cues are resolved only after exact identity arbitration.
            # Unexamined coverage anchors still bound neighbouring context, but
            # never receive a date assessment or an index lookup themselves.
            final_keys = [key for key in result if key[0] == part]
            captures = capture_requested_dates(text, [
                CitationSpan(result[key].anchor.start, result[key].anchor.end, result[key].anchor.language)
                for key in final_keys
            ])
            for key, capture in zip(final_keys, captures, strict=True):
                location = result[key]
                if location.coverage_reason is not None:
                    continue
                query = (
                    replace(location.query, requested_date=capture.requested_date)
                    if isinstance(location.query, CatalogQuery) else location.query
                )
                result[key] = replace(location, query=query, date_capture=capture)
    for region, text in regions.items():
        region_keys = [key for key in result if key[0] == region]
        denied = foreign_owner_scope_starts(
            text, ((result[key].anchor.start, result[key].anchor.end) for key in region_keys),
        )
        for key in region_keys:
            location = result[key]
            if location.query is not None and location.anchor.start in denied:
                result[key] = replace(location, query=None)
    return list(result.values()), partial


def _catalog_assessment(location: _Location, index: CatalogIndex) -> tuple[dict[str, Any], CatalogResult | None]:
    """One read-only projection used by the signed POST and offline replay.

    Coverage-only spans have no query and cannot reach the catalog at all.
    Their status means no source lookup was attempted, not 'article absent'.
    """
    if location.coverage_reason is not None:
        if location.query is not None:
            raise ValueError("an unresolved coverage location cannot carry a query")
        return {
            "status": "NOT_EXAMINED", "reason": location.coverage_reason, "candidates": (),
            "article": location.anchor.article, "edition": "NOT_ESTABLISHED", "verified": False,
        }, None
    normalized: str | None
    try:
        normalized = normalize_article_identifier(location.anchor.article)
    except ValueError:
        normalized = None
    result = (index.resolve(location.query) if isinstance(location.query, CatalogQuery)
              else CatalogResult("NOT_FOUND", "unsupported_act", article=normalized))
    payload = asdict(result)
    if location.qualifier is not None:
        payload["locator_qualifier"] = location.qualifier.projection()
    if location.date_capture is not None:
        payload["date_capture"] = asdict(location.date_capture)
        payload["requested_date"] = location.date_capture.requested_date
    return payload, result


def _catalog_lookup(location: _Location, index: CatalogIndex) -> tuple[dict[str, Any], tuple[CatalogDocument, ...]]:
    # Keep the stage-3 replay contract. The HTTP handler uses the same lookup
    # once and retains its exact typed primary result for historical research.
    payload, result = _catalog_assessment(location, index)
    return payload, result.candidates if result is not None else ()


def _historical_projection(
    primary: CatalogResult,
    requested_date: str | None,
    history: HistoricalResearchPort | None,
    may_display: HistoryDisplayPolicy | None,
    recheck: Callable[[], None],
) -> dict[str, Any]:
    if history is None:
        return asdict(HistoricalResearchResult.not_configured(requested_date))
    if may_display is None:
        raise AccessRejected(AccessFailure.PERMISSION_DENIED)
    if primary.status != "CANDIDATE":
        return asdict(HistoricalResearchResult("NO_LEAD", "primary_unresolved", requested_date))
    if requested_date is None:
        return asdict(HistoricalResearchResult("NO_LEAD", "historical_date_required", None))
    document, = primary.candidates
    authorized: HistoricalResearchResult | None = None
    denied = False

    def display(binding: ReviewedHistoricalBinding, item: HistoricalResearchResult) -> bool:
        nonlocal authorized, denied
        # A port cannot ignore a negative policy decision and return an older
        # allowed object. Permission applies to precisely one mapped result.
        if denied or authorized is not None:
            denied = True
            raise HistoricalDisplayDenied()
        denied = True
        recheck()
        if type(item) is not HistoricalResearchResult or type(binding) is not ReviewedHistoricalBinding:
            raise HistoricalDisplayDenied()
        identity = binding.identity
        receipt = item.mapping
        if (
            type(receipt) is not HistoricalMappingReceipt
            or (item.lead is not None and type(item.lead) is not HistoricalVersionLead)
            or any(type(notice) is not HistoricalTimingNotice for notice in item.timing)
            or item.requested_date != requested_date or item.language != document.language
            or (identity.act, identity.numac, identity.subdivision, identity.language, identity.article)
            != (document.act, document.numac, document.subdivision, document.language, primary.article)
            or binding.catalog_blob_sha256 != document.blob_sha256
            or (item.source_act, item.source_article) != (binding.source_act, binding.source_article)
            or (receipt.review_id, receipt.evidence_sha256) != (binding.review_id, binding.evidence_sha256)
        ):
            raise HistoricalDisplayDenied()
        if may_display is None or may_display(binding, item) is not True:
            raise HistoricalDisplayDenied()
        recheck()
        denied = False
        authorized = item
        return True

    try:
        recheck()
        item = history.lookup(primary, requested_date, may_display=display)
        recheck()
        if (denied or type(item) is not HistoricalResearchResult or item.requested_date != requested_date
                or (item.mapping is not None and item is not authorized)):
            raise HistoricalDisplayDenied()
    except HistoricalDisplayDenied:
        raise AccessRejected(AccessFailure.PERMISSION_DENIED) from None
    return asdict(item)


def _may_show_locator(
    record: ResearchLocatorRecord, document: CatalogDocument | None, catalog: CatalogIndex,
    expected_sha256: str, display_document: Callable[[CatalogDocument], bool], display_link: LocatorDisplayPolicy,
) -> bool:
    # Metadata from multiple sources is one indivisible disclosure. Read-only
    # host policies must explicitly allow every exact resource. An optional
    # policy outage is a denial, not an exception payload sent to a client.
    try:
        return bool(
            (document is None or display_document(document) is True)
            and all(display_link(record, link) is True for link in record.links)
            and catalog.research_pin_current(expected_sha256)
        )
    except AccessRejected:
        raise
    except HTTPException as exc:
        if exc.status_code == 412:
            raise HTTPException(412, "draft superseded") from None
        raise AccessRejected(AccessFailure.PERMISSION_DENIED) from None
    except Exception:
        return False


def bind_legal_discovery(
    router: APIRouter,
    base: str,
    active: Callable[[str | None], tuple[_Store, str]],
    read_draft: Callable[[_Store, str, str, str, dict[str, Any]], bytes],
    index: DiscoveryIndex | None,
    may_display: Callable[[DiscoveryRecord], bool] | None,
    *,
    catalog_index: CatalogIndex | None = None,
    may_display_catalog: Callable[[CatalogDocument], bool] | None = None,
    history: HistoricalResearchPort | None = None,
    may_display_history: HistoryDisplayPolicy | None = None,
    research_locators: ResearchLocatorIndex | None = None,
    may_display_locator: LocatorDisplayPolicy | None = None,
) -> None:
    path = base + "/snapshots/{snapshot_hash}/legal-discovery"
    catalog_enabled = catalog_index is not None and may_display_catalog is not None
    if (history is None) != (may_display_history is None) or (history is not None and not catalog_enabled):
        raise ValueError("Historical discovery requires a catalog and both display policies")

    if ((research_locators is None) != (may_display_locator is None)
            or research_locators is not None and (not catalog_enabled or type(research_locators) is not ResearchLocatorIndex)):
        raise ValueError("Locator research requires a pinned catalog and an independent metadata display policy")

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
            "schema": _CATALOG_SCHEMA if catalog_enabled else _SCHEMA, "case_id": case, "brief_id": brief, "snapshot_hash": snapshot,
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
        locations, partial = _locations(report, original, catalog=catalog_enabled)
        scope(store, bearer, case_id, brief_id, snapshot_hash)
        protect(response)
        payload = {
            **metadata(case_id, brief_id, snapshot_hash), "available": True,
            "locations": [location.anchor.model_dump() for location in locations if location.coverage_reason is None],
            "partial": partial,
        }
        if catalog_enabled:
            payload["unexamined_locations"] = [location.unexamined_view() for location in locations
                                               if location.coverage_reason is not None]
        return payload

    @router.post(path)
    def lookup(
        case_id: str, brief_id: str, snapshot_hash: str, anchor: DiscoveryAnchor | CoverageAnchor,
        response: Response, authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not catalog_enabled and not isinstance(anchor, DiscoveryAnchor):
            raise HTTPException(422, "invalid discovery anchor")
        store, bearer = active(authorization)
        report = scope(store, bearer, case_id, brief_id, snapshot_hash)
        original = read_draft(store, bearer, case_id, brief_id, report)
        locations, _ = _locations(report, original, catalog=catalog_enabled)
        matches = [location for location in locations if _key(location.anchor) == _key(anchor)]
        if len(matches) != 1:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        location = matches[0]
        # Both routes use the same signed source and current permission
        # boundary. Metadata display is independently granted per record.
        requested = location.query.requested_date if location.query else None
        payload: dict[str, Any]
        pending_locator: tuple[ResearchLocatorRecord, CatalogDocument | None] | None = None
        if catalog_enabled:
            assert catalog_index is not None and may_display_catalog is not None
            payload, primary = _catalog_assessment(location, catalog_index)

            def recheck() -> None:
                scope(store, bearer, case_id, brief_id, snapshot_hash)

            if primary is not None:  # no lookup or historical disclosure for NOT_EXAMINED anchors
                recheck()
                if any(may_display_catalog(record) is not True for record in primary.candidates):
                    raise AccessRejected(AccessFailure.PERMISSION_DENIED)
                recheck()
                day = location.date_capture.requested_date if location.date_capture is not None else requested
                payload["historical_research"] = _historical_projection(
                    primary, day, history, may_display_history, recheck,
                )
                if (research_locators is not None and may_display_locator is not None
                        and isinstance(location.query, CatalogQuery)
                        and (location.qualifier is None or location.research_paragraph is not None)):
                    match = research_locators.locate(location.query, primary, location.research_paragraph, catalog_index)
                    if match is not None:
                        record, catalog_document = match
                        recheck()
                        if _may_show_locator(record, catalog_document, catalog_index, research_locators.catalog_sha256,
                                             may_display_catalog, may_display_locator):
                            pending_locator = match
        else:
            assert index is not None and may_display is not None
            result = (index.resolve(location.query) if isinstance(location.query, DiscoveryQuery)
                      else DiscoveryResult("NOT_FOUND", "unsupported_act"))
            scope(store, bearer, case_id, brief_id, snapshot_hash)
            if any(may_display(record) is not True for record in result.candidates):
                raise AccessRejected(AccessFailure.PERMISSION_DENIED)
            payload = asdict(result)
        # Recheck after the display-policy callback as well.
        scope(store, bearer, case_id, brief_id, snapshot_hash)
        # Recheck the FULL link bundle after final signed scope I/O, not just
        # after the first link. A withdrawn/expired grant drops the whole
        # optional handoff while leaving the underlying abstention unchanged.
        if pending_locator is not None:
            assert catalog_index is not None and may_display_catalog is not None
            assert research_locators is not None and may_display_locator is not None
            record, catalog_document = pending_locator
            if _may_show_locator(record, catalog_document, catalog_index, research_locators.catalog_sha256,
                                 may_display_catalog, may_display_locator):
                payload["research_handoff"] = record.projection()
        protect(response)
        return {
            **metadata(case_id, brief_id, snapshot_hash),
            "anchor": anchor.model_dump(), "language": location.anchor.language,
            "requested_date": requested,
            **payload,
        }
