"""Synthetic planning checks; not signed database or concurrency acceptance."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from typing import Any

import pytest

from application.litigation.exhibit_replacement_plan import (
    ActiveBundle,
    ReplacementPlan,
    ReservedExhibit,
    SourceVersion,
    plan_exhibit_replacement,
)

# Original parser and content validation are outside this planner; these bytes
# stand in for readback from one already validated reservation.
READBACK = b"synthetic immutable readback"
EXHIBIT = SourceVersion("contract", "prev", "exhibit", sha256(READBACK).hexdigest(), len(READBACK), "application/pdf")
DRAFT = SourceVersion("word", "draft", "draft", "b" * 64, 42, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
OTHER = replace(EXHIBIT, document_id="routing", version_id="other")
BUNDLE = ActiveBundle("org", "case", "confirmation", (DRAFT, EXHIBIT, OTHER))
RESERVATION = ReservedExhibit("org", "case", replace(EXHIBIT, version_id="new"))
ACTIVATED = frozenset({"draft", "prev", "other", "historical"})


def _plan(**overrides: Any) -> ReplacementPlan:
    args: dict[str, Any] = {
        "expected": BUNDLE,
        "locked_current": BUNDLE,
        "previous_version_id": "prev",
        "reservation": RESERVATION,
        "activated_version_ids": ACTIVATED,
        "signed_readback": READBACK,
    }
    args.update(overrides)
    return plan_exhibit_replacement(**args)


def test_same_bytes_are_a_new_version_and_never_carry_review() -> None:
    plan = _plan()
    assert plan.previous is EXHIBIT
    assert plan.next_active_sources == (DRAFT, RESERVATION.source, OTHER)
    assert plan.previous.sha256 == plan.replacement.sha256
    assert plan.requires_inventory_confirmation is True
    assert plan.transfers_prior_reviews is False
    assert BUNDLE.sources == (DRAFT, EXHIBIT, OTHER)


@pytest.mark.parametrize("changes", [
    {"locked_current": replace(BUNDLE, confirmation_id="new-confirmation")},
    {"locked_current": replace(BUNDLE, sources=(DRAFT, EXHIBIT, replace(OTHER, version_id="changed")))},
    {"reservation": replace(RESERVATION, org_id="other-org")},
    {"reservation": replace(RESERVATION, matter_id="other-matter")},
])
def test_never_plans_across_a_scope_or_bundle_change(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="stale"):
        _plan(**changes)


@pytest.mark.parametrize("source", [
    replace(RESERVATION.source, document_id="routing"),
    replace(RESERVATION.source, version_id="other"),
    replace(RESERVATION.source, version_id="historical"),
    replace(RESERVATION.source, role="inventory"),
    replace(RESERVATION.source, media_type="text/plain"),
])
def test_never_reuses_history_or_changes_document_or_role(source: SourceVersion) -> None:
    with pytest.raises(ValueError, match="reservation"):
        _plan(reservation=replace(RESERVATION, source=source))


def test_wrong_readback_bytes_reject_even_at_equal_length() -> None:
    with pytest.raises(ValueError, match="readback"):
        _plan(signed_readback=b"x" * len(READBACK))


def test_partial_or_duplicate_catalogue_never_looks_current() -> None:
    duplicate = replace(BUNDLE, sources=(*BUNDLE.sources, replace(EXHIBIT, version_id="historical")))
    with pytest.raises(ValueError, match="catalogue"):
        _plan(expected=duplicate, locked_current=duplicate)
    with pytest.raises(ValueError, match="catalogue"):
        _plan(activated_version_ids=ACTIVATED - {"prev"})


def test_draft_never_uses_exhibit_replacement() -> None:
    with pytest.raises(ValueError, match="active PDF exhibit"):
        _plan(previous_version_id="draft")

def test_replacement_cannot_exceed_existing_source_size_envelope() -> None:
    from application.capacity_envelope import MAX_SOURCE_BYTES

    oversized = replace(RESERVATION.source, byte_length=MAX_SOURCE_BYTES + 1)
    with pytest.raises(ValueError, match="readback"):
        _plan(reservation=replace(RESERVATION, source=oversized))
