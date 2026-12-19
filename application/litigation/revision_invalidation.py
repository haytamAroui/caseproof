"""Deterministic Word-reimport invalidation ledger for AI advice and human decisions.

Invalidation originates exclusively from a Word reimport creating a new snapshot —
never from a signed export (which freezes the prior revision). On a new revision:
- The deterministic engine rechecks automatically;
- Luna NEVER restarts automatically (``auto_rerun_triggered = False``);
- Zero previous AI advisories carry over as active on the new revision
  (``carryover_permitted = False``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from application.litigation.luna_multipass_orchestrator import IndexedParagraph

INVALIDATION_SCHEMA = "caseproof-revision-invalidation-v1"

InvalidationReason = Literal[
    "paragraph_text_changed",
    "paragraph_removed",
    "linked_source_changed",
    "tier1_verdict_changed",
    "unchanged_requires_explicit_rerun",
]


def _source_hashes_from_report(report: Mapping[str, Any]) -> dict[str, tuple[str | None, str | None]]:
    """Map reference_id -> (source_sha256, tier1_status) from a frozen Tier-1 report."""
    index: dict[str, tuple[str | None, str | None]] = {}
    legal = report.get("legal_check")
    if isinstance(legal, Mapping):
        for row in legal.get("rows", []):
            if isinstance(row, Mapping) and isinstance(row.get("reference_id"), str):
                sha = row.get("source_sha256")
                status = row.get("status")
                index[row["reference_id"]] = (
                    sha if isinstance(sha, str) else None,
                    str(status) if status is not None else None,
                )
    findings = report.get("findings")
    if isinstance(findings, Sequence):
        for finding in findings:
            if isinstance(finding, Mapping) and isinstance(finding.get("reference_id"), str):
                ref_id = finding["reference_id"]
                if ref_id in index:
                    continue
                sha = finding.get("source_sha256")
                status = finding.get("status") or finding.get("fidelity")
                index[ref_id] = (
                    sha if isinstance(sha, str) else None,
                    str(status) if status is not None else None,
                )
    return index


def _classify_item_invalidation(
    *,
    ordinal: int | None,
    paragraph_sha256: str | None,
    reference_id: str | None,
    old_source_sha256: str | None,
    old_tier1_status: str | None,
    new_by_ordinal: Mapping[int, IndexedParagraph],
    new_hashes_set: frozenset[str],
    new_refs: Mapping[str, tuple[str | None, str | None]],
) -> tuple[InvalidationReason, bool]:
    """Return (reason, content_or_source_mutated)."""
    # 1. Check whether the exact Word paragraph text still exists.
    if ordinal is not None and ordinal in new_by_ordinal:
        if paragraph_sha256 and new_by_ordinal[ordinal].text_sha256 != paragraph_sha256:
            return "paragraph_text_changed", True
    elif paragraph_sha256 and paragraph_sha256 not in new_hashes_set:
        return "paragraph_removed", True

    # 2. Check whether the linked exhibit/corpus source or Tier-1 status changed.
    if reference_id:
        new_ref = new_refs.get(reference_id)
        if new_ref is None:
            if old_source_sha256 is not None:
                return "linked_source_changed", True
            if old_tier1_status is not None:
                return "tier1_verdict_changed", True
        else:
            new_sha, new_status = new_ref
            if old_source_sha256 != new_sha:
                return "linked_source_changed", True
            if old_tier1_status is not None and new_status != old_tier1_status:
                return "tier1_verdict_changed", True

    return "unchanged_requires_explicit_rerun", False


def build_revision_invalidation_ledger(
    *,
    previous_snapshot_hash: str,
    previous_brief_id: str,
    new_snapshot_hash: str,
    new_brief_id: str,
    new_draft_sha256: str,
    new_paragraphs: Sequence[IndexedParagraph],
    new_frozen_report: Mapping[str, Any],
    previous_luna_queue: Mapping[str, Any] | None = None,
    previous_decision1_advisories: Sequence[Mapping[str, Any]] = (),
    previous_human_decisions: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Compute strict invalidation ledger after Word reimport creates a new revision."""
    if previous_snapshot_hash == new_snapshot_hash and previous_brief_id == new_brief_id:
        raise ValueError("invalidation requires a distinct new revision or snapshot")

    new_by_ordinal = {p.ordinal: p for p in new_paragraphs}
    new_hashes_set = frozenset(p.text_sha256 for p in new_paragraphs)
    new_refs = _source_hashes_from_report(new_frozen_report)

    invalidated_luna_items: list[dict[str, Any]] = []
    if isinstance(previous_luna_queue, Mapping):
        for item in previous_luna_queue.get("claims", []):
            if not isinstance(item, Mapping):
                continue
            tier1 = item.get("tier1_context")
            ref_id = str(tier1["reference_id"]) if isinstance(tier1, Mapping) and isinstance(tier1.get("reference_id"), str) else None
            old_src = str(tier1["source_sha256"]) if isinstance(tier1, Mapping) and isinstance(tier1.get("source_sha256"), str) else None
            old_status = str(tier1["tier1_status"]) if isinstance(tier1, Mapping) and tier1.get("tier1_status") is not None else None
            ordinal = item.get("paragraph_ordinal") if type(item.get("paragraph_ordinal")) is int else None
            para_sha = item.get("paragraph_sha256") if isinstance(item.get("paragraph_sha256"), str) else None
            reason, mutated = _classify_item_invalidation(
                ordinal=ordinal,
                paragraph_sha256=para_sha,
                reference_id=ref_id,
                old_source_sha256=old_src,
                old_tier1_status=old_status,
                new_by_ordinal=new_by_ordinal,
                new_hashes_set=new_hashes_set,
                new_refs=new_refs,
            )
            invalidated_luna_items.append(
                {
                    "queue_item_id": item.get("queue_item_id"),
                    "previous_snapshot_hash": previous_snapshot_hash,
                    "paragraph_ordinal": ordinal,
                    "reference_id": ref_id,
                    "valid_on_new_revision": False,
                    "content_or_source_changed": mutated,
                    "reason": reason,
                }
            )

    invalidated_advisories: list[dict[str, Any]] = []
    for adv in previous_decision1_advisories:
        if not isinstance(adv, Mapping):
            continue
        ref_id = str(adv["reference_id"]) if isinstance(adv.get("reference_id"), str) else None
        old_src = str(adv["article_text_sha256"]) if isinstance(adv.get("article_text_sha256"), str) else None
        if old_src is None and isinstance(adv.get("exhibit_source_sha256"), str):
            old_src = str(adv["exhibit_source_sha256"])
        ordinal = adv.get("paragraph_ordinal") if type(adv.get("paragraph_ordinal")) is int else None
        para_sha = adv.get("paragraph_sha256") if isinstance(adv.get("paragraph_sha256"), str) else None
        old_status = str(adv["tier1_status"]) if adv.get("tier1_status") is not None else None
        reason, mutated = _classify_item_invalidation(
            ordinal=ordinal,
            paragraph_sha256=para_sha,
            reference_id=ref_id,
            old_source_sha256=old_src,
            old_tier1_status=old_status,
            new_by_ordinal=new_by_ordinal,
            new_hashes_set=new_hashes_set,
            new_refs=new_refs,
        )
        invalidated_advisories.append(
            {
                "reference_id": ref_id,
                "previous_snapshot_hash": previous_snapshot_hash,
                "valid_on_new_revision": False,
                "content_or_source_changed": mutated,
                "reason": reason,
            }
        )

    invalidated_human: list[dict[str, Any]] = []
    for decision in previous_human_decisions:
        if not isinstance(decision, Mapping):
            continue
        ref_id = str(decision["reference_id"]) if isinstance(decision.get("reference_id"), str) else None
        old_src = str(decision["source_sha256"]) if isinstance(decision.get("source_sha256"), str) else None
        old_status = str(decision["machine_status"]) if decision.get("machine_status") is not None else None
        ordinal = decision.get("paragraph_ordinal") if type(decision.get("paragraph_ordinal")) is int else None
        para_sha = decision.get("paragraph_sha256") if isinstance(decision.get("paragraph_sha256"), str) else None
        reason, mutated = _classify_item_invalidation(
            ordinal=ordinal,
            paragraph_sha256=para_sha,
            reference_id=ref_id,
            old_source_sha256=old_src,
            old_tier1_status=old_status,
            new_by_ordinal=new_by_ordinal,
            new_hashes_set=new_hashes_set,
            new_refs=new_refs,
        )
        invalidated_human.append(
            {
                "reference_id": ref_id,
                "decision_id": decision.get("request_id") or decision.get("decision_id"),
                "previous_snapshot_hash": previous_snapshot_hash,
                "valid_on_new_revision": False,
                "content_or_source_changed": mutated,
                "reason": reason,
            }
        )

    return {
        "schema": INVALIDATION_SCHEMA,
        "trigger": "word_reimport",
        "previous_brief_id": previous_brief_id,
        "previous_snapshot_hash": previous_snapshot_hash,
        "new_brief_id": new_brief_id,
        "new_snapshot_hash": new_snapshot_hash,
        "new_draft_sha256": new_draft_sha256,
        "carryover_permitted": False,
        "auto_rerun_triggered": False,
        "explicit_user_action_required": True,
        "invalidated_luna_items": invalidated_luna_items,
        "invalidated_decision1_advisories": invalidated_advisories,
        "invalidated_human_decisions": invalidated_human,
        "summary": {
            "luna_items_invalidated": len(invalidated_luna_items),
            "luna_items_mutated": sum(1 for x in invalidated_luna_items if x["content_or_source_changed"]),
            "advisories_invalidated": len(invalidated_advisories),
            "human_decisions_invalidated": len(invalidated_human),
            "active_carried_over_count": 0,
        },
    }
