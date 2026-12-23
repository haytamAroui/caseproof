"""Source-independent locations in the draft; never article verification results."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from application.litigation.legal_references import draft_article_citations
from domains.disputes.document_article_scope import Instrument, explicit_document_articles

MAX_ROWS = 200
MAX_CHARS = 300_000
Region = Annotated[str, Field(min_length=1, max_length=512)]


class DraftArticleAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    region: Region
    start: int = Field(ge=0, le=MAX_CHARS)
    end: int = Field(gt=0, le=MAX_CHARS)
    article: str = Field(pattern=r"^[0-9IVX][0-9IVX./a-z]{0,63}$")
    @model_validator(mode="after")
    def span_is_forward(self) -> Self:
        if self.end <= self.start:
            raise ValueError("invalid citation span")
        return self


class UnassessedArticleLocation(DraftArticleAnchor):
    language: Literal["fr", "nl"]


class DocumentArticleLocation(DraftArticleAnchor):
    instrument: Instrument


class DocumentArticleRoutes(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    basis: Literal["draft_names_document"]
    check: Literal["compare_with_named_document"]
    locations: list[DocumentArticleLocation] = Field(max_length=MAX_ROWS)
    omitted_locations: int = Field(ge=0)

    @model_validator(mode="after")
    def unique_spans(self) -> Self:
        if len({(r.region, r.start, r.end) for r in self.locations}) != len(self.locations):
            raise ValueError("ambiguous document article location")
        return self


def document_article_routes(regions: Mapping[str, str]) -> tuple[DocumentArticleRoutes, dict[str, frozenset[int]]]:
    """Never infer an exhibit number or review outcome from the name of a document."""
    locations: list[DocumentArticleLocation] = []
    remaining, omitted = MAX_CHARS, 0
    by_part = {}
    for part, text in regions.items():
        if len(text) > remaining:
            continue  # Same limit/skip as the legal check. Not all regions were reviewed.
        remaining -= len(text)
        refs = explicit_document_articles(text)
        by_part[part] = frozenset(r.start for r in refs)
        for ref in refs:
            if len(locations) == MAX_ROWS:
                omitted += 1
            else:
                locations.append(DocumentArticleLocation(region=part, start=ref.start, end=ref.end,
                    article=ref.article, instrument=ref.instrument))
    return DocumentArticleRoutes(basis="draft_names_document", check="compare_with_named_document",
                                 locations=locations, omitted_locations=omitted), by_part


class UnassessedArticleInventory(BaseModel):
    """No law text, finding, verdict, URI, source identity, or provider data in this projection."""
    model_config = ConfigDict(extra="forbid", strict=True)
    basis: Literal["draft_syntax_only"]
    source_check: Literal["not_performed"]
    locations: list[UnassessedArticleLocation] = Field(max_length=MAX_ROWS)
    omitted_locations: int = Field(ge=0)
    scanned_regions: list[Region]
    skipped_regions: list[Region]

    @model_validator(mode="after")
    def consistent_locations(self) -> Self:
        scanned = set(self.scanned_regions)
        if (len(scanned) != len(self.scanned_regions) or scanned.intersection(self.skipped_regions)
                or len(set(self.skipped_regions)) != len(self.skipped_regions)
                or any(row.region not in scanned for row in self.locations)
                or len({(r.region, r.start, r.end) for r in self.locations}) != len(self.locations)):
            raise ValueError("ambiguous statutory occurrence inventory")
        return self


def scan_without_source(regions: Mapping[str, str]) -> UnassessedArticleInventory:
    remaining = MAX_CHARS
    locations: list[UnassessedArticleLocation] = []
    scanned: list[str] = []
    skipped: list[str] = []
    omitted = 0
    for part, text in regions.items():
        if len(text) > remaining:
            skipped.append(part)  # Do not silently truncate or count this region as examined.
            continue
        remaining -= len(text)
        scanned.append(part)
        for hit in draft_article_citations(text):
            if len(locations) >= MAX_ROWS:
                omitted += 1
                continue
            locations.append(UnassessedArticleLocation(region=part, start=hit.span.start, end=hit.span.end,
                article=hit.citation.article, language=hit.citation.language))
    return UnassessedArticleInventory(basis="draft_syntax_only", source_check="not_performed",
        locations=locations, scanned_regions=scanned, skipped_regions=skipped, omitted_locations=omitted)
