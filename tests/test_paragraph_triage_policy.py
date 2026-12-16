"""Offline policy checks using synthetic Word paragraphs, never live authorization."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from docx import Document

from application.litigation.paragraph_triage_policy import (
    ParagraphReviewScope,
    ParagraphReviewState,
    ParagraphTriage,
    ParagraphTriageDecision,
    ParagraphWritePlan,
    assess_paragraph_review,
    plan_paragraph_write,
)
from infrastructure.parsers.docx_paragraph_review_anchor import resolve_paragraph_review_anchor


def _scope(text: str = "Stuk bij de conclusies.") -> ParagraphReviewScope:
    document = Document()
    document.add_paragraph(text)
    document.add_paragraph(text)
    stream = BytesIO()
    document.save(stream)
    payload = stream.getvalue()
    anchor = resolve_paragraph_review_anchor(
        payload, snapshot_sha256="a" * 64, draft_version_id=uuid4(),
        expected_draft_sha256=sha256(payload).hexdigest(), ordinal=1,
    )
    return ParagraphReviewScope(
        uuid4(), uuid4(), anchor.snapshot_sha256, anchor.draft_version_id,
        anchor.draft_sha256, anchor.part, anchor.ordinal, anchor.text_sha256, anchor.profile,
    )


@pytest.mark.parametrize("line", ["Aucun argument dans ce titre.", "Titel zonder bewering."])
def test_empty_machine_review_stays_unreviewed_until_explicit_human_record(line: str) -> None:
    scope = _scope(line)
    assert assess_paragraph_review(scope, None) is ParagraphReviewState.UNREVIEWED
    decision = ParagraphTriageDecision(uuid4(), uuid4(), scope, ParagraphTriage.NO_MATERIAL_ASSERTION)
    assert assess_paragraph_review(scope, decision) is ParagraphReviewState.HUMAN_NO_MATERIAL_ASSERTION
    needs_evidence = replace(decision, disposition=ParagraphTriage.CLAIM_REVIEW_REQUIRED)
    assert assess_paragraph_review(scope, needs_evidence) is ParagraphReviewState.HUMAN_CLAIM_REVIEW_REQUIRED


@pytest.mark.parametrize("field,value", [
    ("snapshot_sha256", "b" * 64), ("draft_version_id", uuid4()),
    ("draft_sha256", "c" * 64), ("text_sha256", "d" * 64),
])
def test_changed_frozen_dependency_denies_even_exact_retry(field: str, value: str | UUID) -> None:
    scope = _scope()
    decision = ParagraphTriageDecision(uuid4(), uuid4(), scope, ParagraphTriage.NO_MATERIAL_ASSERTION)
    changed = replace(scope, **{field: value})
    assert assess_paragraph_review(changed, decision) is ParagraphReviewState.RECHECK_REQUIRED
    assert plan_paragraph_write(changed, decision.reviewer_id, decision, decision) is ParagraphWritePlan.REJECT_SCOPE


@pytest.mark.parametrize("field,value", [("organization_id", uuid4()), ("matter_id", uuid4()), ("ordinal", 2)])
def test_wrong_matter_or_identical_neighbor_does_not_expose_decision(field: str, value: UUID | int) -> None:
    scope = _scope()
    decision = ParagraphTriageDecision(uuid4(), uuid4(), scope, ParagraphTriage.NO_MATERIAL_ASSERTION)
    foreign = replace(scope, **{field: value})
    assert assess_paragraph_review(foreign, decision) is ParagraphReviewState.UNAVAILABLE
    assert plan_paragraph_write(foreign, decision.reviewer_id, decision, decision) is ParagraphWritePlan.REJECT_SCOPE


def test_write_retry_protects_actor_and_request_contents() -> None:
    scope = _scope()
    decision = ParagraphTriageDecision(uuid4(), uuid4(), scope, ParagraphTriage.CLAIM_REVIEW_REQUIRED)
    actor = decision.reviewer_id
    assert plan_paragraph_write(scope, actor, decision, None) is ParagraphWritePlan.APPEND
    assert plan_paragraph_write(scope, actor, decision, decision) is ParagraphWritePlan.RETURN_IDENTICAL
    assert plan_paragraph_write(scope, None, decision, decision) is ParagraphWritePlan.REJECT_SCOPE
    assert plan_paragraph_write(scope, uuid4(), decision, decision) is ParagraphWritePlan.REJECT_SCOPE
    assert plan_paragraph_write(None, actor, decision, decision) is ParagraphWritePlan.REJECT_SCOPE
    assert assess_paragraph_review(None, decision) is ParagraphReviewState.UNAVAILABLE
    changed = replace(decision, disposition=ParagraphTriage.NO_MATERIAL_ASSERTION)
    assert plan_paragraph_write(scope, actor, changed, decision) is ParagraphWritePlan.CONFLICT


@pytest.mark.parametrize("updates", [
    {"ordinal": True}, {"ordinal": 0}, {"ordinal": 257}, {"draft_sha256": "A" * 64},
    {"organization_id": UUID(int=0)}, {"profile": "later_profile"},
    {"part": "word/footnotes.xml"},
])
def test_invalid_or_unsupported_locator_cannot_shape_a_candidate(updates: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="invalid bounded paragraph scope"):
        replace(_scope(), **updates)
