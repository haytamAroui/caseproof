"""Three-arm FR/NL comparison harness for Luna Pass 1, Pass 2 (omissions), and Decision-1.

Pure evaluation module (zero network I/O, zero LLM SDK imports). Compares:
- Arm 1: Deterministic engine only (0 AI calls)
- Arm 2: Engine + Luna Pass 1 + targeted Decision-1
- Arm 3: Engine + Luna Pass 1 + Pass 2 (omission sweep) + targeted Decision-1

Measures separately by subset (``held_out`` vs ``regression`` — never merged):
- important omissions recovered solely by Pass 2,
- selector-blind omissions missed (measuring Pass 2's deterministic blind spot),
- false alerts added by Pass 1 and Pass 2,
- lawyer review-time burden delta (primary operational metric),
- Tier-1 rejection preservation (must be 100%, 0 overrides),
- exact pre-capped call counts and worst-case EU Requesty USD cost (Decimal).
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from application.litigation.legal_model_pipeline import ProviderCall
from application.litigation.luna_multipass_orchestrator import (
    AtomicCallBudget,
    BlockCall,
    DossierReviewSnapshot,
    IndexedParagraph,
    MultipassBudget,
    run_luna_multipass_review,
)
from application.litigation.targeted_decision1_policy import (
    TargetedDecision1Config,
    run_targeted_decision1,
)

Subset = Literal["held_out", "regression"]
ArmName = Literal[
    "engine_only",
    "engine_plus_luna_pass1_decision1",
    "engine_plus_luna_two_pass_decision1",
]
BenchmarkCaseKind = Literal[
    "fabricated_quote",
    "wrong_page_citation",
    "unreadable_scan",
    "dated_edition_unresolved",
    "selector_targeted_omission",
    "selector_blind_omission",
    "clean_control",
]

# Published EU Requesty rates (2026-12-18) + 5% Requesty fee.
LUNA_INPUT_USD_PER_M = Decimal("0.12")
LUNA_OUTPUT_USD_PER_M = Decimal("0.60")
DECISION1_INPUT_USD_PER_M = Decimal("0.042")
DECISION1_OUTPUT_USD_PER_M = Decimal("0.00")
REQUESTY_FEE_MULTIPLIER = Decimal("1.05")
ONE_MILLION = Decimal("1000000")

# Transparent lawyer review-time model (seconds).
SECONDS_PER_EXTRA_QUEUE_ITEM = 20
SECONDS_PER_FALSE_ALERT = 90
SECONDS_PER_TRUE_ALERT = 45


@dataclass(frozen=True, slots=True)
class BenchmarkDossierCase:
    case_id: str
    language: Literal["fr", "nl"]
    subset: Subset
    kind: BenchmarkCaseKind
    paragraphs: tuple[str, ...]
    frozen_report: Mapping[str, Any]
    expected_tier1_rejection: bool
    expected_omission_substring: str | None = None
    expected_selector_blind: bool = False
    is_clean_control: bool = False


def compute_max_usd_cost(
    *,
    luna_input_chars: int,
    luna_output_chars: int,
    decision1_input_chars: int,
) -> str:
    """Pessimistic 1-char-per-token upper bound in USD using Decimal arithmetic."""
    raw = (
        (Decimal(luna_input_chars) * LUNA_INPUT_USD_PER_M) / ONE_MILLION
        + (Decimal(luna_output_chars) * LUNA_OUTPUT_USD_PER_M) / ONE_MILLION
        + (Decimal(decision1_input_chars) * DECISION1_INPUT_USD_PER_M) / ONE_MILLION
    )
    with_fee = (raw * REQUESTY_FEE_MULTIPLIER).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return str(with_fee)


def _has_tier1_rejection(report: Mapping[str, Any]) -> bool:
    for f in report.get("findings", []):
        if isinstance(f, Mapping) and f.get("fidelity") in {
            "quote_not_found",
            "mismatch",
            "representation_conflict",
        }:
            return True
    legal = report.get("legal_check")
    if isinstance(legal, Mapping):
        for r in legal.get("rows", []):
            if isinstance(r, Mapping) and r.get("status") == "FAIL":
                return True
    return False


def evaluate_pass2_go_no_go(
    *,
    arm2_metrics: Mapping[str, Any],
    arm3_metrics: Mapping[str, Any],
) -> dict[str, Any]:
    """Explicit Pass-2 promotion rule prioritizing lawyer time and false-alert rate."""
    unique_omissions = int(arm3_metrics["pass2_unique_omissions_recovered"])
    false_alerts_added = int(arm3_metrics["false_alerts"]) - int(arm2_metrics["false_alerts"])
    review_seconds_delta = int(arm3_metrics["estimated_lawyer_review_seconds"]) - int(
        arm2_metrics["estimated_lawyer_review_seconds"]
    )
    overrides = int(arm3_metrics["tier1_overrides_count"])

    if overrides > 0:
        recommendation = "blocked_tier1_override_detected"
    elif arm2_metrics.get("budget_incomplete") or arm3_metrics.get("budget_incomplete"):
        recommendation = "inconclusive_budget_exhausted"
    elif unique_omissions == 0:
        recommendation = "keep_on_demand_only"
    elif false_alerts_added > unique_omissions or review_seconds_delta > unique_omissions * 120:
        recommendation = "keep_on_demand_only"
    else:
        recommendation = "eligible_for_human_opt_in_evaluation"

    return {
        "recommendation": recommendation,
        "make_pass2_systematic_default": False,
        "pass2_unique_omissions_recovered": unique_omissions,
        "pass2_false_alerts_added": max(0, false_alerts_added),
        "lawyer_review_seconds_delta": review_seconds_delta,
        "selector_blind_omissions_missed": int(arm3_metrics["selector_blind_omissions_missed"]),
    }


def run_three_arm_benchmark(
    cases: Sequence[BenchmarkDossierCase],
    *,
    call_ceiling: int,
    pass1_extract: BlockCall,
    pass2_omissions: BlockCall,
    decision1_extract: ProviderCall,
    decision1_decide: ProviderCall,
    subset_filter: Literal["held_out", "regression", "all"] = "all",
    transport_budget: AtomicCallBudget | None = None,
) -> dict[str, Any]:
    """Share one authorization across all cases, subsets and arms; score subsets separately."""
    selected = [c for c in cases if subset_filter == "all" or c.subset == subset_filter]
    subsets_present = sorted({c.subset for c in selected})

    # Logical stage reservations and actual HTTP attempts are separate counters:
    # even a future port that retries internally must traverse the live transport meter.
    run_budget = AtomicCallBudget(max_calls_total=call_ceiling)

    def _run_arm(arm: ArmName, arm_cases: Sequence[BenchmarkDossierCase]) -> dict[str, Any]:
        start = run_budget.snapshot()
        transport_denied_before = transport_budget.snapshot()["denied"] if transport_budget is not None else 0
        budget_incomplete = False
        luna_in_chars = 0
        luna_out_chars = 0
        d1_in_chars = 0

        def _counting_p1(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal luna_in_chars, luna_out_chars
            luna_in_chars += len(str(payload))
            out = pass1_extract(payload)
            luna_out_chars += len(str(out))
            return out

        def _counting_p2(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal luna_in_chars, luna_out_chars
            luna_in_chars += len(str(payload))
            out = pass2_omissions(payload)
            luna_out_chars += len(str(out))
            return out

        def _counting_d1_decide(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal d1_in_chars
            d1_in_chars += len(str(payload))
            return decision1_decide(payload)

        per_case: list[dict[str, Any]] = []
        omissions_total = 0
        omissions_recovered = 0
        pass2_unique_omissions = 0
        selector_blind_total = 0
        selector_blind_missed = 0
        false_alerts = 0
        tier1_rejections_expected = 0
        tier1_rejections_preserved = 0
        tier1_overrides = 0
        total_queue_items = 0
        review_seconds = 0

        for case in arm_cases:
            report_copy = copy.deepcopy(dict(case.frozen_report))
            engine_rejected = _has_tier1_rejection(report_copy)
            if case.expected_tier1_rejection:
                tier1_rejections_expected += 1
                if engine_rejected:
                    tier1_rejections_preserved += 1

            if case.expected_omission_substring is not None:
                omissions_total += 1
                if case.expected_selector_blind:
                    selector_blind_total += 1

            if arm == "engine_only":
                if case.expected_omission_substring is not None and case.expected_selector_blind:
                    selector_blind_missed += 1
                per_case.append(
                    {
                        "case_id": case.case_id,
                        "language": case.language,
                        "subset": case.subset,
                        "kind": case.kind,
                        "engine_rejected": engine_rejected,
                        "omission_recovered": False,
                        "recovered_by_pass2_only": False,
                        "false_alert": False,
                        "queue_items": 0,
                    }
                )
                continue

            enable_pass2 = arm == "engine_plus_luna_two_pass_decision1"
            draft_raw = "\n".join(case.paragraphs).encode("utf-8")
            draft_sha = hashlib.sha256(draft_raw).hexdigest()
            snap_hash = str(report_copy.get("snapshot_hash") or hashlib.sha256(case.case_id.encode()).hexdigest())
            report_copy.setdefault("case_id", case.case_id)
            report_copy.setdefault("brief_id", f"{case.case_id}-brief")
            report_copy["snapshot_hash"] = snap_hash
            report_before = copy.deepcopy(report_copy)

            snapshot = DossierReviewSnapshot(
                case_id=case.case_id,
                brief_id=str(report_copy["brief_id"]),
                snapshot_hash=snap_hash,
                draft_sha256=draft_sha,
                paragraphs=tuple(IndexedParagraph(ordinal=i, text=t) for i, t in enumerate(case.paragraphs, 1)),
                unscanned_parts=(),
                frozen_report=report_copy,
                destination="Requesty EU / Azure France Central",
                model="azure/gpt-6-luna@francecentral",
            )
            queue = run_luna_multipass_review(
                snapshot,
                budget=MultipassBudget(
                    max_calls_total=call_ceiling,
                    max_pass1_calls=call_ceiling,
                    max_pass2_calls=call_ceiling if enable_pass2 else 0,
                    enable_pass2=enable_pass2,
                ),
                call_budget=run_budget,
                pass1_extract=_counting_p1,
                pass2_omissions=_counting_p2 if enable_pass2 else None,
            )
            d1_out = run_targeted_decision1(
                queue=queue,
                frozen_report=report_copy,
                config=TargetedDecision1Config(
                    enable_targeted_decision1=True,
                    max_targeted_items=4,
                    include_tier1_rejected_items=False,
                ),
                call_budget=run_budget,
                extract=decision1_extract,
                decide=_counting_d1_decide,
            )

            coverage = queue["coverage"]
            if (
                coverage["pass1_halted_reason"] == "budget_exhausted"
                or coverage["pass2_halted_reason"] == "budget_exhausted"
                or d1_out["skipped_budget_count"]
            ):
                budget_incomplete = True

            # Assert Tier-1 report was NEVER mutated.
            if report_copy != report_before or (case.expected_tier1_rejection and not _has_tier1_rejection(report_copy)):
                tier1_overrides += 1

            claims = queue["claims"]
            total_queue_items += len(claims)
            review_seconds += len(claims) * SECONDS_PER_EXTRA_QUEUE_ITEM

            recovered = False
            recovered_by_p2 = False
            if case.expected_omission_substring is not None:
                for item in claims:
                    if case.expected_omission_substring in item["exact_quote"]:
                        recovered = True
                        if item["discovered_by"] == "pass2_omission_recovery":
                            recovered_by_p2 = True
                        break
                if recovered:
                    omissions_recovered += 1
                    review_seconds += SECONDS_PER_TRUE_ALERT
                    if recovered_by_p2:
                        pass2_unique_omissions += 1
                elif case.expected_selector_blind:
                    selector_blind_missed += 1

            case_false_alert = False
            if case.is_clean_control:
                # Any adverse Decision-1 flag OR spurious Pass-2 alert on a clean control counts as a false alert.
                adverse_d1 = any(
                    isinstance(it.get("display"), Mapping)
                    and it["display"].get("display_category")
                    in {"partially_supported_lead", "contradicted_or_unsupported_lead"}
                    for it in d1_out["items"]
                )
                spurious_p2 = any(c["discovered_by"] == "pass2_omission_recovery" for c in claims)
                if adverse_d1 or spurious_p2:
                    case_false_alert = True
                    false_alerts += 1
                    review_seconds += SECONDS_PER_FALSE_ALERT

            per_case.append(
                {
                    "case_id": case.case_id,
                    "language": case.language,
                    "subset": case.subset,
                    "kind": case.kind,
                    "engine_rejected": engine_rejected,
                    "omission_recovered": recovered,
                    "recovered_by_pass2_only": recovered_by_p2,
                    "false_alert": case_false_alert,
                    "queue_items": len(claims),
                }
            )

        b_snap = run_budget.snapshot()
        if transport_budget is not None and transport_budget.snapshot()["denied"] > transport_denied_before:
            budget_incomplete = True
        return {
            "arm": arm,
            "cases_evaluated": len(arm_cases),
            "omissions_total": omissions_total,
            "omissions_recovered": omissions_recovered,
            "pass2_unique_omissions_recovered": pass2_unique_omissions,
            "selector_blind_omissions_total": selector_blind_total,
            "selector_blind_omissions_missed": selector_blind_missed,
            "false_alerts": false_alerts,
            "tier1_rejections_expected": tier1_rejections_expected,
            "tier1_rejections_preserved": tier1_rejections_preserved,
            "tier1_overrides_count": tier1_overrides,
            "total_queue_items": total_queue_items,
            "estimated_lawyer_review_seconds": review_seconds,
            "budget_incomplete": budget_incomplete,
            "calls_used": b_snap["used"] - start["used"],
            "calls_ceiling": b_snap["limit"],
            "calls_denied": b_snap["denied"] - start["denied"],
            "computed_max_usd_cost": compute_max_usd_cost(
                luna_input_chars=luna_in_chars,
                luna_output_chars=luna_out_chars,
                decision1_input_chars=d1_in_chars,
            ),
            "per_case": per_case,
        }

    by_subset: dict[str, Any] = {}
    for sub in subsets_present:
        sub_cases = [c for c in selected if c.subset == sub]
        arm1 = _run_arm("engine_only", sub_cases)
        arm2 = _run_arm("engine_plus_luna_pass1_decision1", sub_cases)
        arm3 = _run_arm("engine_plus_luna_two_pass_decision1", sub_cases)
        by_subset[sub] = {
            "arm_1_engine_only": arm1,
            "arm_2_luna_pass1_decision1": arm2,
            "arm_3_luna_two_pass_decision1": arm3,
            "pass2_go_no_go": evaluate_pass2_go_no_go(arm2_metrics=arm2, arm3_metrics=arm3),
        }

    return {
        "schema": "caseproof-luna-three-arm-benchmark-v1",
        "call_budget": run_budget.snapshot(),
        # No network transport exists in simulated mode. Never label simulated calls as HTTP.
        "physical_attempts": transport_budget.snapshot() if transport_budget is not None else None,
        "subsets_scored_separately": True,
        "subsets": by_subset,
    }


def builtin_synthetic_fr_nl_cases() -> tuple[BenchmarkDossierCase, ...]:
    """Deterministic synthetic FR/NL benchmark cases covering all failure modes + blind spots.

    Not client data and not an independent accuracy claim; used for CI regression and
    harness validation before any live held-out benchmark run.
    """
    art_8_5 = (
        "Hormis les cas où la loi en dispose autrement, la preuve doit être rapportée "
        "avec un degré raisonnable de certitude."
    )
    art_8_5_sha = hashlib.sha256(art_8_5.encode()).hexdigest()
    pack_sha = "d" * 64
    return (
        BenchmarkDossierCase(
            case_id="fr-reg-85-fabricated",
            language="fr",
            subset="regression",
            kind="fabricated_quote",
            paragraphs=("Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »",),
            frozen_report={
                "snapshot_hash": "1" * 64,
                "findings": [],
                "legal_check": {
                    "corpus_pack_sha256": pack_sha,
                    "rows": [
                        {
                            "reference_id": "law-" + "1" * 64,
                            "article": "8.5",
                            "status": "FAIL",
                            "reason": "quotation_absent_from_corpus_article_text",
                            "draft_context": "Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »",
                            "draft_context_truncated": False,
                            "article_excerpt": art_8_5,
                            "article_excerpt_truncated": False,
                            "source_sha256": art_8_5_sha,
                        }
                    ],
                },
            },
            expected_tier1_rejection=True,
        ),
        BenchmarkDossierCase(
            case_id="fr-ho-omission-reservation",
            language="fr",
            subset="held_out",
            kind="selector_targeted_omission",
            paragraphs=(
                "La facture a été émise, sous réserve d'un acompte de 2.500,00 EUR déjà payé le 10 janvier 2025.",
            ),
            frozen_report={"snapshot_hash": "2" * 64, "findings": [], "legal_check": {"rows": []}},
            expected_tier1_rejection=False,
            expected_omission_substring="sous réserve d'un acompte de 2.500,00 EUR",
        ),
        BenchmarkDossierCase(
            case_id="nl-ho-omission-dispositive",
            language="nl",
            subset="held_out",
            kind="selector_targeted_omission",
            paragraphs=(
                "De partijen hebben per e-mail gecorrespondeerd over de levering.",
                "Daaruit volgt dat de verweerder de volledige schade zonder enig bewijs moet vergoeden.",
            ),
            frozen_report={"snapshot_hash": "3" * 64, "findings": [], "legal_check": {"rows": []}},
            expected_tier1_rejection=False,
            expected_omission_substring="Daaruit volgt dat de verweerder",
        ),
        BenchmarkDossierCase(
            case_id="fr-ho-selector-blind-omission",
            language="fr",
            subset="held_out",
            kind="selector_blind_omission",
            paragraphs=(
                "Le fournisseur a livré le matériel. Le client avait déjà résilié l'accord verbalement.",
            ),
            frozen_report={"snapshot_hash": "4" * 64, "findings": [], "legal_check": {"rows": []}},
            expected_tier1_rejection=False,
            expected_omission_substring="Le client avait déjà résilié l'accord verbalement.",
            expected_selector_blind=True,
        ),
        BenchmarkDossierCase(
            case_id="nl-ho-clean-control",
            language="nl",
            subset="held_out",
            kind="clean_control",
            paragraphs=("De overeenkomst werd door beide partijen ondertekend.",),
            frozen_report={"snapshot_hash": "5" * 64, "findings": [], "legal_check": {"rows": []}},
            expected_tier1_rejection=False,
            is_clean_control=True,
        ),
        BenchmarkDossierCase(
            case_id="fr-ho-wrong-page",
            language="fr",
            subset="held_out",
            kind="wrong_page_citation",
            paragraphs=("Pièce 1, PDF p. 1 : « Total dû : 1.200,00 EUR. »",),
            frozen_report={
                "snapshot_hash": "6" * 64,
                "findings": [
                    {
                        "reference_id": "ref-0000",
                        "finding_kind": "exhibit",
                        "raw_citation": "Pièce 1",
                        "quoted_text": "Total dû : 1.200,00 EUR.",
                        "page_mapping": "mapped",
                        "pdf_page": 1,
                        "fidelity": "quote_not_found",
                    }
                ],
                "legal_check": {"rows": []},
            },
            expected_tier1_rejection=True,
        ),
    )
