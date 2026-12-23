"""Read-only canonical report projection. Validation never computes verdicts."""

import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from application.litigation.edition_resolution import EditionResolutionView
from application.litigation.statutory_occurrence import DocumentArticleRoutes, UnassessedArticleInventory
from application.litigation.statutory_provenance import StatutoryProvenance
from domains.disputes.page_labels import PAGE_LABEL_PATTERN


class FindingView(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    reference_id: str = Field(min_length=1, max_length=200)
    literal: str = Field(max_length=10000)
    identity: Literal["not_assessed", "not_in_inventory", "source_missing", "ambiguous", "resolved"]
    page_mapping: Literal["mapped", "unmapped", "conflicting"]
    fidelity: Literal[
        "not_assessed",
        "ocr_unreliable",
        "representation_conflict",
        "translation_review_required",
        "multiple_matches",
        "exact_match",
        "quote_not_found",
    ]
    support: Literal["not_assessed", "supported", "qualified", "contradicted"]

    @model_validator(mode="after")
    def validate_page_spaces(self) -> Self:
        spaces = self.model_extra.get("page_spaces") if self.model_extra else None
        if spaces is None:
            return self
        if not isinstance(spaces, dict) or set(spaces) != {"pdf", "printed", "bundle"}:
            raise ValueError("invalid page spaces")
        for name, row in spaces.items():
            if not isinstance(row, dict) or set(row) != {"state", "value"}:
                raise ValueError("invalid page space row")
            state, value = row["state"], row["value"]
            if state not in {"mapped", "unmapped", "conflicting"}:
                raise ValueError("invalid page space state")
            if state != "mapped":
                if value is not None:
                    raise ValueError("unresolved page space has a value")
            elif name == "pdf":
                if type(value) is not int or not 1 <= value <= 100000:
                    raise ValueError("invalid physical page")
            elif not isinstance(value, str) or re.fullmatch(PAGE_LABEL_PATTERN, value) is None or not value:
                raise ValueError("invalid page label")
        # Match the TypeScript parser: a supplied PDF page-space mapping
        # must not contradict the canonical finding mapping.
        if (self.page_mapping == "mapped") != (spaces["pdf"]["state"] == "mapped"):
            raise ValueError("physical page space contradicts finding page mapping")
        return self


class LegalSemanticAdvisoryView(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rule_id: Literal[
        "burden_of_proof_automatic_vs_exceptional_v1",
        "quoted_permission_as_obligation_v1",
        "quoted_condition_omitted_v1",
    ]
    disposition: Literal["possible_overstatement"]
    draft_start: int = Field(ge=0)
    draft_end: int = Field(ge=0)
    draft_passage: str
    source_start: int = Field(ge=0)
    source_end: int = Field(ge=0)
    source_passage: str


class StatutoryEditionSourceView(BaseModel):
    """Identity of the local capture, never proof of authority or rights."""
    model_config = ConfigDict(extra="forbid", strict=True)
    act: str
    article: str
    language: str
    edition: str
    original_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    derived_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_kind: str
    acquired_at: str
    consolidated: bool


class DossierLegalRowView(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    region: str
    reference_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    citation: str
    draft_context: str
    draft_context_truncated: bool = True
    quote: str | None
    status: Literal["PASS", "FAIL", "UNVERIFIED", "UNDETERMINED"]
    reason: str
    article: str | None
    corpus_version: str | None
    source_uri: str | None
    source_sha256: str | None
    edition_source: StatutoryEditionSourceView | None = None
    reviewed_provenance: StatutoryProvenance | None = None
    article_excerpt: str | None
    article_excerpt_truncated: bool
    semantic_advisory: LegalSemanticAdvisoryView | None = None
    edition_resolution: EditionResolutionView | None = None


class DossierLegalCheckView(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    edition_evidence_schema: Literal[1] | None = None
    status: Literal["not_configured", "corpus_unavailable", "checked_scope", "partial_scope"]
    corpus_pack_sha256: str | None
    dataset_scope: Literal["synthetic_fixture_not_authority"] | None = None
    reviewed_manifest_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    reviewed_release_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    rows: list[DossierLegalRowView] = Field(max_length=200)
    unassessed_article_inventory: UnassessedArticleInventory | None = None
    document_article_routes: DocumentArticleRoutes | None = None
    omitted_rows: int = Field(ge=0)
    scanned_regions: list[str]
    skipped_regions: list[str]
    claim_support: Literal["not_assessed"]


class DossierView(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    schema_version: Literal["caseproof-dossier-v1"] = Field(alias="schema")
    case_id: str = Field(min_length=1, max_length=200)
    brief_id: str = Field(min_length=1, max_length=200)
    snapshot_hash: str = Field(pattern="^[0-9a-f]{64}$")
    findings: list[FindingView] = Field(max_length=10000)
    coverage: dict[str, object]
    legal_check: DossierLegalCheckView | None = None
