"""Priority-gated Decision-1 runner and non-authoritative 4-class display mapping.

Disabled by default (``enable_targeted_decision1=False``). Automated Decision-1
invocation may run ONLY on high-priority eligible items with a verified pinned
source, strictly capped by an atomic server-side ``AtomicCallBudget``, and NEVER
on pure Tier-1 page errors, unreadable scans, missing articles, or uncited claims.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from application.litigation.legal_model_pipeline import (
    CallStage,
    Payload,
    ProviderCall,
    run_legal_review,
)
from application.litigation.legal_model_review import LegalReviewInput
from application.litigation.luna_multipass_orchestrator import (
    AtomicCallBudget,
    ConsentRevokedError,
    IndexedParagraph,
    anchored_claim_id,
    combine_tier1_and_ai_advisory,
    quote_omits_qualifier,
    resolve_claim_tier1_context,
)

PriorityLevel = Literal["high", "normal", "skip"]
DisplayCategory = Literal[
    "no_anomaly_flagged",
    "partially_supported_lead",
    "contradicted_or_unsupported_lead",
    "insufficient_evidence",
    "not_evaluated",
]

_HIGH_PRIORITY_KINDS: frozenset[str] = frozenset({"legal_reasoning", "dispositive"})
_INSUFFICIENT_REASONS: frozenset[str] = frozenset(
    {
        "insufficient_context",
        "uncertain_source_relevance",
        "missing_source_context",
        "unavailable_pinned_source",
        "unreliable_ocr_or_visual_conflict",
    }
)


@dataclass(frozen=True, slots=True)
class TargetedDecision1Config:
    enable_targeted_decision1: bool = False
    max_targeted_items: int = 8
    include_tier1_rejected_items: bool = False


def classify_decision1_priority(claim: Mapping[str, Any]) -> tuple[PriorityLevel, str]:
    """Deterministically classify whether a Luna queue item merits targeted Decision-1."""
    eligibility = str(claim.get("decision1_eligibility") or "")
    if eligibility == "skipped_tier1_already_caught":
        return "skip", "tier1_already_caught"
    if eligibility in {"blocked_unreliable_source", "blocked_no_verified_source", "uncited_claim_human_review"}:
        return "skip", "insufficient_source"
    if eligibility != "eligible_on_selection":
        return "skip", "not_eligible"

    kind = str(claim.get("claim_kind") or "")
    discovered_by = str(claim.get("discovered_by") or "")
    omits_qualifier = claim.get("quote_omits_paragraph_qualifier") is True

    if omits_qualifier:
        return "skip", "incomplete_qualified_claim"
    if kind in _HIGH_PRIORITY_KINDS or discovered_by == "pass2_omission_recovery":
        return "high", "priority_reasoning_or_omission"
    return "normal", "manual_selection_only"


def project_decision1_display(
    *,
    tier1_finding: Mapping[str, Any],
    decision1_response: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Map v4 Decision-1 response into explicit non-certifying display categories.

    Guarantees:
    - Never certifies or validates a claim (``legal_support_verified = False``).
    - Keeps Tier-1 verdict verbatim and flags any AI vs Tier-1 rejection conflict.
    - Rationale is strictly source-anchored (verbatim ``source_span.quote``), never
      ungrounded generative prose.
    """
    combined = combine_tier1_and_ai_advisory(
        tier1_finding=tier1_finding,
        ai_advisory_response=decision1_response,
    )
    category: DisplayCategory = "not_evaluated"
    anchored_source_quote: str | None = None
    anchored_draft_quote: str | None = None
    reason = ""

    if isinstance(decision1_response, Mapping):
        state = decision1_response.get("state")
        reason = str(decision1_response.get("reason") or "")
        advisory = decision1_response.get("advisory")
        if state == "advisory_only" and isinstance(advisory, Mapping):
            disp = str(advisory.get("disposition") or "")
            src_span = advisory.get("source_span")
            draft_span = advisory.get("draft_span")
            if isinstance(src_span, Mapping) and isinstance(src_span.get("quote"), str):
                anchored_source_quote = src_span["quote"]
            if isinstance(draft_span, Mapping) and isinstance(draft_span.get("quote"), str):
                anchored_draft_quote = draft_span["quote"]
            if disp == "no_issue_suggested":
                category = "no_anomaly_flagged"
            elif disp == "possible_overstatement":
                category = "partially_supported_lead"
            elif disp == "possibly_unsupported":
                category = "contradicted_or_unsupported_lead"
        elif state == "not_evaluated" and reason in _INSUFFICIENT_REASONS:
            category = "insufficient_evidence"

    return {
        "display_category": category,
        "reason": reason or combined["ai_disposition"] or "not_evaluated",
        "anchored_draft_quote": anchored_draft_quote,
        "anchored_source_quote": anchored_source_quote,
        "tier1_projection": combined,
        "tier1_override_permitted": False,
        "legal_support_verified": False,
        "release_authorized": False,
    }


def _source_bound_quote(
    queue: Mapping[str, Any], claim: Mapping[str, Any], frozen_report: Mapping[str, Any]
) -> str | None:
    """Recheck the trusted queue selection against this frozen report before any model dispatch."""
    if any(
        not isinstance(queue.get(k), str) or not queue[k] or queue[k] != frozen_report.get(k)
        for k in ("case_id", "brief_id", "snapshot_hash")
    ):
        return None
    if (
        claim.get("snapshot_hash") != queue["snapshot_hash"]
        or claim.get("brief_id") != queue["brief_id"]
        or not isinstance(queue.get("draft_sha256"), str)
        or claim.get("draft_sha256") != queue["draft_sha256"]
    ):
        return None
    quote, text = claim.get("exact_quote"), claim.get("containing_paragraph")
    ref = claim.get("invoked_reference_raw")
    start, end = claim.get("start"), claim.get("end")
    ordinal, part = claim.get("paragraph_ordinal"), claim.get("part")
    if (
        not isinstance(quote, str)
        or not isinstance(text, str)
        or not isinstance(ref, str)
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(text)
        or text[start:end] != quote
        or quote_omits_qualifier(text, start, end)
        or text.find(quote) != start
        or text.find(quote, start + 1) != -1
        or type(ordinal) is not int
        or not isinstance(part, str)
        or not part
    ):
        return None
    try:
        para = IndexedParagraph(ordinal, text, part, region_start=claim.get("paragraph_region_start"))
    except ValueError:
        return None
    if claim.get("paragraph_sha256") != para.text_sha256:
        return None
    context, eligibility = resolve_claim_tier1_context(
        paragraph=para,
        claim_start=start,
        claim_end=end,
        invoked_reference_raw=ref,
        frozen_report=frozen_report,
    )
    if eligibility != "eligible_on_selection" or context != claim.get("tier1_context"):
        return None
    if claim.get("queue_item_id") != anchored_claim_id(
        case_id=queue["case_id"], brief_id=queue["brief_id"], draft_sha256=queue["draft_sha256"], claim=claim
    ):
        return None
    return quote


class _StageBudgetExhausted(RuntimeError):
    """Internal sentinel halting Decision-1 before an unbudgeted external call."""


def run_targeted_decision1(
    *,
    queue: Mapping[str, Any],
    frozen_report: Mapping[str, Any],
    config: TargetedDecision1Config,
    call_budget: AtomicCallBudget,
    extract: ProviderCall,
    decide: ProviderCall,
    authorize_before_call: Callable[[str, CallStage], None] | None = None,
) -> dict[str, Any]:
    """Run priority-gated Decision-1 on high-priority eligible queue items.

    When ``config.enable_targeted_decision1`` is False (default), makes zero calls
    and keeps every item at ``ui_status = "no_ai_advice"``.
    """
    # Retain the public argument for existing benchmark callers. Extraction
    # already happened in Luna; the verified span is the only permitted input.
    del extract
    claims = queue.get("claims", [])
    if not isinstance(claims, list):
        raise ValueError("invalid Luna queue claims list")
    legal = frozen_report.get("legal_check")
    legal_rows = legal.get("rows", []) if isinstance(legal, Mapping) else []
    legal_by_ref = {
        str(r["reference_id"]): r
        for r in legal_rows
        if isinstance(r, Mapping) and isinstance(r.get("reference_id"), str)
    }
    pack_sha = str(legal.get("corpus_pack_sha256") or "") if isinstance(legal, Mapping) else ""
    case_id = str(queue.get("case_id") or "")
    brief_id = str(queue.get("brief_id") or "")
    snapshot_hash = str(queue.get("snapshot_hash") or "")
    destination = str(queue.get("destination") or "")

    results: list[dict[str, Any]] = []
    evaluated = 0
    skipped_policy = 0
    skipped_budget = 0
    interrupted_consent = 0

    for claim in claims:
        if not isinstance(claim, Mapping):
            continue
        qid = str(claim.get("queue_item_id") or "")
        priority, reason = classify_decision1_priority(claim)
        tier1_ctx = claim.get("tier1_context")
        ref_id = str(tier1_ctx.get("reference_id") or "") if isinstance(tier1_ctx, Mapping) else ""
        legal_row = legal_by_ref.get(ref_id)

        if not config.enable_targeted_decision1:
            skipped_policy += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": "no_ai_advice",
                    "reason": "targeted_automation_disabled_selection_only",
                    "decision1": None,
                    "display": None,
                }
            )
            continue

        if priority != "high" or evaluated >= config.max_targeted_items:
            skipped_policy += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": (
                        "insufficient_source"
                        if reason == "insufficient_source"
                        else "skipped_tier1_caught"
                        if reason == "tier1_already_caught"
                        else "no_ai_advice"
                    ),
                    "reason": reason if evaluated < config.max_targeted_items else "item_cap_reached",
                    "decision1": None,
                    "display": None,
                }
            )
            continue

        if legal_row is None or not pack_sha:
            skipped_policy += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": "insufficient_source",
                    "reason": "verified_legal_source_missing",
                    "decision1": None,
                    "display": None,
                }
            )
            continue

        if legal_row.get("status") == "FAIL" and not config.include_tier1_rejected_items:
            skipped_policy += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": "skipped_tier1_caught",
                    "reason": "tier1_rejection_already_established",
                    "decision1": None,
                    "display": project_decision1_display(
                        tier1_finding=legal_row,
                        decision1_response=None,
                    ),
                }
            )
            continue

        draft_ctx = _source_bound_quote(queue, claim, frozen_report)
        article_text = str(legal_row.get("article_excerpt") or "")
        article_sha = str(legal_row.get("source_sha256") or "")
        if not draft_ctx or not article_text.strip() or not article_sha:
            skipped_policy += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": "insufficient_source",
                    "reason": "pinned_source_incomplete",
                    "decision1": None,
                    "display": None,
                }
            )
            continue

        review_input = LegalReviewInput(
            case_id=case_id,
            brief_id=brief_id,
            snapshot_hash=snapshot_hash,
            reference_id=ref_id,
            draft_context=draft_ctx,
            article_text=article_text,
            article_text_sha256=article_sha,
            corpus_pack_sha256=pack_sha,
            destination=destination,
        )

        def _before_stage(stage: CallStage, *, _ref: str = ref_id) -> None:
            if stage == "extraction":
                return
            if authorize_before_call is not None:
                authorize_before_call(_ref, stage)
            stage_key = f"decision1_{stage}"
            if not call_budget.reserve(stage_key):
                raise _StageBudgetExhausted(stage_key)

        try:
            decision_res: Payload = run_legal_review(
                review_input,
                extract=lambda data: {"claim_quote": data["draft_context"].strip()},
                decide=decide,
                before_call=_before_stage,
            )
        except _StageBudgetExhausted:
            skipped_budget += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": "no_ai_advice",
                    "reason": "budget_exhausted",
                    "decision1": None,
                    "display": None,
                }
            )
            continue
        except ConsentRevokedError:
            interrupted_consent += 1
            results.append(
                {
                    "queue_item_id": qid,
                    "priority": priority,
                    "ui_status": "no_ai_advice",
                    "reason": "consent_revoked",
                    "decision1": None,
                    "display": None,
                }
            )
            break

        evaluated += 1
        display = project_decision1_display(
            tier1_finding=legal_row,
            decision1_response=decision_res,
        )
        results.append(
            {
                "queue_item_id": qid,
                "reference_id": ref_id,
                "priority": priority,
                "ui_status": (
                    "advisory_available"
                    if decision_res.get("state") == "advisory_only"
                    else "insufficient_source"
                    if display["display_category"] == "insufficient_evidence"
                    else "no_ai_advice"
                ),
                "reason": display["reason"],
                "decision1": decision_res,
                "display": display,
            }
        )

    return {
        "schema": "caseproof-targeted-decision1-v1",
        "snapshot_hash": snapshot_hash,
        "brief_id": brief_id,
        "enable_targeted_decision1": config.enable_targeted_decision1,
        "evaluated_count": evaluated,
        "skipped_policy_count": skipped_policy,
        "skipped_budget_count": skipped_budget,
        "interrupted_consent_count": interrupted_consent,
        "budget": call_budget.snapshot(),
        "items": results,
        "authority_boundaries": {
            "tier1_mutated": False,
            "tier1_override_permitted": False,
            "legal_support_verified": False,
            "release_authorized": False,
        },
    }
