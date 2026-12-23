"""Frozen citation-only receipts. Permission to serve source bytes is separate and current."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from application.litigation.corpus import ArticleRecord, CorpusError

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", strict=True)]
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:/-]{1,160}$", strict=True)]


class StatutoryProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    release_sha256: Digest
    manifest_sha256: Digest
    resource_id: ID
    provision_id: ID
    subdivision: ID
    edition_id: ID
    span_basis: Literal["static_html_layer", "pdf_layout_layer", "utf8_capture"]
    span_sha256: Digest
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    review_receipt_sha256: Digest
    rights_receipt_sha256: Digest
    basis: Literal["consolidation_only"]
    publication_digests: tuple[Digest, ...] = Field(max_length=32)

    @model_validator(mode="after")
    def consistent(self) -> StatutoryProvenance:
        if self.end <= self.start or len(set(self.publication_digests)) != len(self.publication_digests):
            raise ValueError("invalid provision span or duplicate publication evidence")
        return self


@dataclass(frozen=True)
class ReviewedProvisions:
    release_sha256: str
    manifest_sha256: str
    by_record: Mapping[str, StatutoryProvenance]


def bind_provisions(
    records: tuple[ArticleRecord, ...], manifest: dict[str, Any], *, release_sha256: str, manifest_sha256: str
) -> ReviewedProvisions:
    """Only call after independent candidate reopening and current release-ledger validation."""
    indexed = {(r.act, r.language, r.version, r.article): r for r in records}
    result = {}
    for p in manifest["provisions"]:
        rec = indexed.get((p["act"], p["language"], p["pack_version"], p["article"]))
        if (
            rec is None
            or rec.key in result
            or (rec.original_sha256, rec.derived_sha256) != (p["original_sha256"], p["article_sha256"])
        ):
            raise CorpusError("statutory source/provision mismatch")
        args = {
            k: p[k]
            for k in StatutoryProvenance.model_fields
            if k not in {"release_sha256", "manifest_sha256", "publication_digests"}
        }
        result[rec.key] = StatutoryProvenance(
            **args,
            release_sha256=release_sha256,
            manifest_sha256=manifest_sha256,
            publication_digests=tuple(p["publication_digests"]),
        )
    if not result or len(result) != len(records):
        raise CorpusError("statutory provision set mismatch")
    return ReviewedProvisions(release_sha256, manifest_sha256, MappingProxyType(result))
