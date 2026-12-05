"""Pure dependency comparison for a future durable claim-review read model.

This policy does not load decisions, confer read/write permission, or verify
that any input came from a signed store. Callers must do all three separately.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from application.litigation.claim_evidence_binding import ClaimEvidenceBinding


class ReviewFreshness(StrEnum):
    NOT_COMPARABLE = "not_comparable"
    REVALIDATE = "revalidate"
    SAME_DEPENDENCIES = "same_dependencies"


@dataclass(frozen=True, slots=True)
class ReviewDependencies:
    """Exact dependencies previously verified by a trusted caller."""

    org_id: str
    matter_id: str
    draft_version_id: str
    exhibit_document_id: str
    inventory_confirmation_id: str
    binding: ClaimEvidenceBinding


def compare_review_dependencies(
    recorded: ReviewDependencies, active: ReviewDependencies | None,
) -> ReviewFreshness:
    """Classify versions only, never support, authorization or release state.

    A comparable changed context never overwrites or reuses the old record.
    No current comparison is possible without a fresh, complete input from
    the existing authorized dossier boundary; absence is not a valid match.
    """
    if active is None:
        return ReviewFreshness.NOT_COMPARABLE
    for context in (recorded, active):
        if not all((
            context.org_id, context.matter_id, context.draft_version_id,
            context.exhibit_document_id, context.inventory_confirmation_id,
        )):
            return ReviewFreshness.NOT_COMPARABLE
    if (recorded.org_id, recorded.matter_id) != (active.org_id, active.matter_id):
        return ReviewFreshness.NOT_COMPARABLE
    if recorded != active:
        return ReviewFreshness.REVALIDATE
    return ReviewFreshness.SAME_DEPENDENCIES
