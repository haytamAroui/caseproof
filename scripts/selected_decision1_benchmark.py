"""Measure Decision-1 on known, explicitly selected synthetic FR/NL claims.

This is not an end-to-end AI discovery run, a signed HTTP acceptance test, or a
test on client material. The actual Word reader, selected-claim binding and
advisory pipeline are used. Only fixture-derived authorization is constructed
locally, and only the Decision-1 verification port can make an external call.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Any
from xml.sax.saxutils import escape

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_pipeline import CallStage, ProviderCall, run_legal_review
from application.litigation.legal_model_review import prepare_legal_review_input
from application.litigation.luna_multipass_orchestrator import (
    AtomicCallBudget,
    BudgetExhaustedError,
    DossierReviewSnapshot,
    MultipassBudget,
    run_luna_multipass_review,
)
from application.litigation.multipass_benchmark import builtin_synthetic_fr_nl_cases
from application.litigation.targeted_decision1_policy import project_decision1_display
from apps.api.dossier_selected_claim import SelectionUnavailable, frozen_source, rebound_quote
from apps.api.requesty_multipass_adapter import extract_indexed_paragraphs
from scripts.synthetic_docx_corpus import W, build_docx

_DESTINATION = "Requesty EU / Azure France Central"
_FIXTURE_CALLER = "synthetic-benchmark-caller"


def _fixture_selection(
    *, paragraphs: tuple[str, ...], report: dict[str, Any]
) -> tuple[bytes, dict[str, Any]]:
    (text,) = paragraphs
    word = build_docx(
        {
            "word/document.xml": (
                f'<w:document xmlns:w="{W}"><w:body>'
                f"<w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p>"
                "</w:body></w:document>"
            )
        }
    )
    indexed, unscanned = extract_indexed_paragraphs(word)
    if len(indexed) != 1 or unscanned:
        raise SelectionUnavailable
    (row,) = report["legal_check"]["rows"]
    local_meter = AtomicCallBudget(1)
    queue = run_luna_multipass_review(
        DossierReviewSnapshot(
            case_id=report["case_id"],
            brief_id=report["brief_id"],
            snapshot_hash=report["snapshot_hash"],
            draft_sha256=hashlib.sha256(word).hexdigest(),
            paragraphs=indexed,
            unscanned_parts=(),
            frozen_report=report,
            destination=_DESTINATION,
            model="synthetic-preselected-claim",
        ),
        budget=MultipassBudget(max_calls_total=1, max_pass1_calls=1, max_pass2_calls=0, enable_pass2=False),
        call_budget=local_meter,
        pass1_extract=lambda _: {
            "claims": [
                {
                    "paragraph_ordinal": 1,
                    "exact_quote": text,
                    "invoked_reference_raw": row["citation"],
                    "claim_kind": "legal_reasoning",
                }
            ]
        },
    )
    if len(queue["claims"]) != 1:
        raise SelectionUnavailable
    return word, queue["claims"][0]


def run_selected_decision1_probes(
    *, call_ceiling: int, decide: ProviderCall, transport_budget: AtomicCallBudget | None = None
) -> dict[str, Any]:
    """Six deterministic candidate selections, one verification reservation each, never a retry."""
    started = perf_counter()
    meter = AtomicCallBudget(call_ceiling)
    counts: Counter[str] = Counter()
    pairs: list[dict[str, Any]] = []
    halted = False
    for case in builtin_synthetic_fr_nl_cases():
        if case.kind != "reasoning_probe":
            continue
        result: dict[str, Any] = {
            "case_id": case.case_id,
            "language": case.language,
            "expected_signal": case.expected_advice,
        }
        pairs.append(result)

        def finish(status: str, reason: str, *, row: dict[str, Any] = result) -> None:
            counts[status] += 1
            row.update(status=status, reason=reason)

        if halted:
            finish("not_dispatched", "previous_provider_outcome_unknown")
            continue
        report = {**case.frozen_report, "case_id": case.case_id, "brief_id": f"{case.case_id}-brief"}
        try:
            word, item = _fixture_selection(paragraphs=case.paragraphs, report=report)
            qid: str = item["queue_item_id"]
            quote = rebound_quote(item, word, report, qid)
            if (
                item.get("decision1_eligibility") != "eligible_on_selection"
                or item.get("quote_omits_paragraph_qualifier") is not False
            ):
                raise SelectionUnavailable
            source = frozen_source(item, report, "law", item["tier1_context"]["reference_id"])
            if source.get("status") != "PASS":
                raise SelectionUnavailable
            # This release has no effect outside the process. CLI authorization
            # for the disclosed synthetic fixture is checked before invoking us.
            now = datetime.now(UTC)
            release = ContentRelease(
                case_id=case.case_id,
                brief_id=report["brief_id"],
                snapshot_hash=report["snapshot_hash"],
                destination=_DESTINATION,
                caller_digest=hashlib.sha256(_FIXTURE_CALLER.encode()).hexdigest(),
                expires_at=now + timedelta(seconds=60),
                reference_id=qid,
            )
            scoped = {
                **report,
                "legal_check": {
                    **report["legal_check"],
                    "rows": [{**source, "reference_id": qid, "draft_context": quote}],
                },
            }
            context = prepare_legal_review_input(
                report=scoped,
                reference_id=qid,
                bearer=_FIXTURE_CALLER,
                release=release,
                destination=_DESTINATION,
                now=now,
            )
        except (ValueError, KeyError, TypeError):
            finish("not_dispatched", "fixture_selection_or_frozen_source_unavailable")
            continue

        def before_call(stage: CallStage) -> None:
            if stage != "verification":
                return
            if (
                transport_budget is not None
                and transport_budget.snapshot()["remaining"] <= 0
                or not meter.reserve("selected_decision1_verification")
            ):
                raise BudgetExhaustedError("selected Decision-1 benchmark ceiling")

        def exact_selection(_: dict[str, Any], *, selected: str = quote) -> dict[str, Any]:
            return {"claim_quote": selected.strip()}

        try:
            advisory = run_legal_review(
                context,
                extract=exact_selection,
                decide=decide,
                before_call=before_call,
            )
        except BudgetExhaustedError:
            finish("not_dispatched", "budget_exhausted")
            continue

        display = project_decision1_display(tier1_finding=source, decision1_response=advisory)
        reason = str(advisory.get("reason") or "")
        verdict = advisory.get("advisory", {}).get("disposition")
        if advisory.get("state") == "advisory_only":
            finish("advisory", verdict)
            observed = display["display_category"]
            if verdict in {"possible_overstatement", "possibly_unsupported"}:
                observed = "contradicted_or_unsupported_lead"
        elif reason == "insufficient_context":
            finish("abstained", reason)
            observed = "insufficient_evidence"
        elif reason == "uncertain_source_relevance":
            finish("unevaluable", reason)
            observed = None
        elif reason in {"verifier_unavailable", "invalid_verifier_response", "invalid_source_anchor"}:
            finish("provider_error", reason)
            observed = None
            if reason == "verifier_unavailable":
                halted = True
        else:
            finish("unevaluable", reason or "missing_result")
            observed = None
        result.update(
            observed_signal=observed,
            expected_signal_observed=observed == case.expected_advice,
            display_category=display["display_category"],
            tier1_status=source["status"],
        )

    scored = [p for p in pairs if p.get("observed_signal") is not None]
    return {
        "schema": "caseproof-selected-decision1-benchmark-v1",
        "scope": "six disclosed synthetic controls; preselected Word spans; not Luna discovery or signed Web E2E",
        "scoring": "adverse signal groups overstatement and unsupported; exact advisory labels are retained",
        "physical_attempts": transport_budget.snapshot() if transport_budget is not None else None,
        "call_budget": meter.snapshot(),
        "external_extraction_calls": 0,
        "planned_controls": len(pairs),
        "scorable_controls": len(scored),
        "expected_signals_observed": sum(p.get("expected_signal_observed") is True for p in scored),
        "status_counts": dict(counts),
        "elapsed_seconds": round(perf_counter() - started, 3),
        "per_case": pairs,
    }
