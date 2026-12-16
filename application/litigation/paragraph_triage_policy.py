"""Unmounted policy for version-bound paragraph triage.

The trusted transaction must resolve authorization and reconstruct the DOCX
locator before invoking this policy. No caller-supplied scope proves either.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

_SHA256 = re.compile(r"[0-9a-f]{64}")
_BODY = "word/document.xml"
_PROFILE = "caseproof-main-plain-paragraph-v1"


class ParagraphTriage(StrEnum):
    NO_MATERIAL_ASSERTION = "no_material_assertion"
    CLAIM_REVIEW_REQUIRED = "claim_review_required"


class ParagraphReviewState(StrEnum):
    UNAVAILABLE = "unavailable"
    UNREVIEWED = "unreviewed"
    RECHECK_REQUIRED = "recheck_required"
    HUMAN_NO_MATERIAL_ASSERTION = "human_no_material_assertion"
    HUMAN_CLAIM_REVIEW_REQUIRED = "human_claim_review_required"


@dataclass(frozen=True, slots=True)
class ParagraphReviewScope:
    organization_id: UUID
    matter_id: UUID
    snapshot_sha256: str
    draft_version_id: UUID
    draft_sha256: str
    part: str
    ordinal: int
    text_sha256: str
    profile: str

    def __post_init__(self) -> None:
        if (
            any(not isinstance(value, UUID) or value.int == 0 for value in (
                self.organization_id, self.matter_id, self.draft_version_id,
            ))
            or any(not isinstance(value, str) or not _SHA256.fullmatch(value) for value in (
                self.snapshot_sha256, self.draft_sha256, self.text_sha256,
            ))
            or self.part != _BODY
            or self.profile != _PROFILE
            or type(self.ordinal) is not int
            or not 1 <= self.ordinal <= 256
        ):
            raise ValueError("invalid bounded paragraph scope")


@dataclass(frozen=True, slots=True)
class ParagraphTriageDecision:
    """Candidate append-only record, not a server receipt or approval."""

    request_id: UUID
    reviewer_id: UUID
    scope: ParagraphReviewScope
    disposition: ParagraphTriage

    def __post_init__(self) -> None:
        if (
            any(not isinstance(value, UUID) or value.int == 0 for value in (self.request_id, self.reviewer_id))
            or not isinstance(self.scope, ParagraphReviewScope)
            or not isinstance(self.disposition, ParagraphTriage)
        ):
            raise ValueError("invalid human paragraph decision")


def assess_paragraph_review(
    active: ParagraphReviewScope | None,
    recorded: ParagraphTriageDecision | None,
) -> ParagraphReviewState:
    """Only for authorized reads; a missing or foreign scope discloses nothing.

    All actual material assertions continue to need a separate claim review.
    Nothing returned by this function approves a pleading or a release.
    """
    if active is None:
        return ParagraphReviewState.UNAVAILABLE
    if recorded is None:
        return ParagraphReviewState.UNREVIEWED
    previous = recorded.scope
    if (
        previous.organization_id != active.organization_id
        or previous.matter_id != active.matter_id
        or previous.part != active.part
        or previous.ordinal != active.ordinal
    ):
        return ParagraphReviewState.UNAVAILABLE
    if previous != active:
        return ParagraphReviewState.RECHECK_REQUIRED
    if recorded.disposition is ParagraphTriage.NO_MATERIAL_ASSERTION:
        return ParagraphReviewState.HUMAN_NO_MATERIAL_ASSERTION
    return ParagraphReviewState.HUMAN_CLAIM_REVIEW_REQUIRED


class ParagraphWritePlan(StrEnum):
    REJECT_SCOPE = "reject_scope"
    CONFLICT = "conflict"
    RETURN_IDENTICAL = "return_identical"
    APPEND = "append"


def plan_paragraph_write(
    active: ParagraphReviewScope | None,
    signed_reviewer_id: UUID | None,
    candidate: ParagraphTriageDecision,
    previous_for_request: ParagraphTriageDecision | None,
) -> ParagraphWritePlan:
    """Call inside a future matter lock, after grants and rights revalidation.

    Request lookup and persistence must occur in that same transaction. The
    plan deliberately cannot acknowledge persistence or grant permission.
    """
    if active is None or active != candidate.scope or signed_reviewer_id != candidate.reviewer_id:
        return ParagraphWritePlan.REJECT_SCOPE
    if previous_for_request is None:
        return ParagraphWritePlan.APPEND
    if previous_for_request == candidate:
        return ParagraphWritePlan.RETURN_IDENTICAL
    return ParagraphWritePlan.CONFLICT
