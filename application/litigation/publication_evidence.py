"""Offline publication evidence; local byte identity is not source authority."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum


class EvidenceError(ValueError):
    """The evidence cannot be used for the requested operation."""


class Representation(StrEnum):
    ORIGINAL_ISSUE = "original_issue"
    ARCHIVE_EXTRACT = "archive_extract"
    CONSOLIDATION = "consolidation"
    RENDERED_CROP = "rendered_crop"


class Operation(StrEnum):
    ACQUIRE = "acquire"
    STORE = "store"
    EXTRACT = "extract"
    OCR = "ocr"
    DISPLAY = "display"
    EXPORT_CITATION = "export_citation"
    EXPORT_EXCERPT = "export_excerpt"
    EXPORT_ORIGINAL = "export_original"
    PROVIDER_TRANSFER = "provider_transfer"
    PROMOTE = "promote"


class TextLayerKind(StrEnum):
    PUBLISHER_TEXT = "publisher_text"
    OCR = "ocr"


class Relation(StrEnum):
    ENACTED_BY = "enacted_by"
    AMENDED_BY = "amended_by"
    CORRECTED_BY = "corrected_by"
    ENTERS_INTO_FORCE_BY = "enters_into_force_by"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _aware(when: datetime) -> bool:
    return when.utcoffset() is not None


@dataclass(frozen=True, slots=True)
class PublicationRights:
    artifact_sha256: str
    scope: str
    version: int
    basis: str
    starts_at: datetime
    expires_at: datetime | None
    permitted: frozenset[Operation]
    revoked: bool = False

    def __post_init__(self) -> None:
        if (
            not re.fullmatch(r"[a-f0-9]{64}", self.artifact_sha256)
            or not self.scope.strip() or type(self.version) is not int or self.version < 1
            or not self.basis.strip() or not _aware(self.starts_at)
            or self.expires_at is not None
            and (not _aware(self.expires_at) or self.expires_at <= self.starts_at)
            or not isinstance(self.permitted, frozenset)
            or any(not isinstance(op, Operation) for op in self.permitted)
            or type(self.revoked) is not bool
        ):
            raise EvidenceError("invalid rights decision")


@dataclass(frozen=True, slots=True)
class EditionRightsRegistry:
    decisions: tuple[PublicationRights, ...]

    def require(self, digest: str, scope: str, operation: Operation, *, now: datetime) -> PublicationRights:
        if not isinstance(operation, Operation) or not _aware(now):
            raise EvidenceError("rights request lacks explicit operation or time zone")
        history = [r for r in self.decisions if (r.artifact_sha256, r.scope) == (digest, scope)]
        if len({r.version for r in history}) != len(history):
            raise EvidenceError("conflicting rights versions")
        effective = [r for r in history if r.starts_at <= now]
        if not effective:
            raise EvidenceError("operation not authorized")
        latest = max(effective, key=lambda r: r.version)
        if latest.revoked or operation not in latest.permitted or (
            latest.expires_at is not None and now >= latest.expires_at
        ):
            raise EvidenceError("operation not authorized")
        return latest


@dataclass(frozen=True, slots=True)
class IssueIdentity:
    publisher_record_id: str
    publication_date: date
    issue_id: str
    language: str


@dataclass(frozen=True, slots=True)
class PublicationArtifact:
    sha256: str
    representation: Representation
    issue: IssueIdentity
    physical_page_count: int
    parent_sha256: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.representation, Representation)
            or not re.fullmatch(r"[a-f0-9]{64}", self.sha256)
            or self.parent_sha256 is not None and (
                self.parent_sha256 == self.sha256 or not re.fullmatch(r"[a-f0-9]{64}", self.parent_sha256)
            )
            or type(self.physical_page_count) is not int or self.physical_page_count < 1
            or self.issue.language not in {"fr", "nl"} or not self.issue.issue_id.strip()
            or not self.issue.publisher_record_id.strip()
            or not isinstance(self.issue.publication_date, date)
        ):
            raise EvidenceError("invalid publication artifact")
        if self.representation in {Representation.ARCHIVE_EXTRACT, Representation.RENDERED_CROP} and not self.parent_sha256:
            raise EvidenceError("derived publication artifact needs its parent")


@dataclass(frozen=True, slots=True)
class PublicationEvidence:
    resource_id: str
    article: str
    expected_issue: IssueIdentity
    relation: Relation
    original_sha256: str
    # Physical pages are one-based relative to exact original bytes; printed labels are not offsets.
    physical_pdf_page: int
    printed_page: str
    layer_kind: TextLayerKind | None = None
    extraction_engine: str = ""
    extraction_version: str = ""
    layer_sha256: str | None = None
    text_start: int | None = None
    text_end: int | None = None
    quote: str | None = None
    parent_link_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProvenanceApproval:
    reviewer_id: str
    reviewed_link: PublicationEvidence
    receipt_reference: str
    # Explicit checks after inspecting the publication, not inferred from a hash.
    checks: frozenset[str]


_CHECKS = frozenset({"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"})


def validate_publication_evidence(
    link: PublicationEvidence, *, artifact: PublicationArtifact,
    read_object: Callable[[str], bytes], rights: EditionRightsRegistry,
    scope: str, now: datetime, approval: ProvenanceApproval | None,
    read_page_layer: Callable[[str, int], bytes] | None = None,
    resolve_parent: Callable[[str], PublicationEvidence | None] | None = None,
    operation: Operation = Operation.DISPLAY,
    same_enactment: Callable[[PublicationEvidence, PublicationEvidence], bool] | None = None,
) -> str:
    """Revalidate current rights, scope and identity before use; return evidence tier."""
    if not link.resource_id.strip() or not link.article.strip() or not isinstance(link.relation, Relation):
        raise EvidenceError("invalid provision identity")
    if artifact.issue != link.expected_issue or artifact.sha256 != link.original_sha256:
        raise EvidenceError("publication issue mismatch")
    if (
        type(link.physical_pdf_page) is not int or not 1 <= link.physical_pdf_page <= artifact.physical_page_count
        or not link.printed_page.strip() or len(link.printed_page) > 40
    ):
        raise EvidenceError("invalid publication page")
    if link.relation != Relation.ENACTED_BY:
        parent = resolve_parent(link.parent_link_id) if resolve_parent and link.parent_link_id else None
        if (
            parent is None or parent.relation != Relation.ENACTED_BY
            or (parent.article != link.article)
            or not (
                same_enactment(parent, link) is True if same_enactment is not None
                else parent.resource_id == link.resource_id
            )
        ):
            raise EvidenceError("unresolved parent publication link")
    rights.require(artifact.sha256, scope, operation, now=now)
    # A citation-only export must not implicitly grant permission to read/reproduce original bytes.
    if operation == Operation.EXPORT_CITATION:
        return "citation_only"
    if _digest(read_object(artifact.sha256)) != artifact.sha256:
        raise EvidenceError("publication bytes changed")
    if link.quote is not None or any(x is not None for x in (link.layer_sha256, link.text_start, link.text_end)):
        if (
            read_page_layer is None or not isinstance(link.layer_kind, TextLayerKind)
            or not link.layer_sha256 or not link.extraction_engine.strip()
            or not link.extraction_version.strip() or not link.quote
            or type(link.text_start) is not int or type(link.text_end) is not int
        ):
            raise EvidenceError("invalid quote binding")
        rights.require(artifact.sha256, scope, Operation.EXTRACT, now=now)
        data = read_page_layer(artifact.sha256, link.physical_pdf_page)
        if _digest(data) != link.layer_sha256:
            raise EvidenceError("page text layer changed")
        try:
            page_text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise EvidenceError("invalid page text layer") from exc
        if not 0 <= link.text_start < link.text_end <= len(page_text) or (
            page_text[link.text_start:link.text_end] != link.quote
        ):
            raise EvidenceError("quote does not match preserved page")
    if artifact.representation == Representation.CONSOLIDATION:
        if operation == Operation.PROMOTE:
            raise EvidenceError("consolidation cannot be promoted as original publication")
        return "consolidation_not_original"
    if (
        artifact.representation != Representation.ORIGINAL_ISSUE or approval is None
        or approval.reviewed_link != link or not approval.reviewer_id.strip()
        or not approval.receipt_reference.strip() or not _CHECKS <= approval.checks
        or link.layer_kind == TextLayerKind.OCR
    ):
        if operation == Operation.PROMOTE:
            raise EvidenceError("publication provenance not approved")
        return "manual_review_required"
    return "reviewed_publication"
