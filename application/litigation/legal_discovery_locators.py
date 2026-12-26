"""Non-authoritative, closed metadata handoff for a missing article.

A locator identifies a publication to inspect, not the law governing the
dossier. Trust in a pinned operator manifest is separate from case access,
identity binding and the independent per-link display decision.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from urllib.parse import parse_qsl, urlsplit

from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogIndex,
    CatalogQuery,
    CatalogResult,
    normalize_article_identifier,
)


def _check(condition: bool) -> None:
    if not condition:
        raise ValueError("invalid bounded research locator metadata")


def _match(value: object, pattern: str) -> bool:
    return type(value) is str and re.fullmatch(pattern, value, re.ASCII) is not None


def _day(value: object) -> bool:
    return isinstance(value, str) and _match(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}") and date.fromisoformat(value).isoformat() == value


def _numac(value: object) -> bool:
    return _match(value, r"[0-9]{4}[0-9A-Z][0-9]{5}")


def _year(value: object) -> bool:
    return type(value) is int and 1000 <= value <= 9999


def _article(value: object) -> bool:
    return type(value) is str and normalize_article_identifier(value) == value


@dataclass(frozen=True, slots=True)
class ResearchSelector:
    act: str | None
    numac: str | None
    language: str
    article: str
    paragraph: int | None
    document_type: str | None
    signature_date: str | None

    def __post_init__(self) -> None:
        _check(self.language in ("fr", "nl") and _article(self.article))
        _check(self.paragraph is None or type(self.paragraph) is int and 1 <= self.paragraph <= 999)
        _check(self.act is None or _match(self.act, r"belgium:[a-z0-9-]{1,80}"))
        _check(self.numac is None or _numac(self.numac))
        _check(self.numac is not None or self.act is not None)
        _check(self.document_type is None or _match(self.document_type, r"[a-z][a-z-]{0,40}"))
        _check(self.signature_date is None or _day(self.signature_date))


@dataclass(frozen=True, slots=True)
class ResearchLocatorLink:
    role: str
    url: str

    def __post_init__(self) -> None:
        _check(isinstance(self.url, str) and self.url.isascii() and len(self.url) <= 1024
               and re.search(r"[\x00-\x20\x7f\\]", self.url) is None)
        p = urlsplit(self.url)
        _check(p.scheme == "https" and self.url.startswith("https://" + p.netloc + "/"))
        if self.role == "tax_year_publication":
            _check(p.netloc == "finances.wallonie.be" and not p.query
                   and _match(p.path, r"/files/NOSTRA/textes%20legaux/(?:[A-Za-z0-9_-]|%20){1,240}\.pdf")
                   and _match(p.fragment, r"page=[1-9][0-9]{0,4}"))
        elif self.role in ("repeal_publication", "amending_publication"):
            _check(p.netloc == "www.ejustice.just.fgov.be" and not p.query
                   and _match(p.path, r"/mopdf/[0-9]{4}/[0-9]{2}/[0-9]{2}_[0-9]{1,2}\.pdf")
                   and _match(p.fragment, r"page=[1-9][0-9]{0,4}"))
        elif self.role == "archive":
            _check(p.netloc == "www.ejustice.just.fgov.be" and p.path == "/cgi_loi/article.pl"
                   and not p.fragment and _match(p.query, r"[a-zA-Z0-9_=&]{1,420}"))
            items = parse_qsl(p.query, keep_blank_values=True, strict_parsing=True)
            query = dict(items)
            _check(len(items) == len(query) and set(query) == {
                "arch", "caller", "cn_search", "language", "lg_txt", "numac_search", "sort", "type", "view_numac",
            } and query["caller"] == "eli" and not query["sort"] and not query["type"])
            _check(_match(query["arch"], r"[0-9]{3}") and _numac(query["cn_search"])
                   and _numac(query["numac_search"]) and query["language"] in ("fr", "nl")
                   and query["lg_txt"] == query["language"])
            n, lang, cn = query["numac_search"], query["language"], query["cn_search"]
            _check(query["view_numac"] in (f"{n}{lang}x{cn}{lang}x", f"{n}{lang}x{cn}{lang}x{n}{lang}"))
        else:
            raise ValueError("unsupported official locator role")


@dataclass(frozen=True, slots=True)
class ResearchScope:
    archive_number: str | None
    repeal_date: str | None
    income_year: int | None
    assessment_year: int | None
    updated_through: str | None
    amending_numac: str | None
    amendment_article: str | None
    application_article: str | None


@dataclass(frozen=True, slots=True)
class ResearchLocatorRecord:
    selector: ResearchSelector
    target_numac: str
    catalog_document_sha256: str | None
    primary_reason: str
    kind: str
    links: tuple[ResearchLocatorLink, ...]
    scope: ResearchScope

    def __post_init__(self) -> None:
        s = self.scope
        _check(type(self.selector) is ResearchSelector and type(s) is ResearchScope and _numac(self.target_numac))
        _check(self.selector.numac is None or self.target_numac == self.selector.numac)
        _check(type(self.links) is tuple and 1 <= len(self.links) <= 2
               and all(type(link) is ResearchLocatorLink for link in self.links))
        roles = tuple(link.role for link in self.links)
        if self.primary_reason == "article_not_indexed":
            _check(_match(self.catalog_document_sha256, r"[0-9a-f]{64}"))
        elif self.primary_reason == "document_not_indexed":
            _check(self.selector.numac == self.target_numac and self.catalog_document_sha256 is None)
        else:
            raise ValueError("not a supported research abstention")
        if self.kind == "tax_year_publication":
            _check(self.primary_reason == "document_not_indexed" and self.selector.paragraph is None
                   and roles == ("tax_year_publication",) and _year(s.income_year) and _year(s.assessment_year)
                   and _day(s.updated_through) and all(x is None for x in (s.archive_number, s.repeal_date,
                   s.amending_numac, s.amendment_article, s.application_article)))
        elif self.kind in ("repeal_archive", "amending_publication"):
            _check(_numac(s.amending_numac) and s.amending_numac != self.target_numac
                   and _article(s.amendment_article) and _article(s.application_article)
                   and all(x is None for x in (s.income_year, s.assessment_year, s.updated_through)))
            if self.kind == "repeal_archive":
                _check(self.primary_reason == "article_not_indexed" and self.selector.paragraph is None
                       and roles == ("archive", "repeal_publication") and _day(s.repeal_date)
                       and _match(s.archive_number, r"[0-9]{3}"))
                q = dict(parse_qsl(urlsplit(self.links[0].url).query))
                _check((q["arch"], q["numac_search"], q["language"])
                       == (s.archive_number, self.target_numac, self.selector.language))
            else:
                _check(self.primary_reason == "document_not_indexed" and self.selector.paragraph is not None
                       and roles == ("amending_publication",) and s.repeal_date is None and s.archive_number is None)
        else:
            raise ValueError("unknown research locator kind")

    @property
    def digest(self) -> str:
        # Receipt key binds links, scope, exact binding constraints and catalog document witness.
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True, separators=(",", ":"),
                                         ensure_ascii=True).encode("ascii")).hexdigest()

    def projection(self) -> dict[str, object]:
        return {"status": "RESEARCH_ONLY", "kind": self.kind, "target_numac": self.target_numac,
                "article": self.selector.article, "language": self.selector.language, "paragraph": self.selector.paragraph,
                "edition": "NOT_ESTABLISHED", "verified": False,
                "links": [asdict(link) for link in self.links], "scope": asdict(self.scope)}


LocatorDisplayPolicy = Callable[[ResearchLocatorRecord, ResearchLocatorLink], bool]


@dataclass(frozen=True, slots=True)
class ResearchLocatorIndex:
    catalog_sha256: str
    records: tuple[ResearchLocatorRecord, ...]

    def __post_init__(self) -> None:
        _check(_match(self.catalog_sha256, r"[0-9a-f]{64}") and type(self.records) is tuple
               and 0 < len(self.records) <= 500 and all(type(r) is ResearchLocatorRecord for r in self.records))
        _check(len({r.selector for r in self.records}) == len(self.records))

    def locate(
        self, query: CatalogQuery, primary: CatalogResult, paragraph: int | None, catalog: CatalogIndex,
    ) -> tuple[ResearchLocatorRecord, CatalogDocument | None] | None:
        if (type(query) is not CatalogQuery or primary.status != "NOT_FOUND" or primary.candidates
                or primary.reason not in ("article_not_indexed", "document_not_indexed")
                or primary.article != query.article or query.title is not None or query.region is not None
                or query.subdivision is not None or query.jurisdiction not in (None, "be")
                or not catalog.research_pin_current(self.catalog_sha256)):
            return None
        # Exact selectors only. No date, title, ambiguous split act, article-only
        # or language fallback; the pre-reviewed target binds a split act to a
        # single real document witness if there is no explicit NUMAC in Word.
        key = (query.act, query.numac, query.language, query.article, paragraph, query.document_type, query.signature_date)
        for record in self.records:
            sel = record.selector
            if (sel.act, sel.numac, sel.language, sel.article, sel.paragraph, sel.document_type, sel.signature_date) != key:
                continue
            if primary.reason != record.primary_reason:
                return None
            if record.catalog_document_sha256 is not None:
                doc = catalog.research_document(record.target_numac, query.language, self.catalog_sha256)
                if (doc is None or doc.blob_sha256 != record.catalog_document_sha256
                        or query.act is not None and doc.act != query.act
                        or query.signature_date is not None and doc.signature_date != query.signature_date
                        or query.document_type is not None and doc.document_type != query.document_type):
                    return None
                return record, doc
            return record, None
        return None
