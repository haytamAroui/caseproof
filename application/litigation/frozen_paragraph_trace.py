"""Unmounted projection of an explicitly selected frozen paragraph review scope.

The caller must supply independently verified anchors and a complete,
authorized read of the decision rows for just that selection. No actual
release or signature is created by this projection.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from application.litigation.paragraph_triage_policy import (
    ParagraphReviewScope,
    ParagraphTriage,
    ParagraphTriageDecision,
)


@dataclass(frozen=True, slots=True)
class FrozenParagraphTrace:
    snapshot_sha256: str
    selected_paragraphs: int
    no_material_assertion_recorded: int
    claim_review_required: int
    no_decision_recorded: int
    scope: str = field(init=False, default="selected_paragraphs_only")
    purpose: str = field(init=False, default="human_triage_trace_not_claim_support_or_clearance")


def project_frozen_paragraph_trace(
    anchors: tuple[ParagraphReviewScope, ...],
    decisions: tuple[ParagraphTriageDecision, ...] | None,
) -> FrozenParagraphTrace | None:
    """Refuse mixed or ambiguous scopes; None is unavailable, not zero.

    Full-document coverage and signatures cannot be recovered from these
    records. The projection deliberately does not emit actor IDs, paragraph
    text, paragraph hashes, per-paragraph locators, or prior decision rows.
    """
    if not 1 <= len(anchors) <= 256 or decisions is None or len(decisions) > len(anchors):
        return None
    first = anchors[0]
    by_locator: dict[tuple[str, int], ParagraphReviewScope] = {}
    for anchor in anchors:
        key = (anchor.part, anchor.ordinal)
        if (
            anchor.organization_id != first.organization_id
            or anchor.matter_id != first.matter_id
            or anchor.snapshot_sha256 != first.snapshot_sha256
            or anchor.draft_version_id != first.draft_version_id
            or anchor.draft_sha256 != first.draft_sha256
            or anchor.profile != first.profile
            or key in by_locator
        ):
            return None
        by_locator[key] = anchor

    seen: set[tuple[str, int]] = set()
    request_ids: set[UUID] = set()
    no_assertion = 0
    needs_claim_review = 0
    for decision in decisions:
        key = (decision.scope.part, decision.scope.ordinal)
        if key in seen or decision.request_id in request_ids or by_locator.get(key) != decision.scope:
            return None
        seen.add(key)
        request_ids.add(decision.request_id)
        if decision.disposition is ParagraphTriage.NO_MATERIAL_ASSERTION:
            no_assertion += 1
        else:
            needs_claim_review += 1
    return FrozenParagraphTrace(
        first.snapshot_sha256,
        len(anchors),
        no_assertion,
        needs_claim_review,
        len(anchors) - len(seen),
    )
