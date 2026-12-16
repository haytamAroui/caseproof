"""Candidate claim-review records; separate from finding review and clearance."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from application.litigation.claim_evidence_statement import ClaimEvidenceScope


class ClaimDisposition(StrEnum):
    PASSAGE_SUPPORTS = "passage_supports"
    PASSAGE_PARTIALLY_SUPPORTS = "passage_partially_supports"
    PASSAGE_DOES_NOT_SUPPORT = "passage_does_not_support"
    NOT_VERIFIABLE = "not_verifiable"


@dataclass(frozen=True, slots=True)
class ClaimReviewIntent:
    disposition: ClaimDisposition
    rationale: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.disposition, ClaimDisposition)
            or not isinstance(self.rationale, str)
            or len(self.rationale) > 2000
            or not self.rationale.strip()
            or "\0" in self.rationale
        ):
            raise ValueError("invalid bounded human claim review")


@dataclass(frozen=True, slots=True)
class RecordedClaimReview:
    scope: ClaimEvidenceScope
    intent: ClaimReviewIntent
    recorded_at: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.scope, ClaimEvidenceScope)
            or not isinstance(self.intent, ClaimReviewIntent)
            or type(self.recorded_at) is not int
            or not 0 < self.recorded_at <= 253_402_300_799
        ):
            raise ValueError("invalid recorded claim review")


@dataclass(frozen=True, slots=True)
class SelectedClaimTrace:
    request_id: str
    claim_id: str
    exhibit_document_id: str
    exhibit_version_id: str
    original_sha256: str
    pdf_page: int
    page_text_sha256: str
    start: int
    end: int
    disposition: ClaimDisposition
    recorded_at: int


@dataclass(frozen=True, slots=True)
class ClaimTraceSnapshot:
    organization_id: str
    matter_id: str
    draft_version_id: str
    inventory_confirmation_id: str
    snapshot_sha256: str
    draft_sha256: str

    @classmethod
    def from_scope(cls, scope: ClaimEvidenceScope) -> ClaimTraceSnapshot:
        return cls(
            scope.organization_id, scope.matter_id, scope.draft_version_id, scope.inventory_confirmation_id,
            scope.binding.snapshot, scope.binding.draft_sha256,
        )


def project_selected_claim_trace(
    snapshot: ClaimTraceSnapshot,
    records: tuple[RecordedClaimReview, ...] | None,
) -> tuple[SelectedClaimTrace, ...] | None:
    """Only for a complete authorized read of the selected snapshot records.

    An unavailable or mixed-snapshot read is not an empty review. This
    projection leaves private rationale and actor identity in the ledger.
    It cannot be used to calculate coverage, support or readiness.
    """
    if records is None or len(records) > 256:
        return None
    seen: set[str] = set()
    rows: list[SelectedClaimTrace] = []
    for record in records:
        s = record.scope
        e = s.binding
        if s.request_id in seen or ClaimTraceSnapshot.from_scope(s) != snapshot:
            return None
        seen.add(s.request_id)
        rows.append(SelectedClaimTrace(
            s.request_id, e.claim_id, s.exhibit_document_id, e.version_id,
            e.original_sha256, e.pdf_page, e.page_text_sha256, e.start, e.end,
            record.intent.disposition, record.recorded_at,
        ))
    return tuple(sorted(rows, key=lambda row: (row.recorded_at, row.request_id)))
