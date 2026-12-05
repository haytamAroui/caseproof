"""Independent, synthetic unit checks for version-bound review currentness."""

from dataclasses import replace

import pytest

from application.litigation.claim_evidence_binding import ClaimEvidenceBinding
from application.litigation.claim_review_freshness import (
    ReviewDependencies,
    ReviewFreshness,
    compare_review_dependencies,
)

BINDING = ClaimEvidenceBinding(
    snapshot="a" * 64,
    draft_sha256="b" * 64,
    claim_id="claim-" + "c" * 24,
    version_id="exhibit-v1",
    original_sha256="d" * 64,
    pdf_page=3,
    page_text_sha256="e" * 64,
    start=1,
    end=27,
)
RECORDED = ReviewDependencies("org", "matter", "draft-v1", "exhibit", "confirmed-1", BINDING)


def test_same_current_dependencies_are_not_a_support_verdict() -> None:
    assert compare_review_dependencies(RECORDED, replace(RECORDED)) is ReviewFreshness.SAME_DEPENDENCIES


@pytest.mark.parametrize("binding", [
    replace(BINDING, snapshot="1" * 64),
    replace(BINDING, draft_sha256="1" * 64),
    replace(BINDING, claim_id="claim-" + "1" * 24),
    replace(BINDING, version_id="exhibit-v2"),
    replace(BINDING, original_sha256="1" * 64),
    replace(BINDING, pdf_page=4),
    replace(BINDING, page_text_sha256="1" * 64),
    replace(BINDING, start=2),
    replace(BINDING, end=28),
])
def test_any_binding_difference_requires_revalidation(binding: ClaimEvidenceBinding) -> None:
    active = replace(RECORDED, binding=binding)
    assert compare_review_dependencies(RECORDED, active) is ReviewFreshness.REVALIDATE
    assert RECORDED.binding == BINDING


@pytest.mark.parametrize("active", [
    replace(RECORDED, draft_version_id="draft-v2"),
    replace(RECORDED, exhibit_document_id="other-exhibit"),
    replace(RECORDED, inventory_confirmation_id="confirmed-2"),
])
def test_new_source_or_confirmation_cannot_inherit_same_text_decision(active: ReviewDependencies) -> None:
    assert compare_review_dependencies(RECORDED, active) is ReviewFreshness.REVALIDATE


@pytest.mark.parametrize("active", [
    None,
    replace(RECORDED, org_id="other-org"),
    replace(RECORDED, matter_id="other-matter"),
    replace(RECORDED, inventory_confirmation_id=""),
])
def test_unavailable_or_out_of_scope_inputs_cannot_compare(active: ReviewDependencies | None) -> None:
    assert compare_review_dependencies(RECORDED, active) is ReviewFreshness.NOT_COMPARABLE


def test_replacement_with_unchanged_word_and_equal_derived_page_text() -> None:
    replacement = replace(BINDING, version_id="exhibit-v2", original_sha256="2" * 64)
    active = replace(RECORDED, binding=replacement)
    assert compare_review_dependencies(RECORDED, active) is ReviewFreshness.REVALIDATE
    assert active.binding.draft_sha256 == RECORDED.binding.draft_sha256
    assert active.binding.page_text_sha256 == RECORDED.binding.page_text_sha256
