"""Three-arm FR/NL comparison harness for Luna Pass 1, Pass 2 (omissions), and Decision-1.

Pure evaluation module (zero network I/O, zero LLM SDK imports). Compares:
- Arm 1: Deterministic engine only (0 AI calls)
- Arm 2: Engine + Luna Pass 1 + targeted Decision-1
- Arm 3: Engine + Luna Pass 1 + Pass 2 (omission sweep) + targeted Decision-1

Measures separately by subset (``held_out`` vs ``regression`` — never merged):
- important omissions recovered solely by Pass 2,
- selector-blind omissions missed (measuring Pass 2's deterministic blind spot),
- clean-control cases showing an adverse advisory or a spurious Pass-2 lead (not population precision),
- a hypothetical review-time proxy (not measured with lawyers),
- Tier-1 rejection preservation (must be 100%, 0 overrides),
- separately metered stage reservations, physical attempts and a payload-only cost proxy.
"""

from __future__ import annotations

import copy
import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from application.litigation.legal_model_pipeline import ProviderCall
from application.litigation.luna_measurement import language_metrics
from application.litigation.luna_multipass_orchestrator import (
    AtomicCallBudget,
    BlockCall,
    BlockScope,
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
    "reasoning_probe",
    "selector_targeted_omission",
    "selector_blind_omission",
    "clean_control",
]

ExpectedAdvice = Literal["no_anomaly_flagged", "contradicted_or_unsupported_lead", "insufficient_evidence"]

# Indicative EU Requesty rates (2026-12-18) + 5% Requesty fee.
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
    expected_advice: ExpectedAdvice | None = None


@dataclass(slots=True)
class _FrozenFirstPass:
    # Scoped to this benchmark invocation and one unique case; never persisted.
    blocks: dict[str, tuple[bool, Any]]
    found_gold: bool = False


class _PairedPass:
    """The first arm records each block once. The second can only replay that outcome."""

    def __init__(
        self, frozen: _FrozenFirstPass, *, replay: bool, meter: AtomicCallBudget, port: BlockCall
    ) -> None:
        self.frozen, self.replay, self.meter, self.port = frozen, replay, meter, port
        self.current = ""
        self.replayed = 0

    def reserve(self, scope: BlockScope) -> bool:
        if scope.stage != "luna_pass1":
            return self.meter.reserve(scope.stage)
        self.current = scope.payload_sha256
        if self.replay:
            # Missing means arm 2 never dispatched this block (e.g. exhausted budget).
            return self.current in self.frozen.blocks
        return self.meter.reserve(scope.stage)

    def pass1(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.replay:
            ok, value = self.frozen.blocks[self.current]
            self.replayed += 1
            if not ok:
                raise RuntimeError("paired pass-1 input unavailable")
            return copy.deepcopy(value)
        try:
            result = self.port(payload)
        except Exception:
            self.frozen.blocks[self.current] = (False, None)
            raise
        self.frozen.blocks[self.current] = (True, copy.deepcopy(result))
        return result


_PROVIDER_ERROR_REASONS = frozenset(
    {
        "verifier_unavailable",
        "extractor_unavailable",
        "invalid_verifier_response",
        "invalid_draft_anchor",
        "invalid_source_anchor",
    }
)


def _decision_outcome(item: Mapping[str, Any]) -> str:
    decision = item.get("decision1")
    if not isinstance(decision, Mapping):
        reason = str(item.get("reason") or "unknown")
        if reason == "budget_exhausted":
            return "budget_skip"
        if reason in {
            "manual_selection_only",
            "targeted_automation_disabled_selection_only",
            "item_cap_reached",
        }:
            return f"unselected:{reason}"
        return f"policy_skip:{reason}"
    if decision.get("state") == "advisory_only":
        return "advisory"
    reason = str(decision.get("reason") or "unknown")
    if reason in _PROVIDER_ERROR_REASONS:
        return f"provider_error:{reason}"
    if reason == "insufficient_context":
        return "abstained:insufficient_context"
    return f"unevaluable:{reason}"


def _probe_observation(items: Sequence[Mapping[str, Any]]) -> str:
    """Score only the single intended probe. Skips, failures and ambiguous outputs are not hits."""
    if len(items) != 1:
        return "no_candidate" if not items else "ambiguous_candidates"
    it = items[0]
    outcome = _decision_outcome(it)
    if outcome == "advisory":
        label = str(it["display"]["display_category"])
        if label == "supported_lead":
            return "no_anomaly_flagged"
        if label == "partially_supported_lead":
            return "contradicted_or_unsupported_lead"
        return label
    if outcome == "abstained:insufficient_context":
        return "insufficient_evidence"
    return outcome


def estimate_payload_cost_usd(
    *,
    luna_input_chars: int,
    luna_output_chars: int,
    decision1_input_chars: int,
) -> str:
    """Rough price proxy using fixture payload characters, not a billing bound."""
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
    elif arm2_metrics.get("tier1_baseline_misses") or arm3_metrics.get("tier1_baseline_misses"):
        recommendation = "inconclusive_engine_baseline_missed_control"
    elif arm2_metrics.get("budget_incomplete") or arm3_metrics.get("budget_incomplete"):
        recommendation = "inconclusive_budget_exhausted"
    elif arm2_metrics.get("run_interrupted") or arm3_metrics.get("run_interrupted"):
        recommendation = "inconclusive_incomplete_pass"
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
        "observed_false_alert_case_delta": false_alerts_added,
        "time_basis": "assumed_seconds_not_observed_lawyer_time",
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
    if len({c.case_id for c in selected}) != len(selected):
        raise ValueError("benchmark case identifiers must be unique")
    paired = {c.case_id: _FrozenFirstPass({}) for c in selected}
    subsets_present = sorted({c.subset for c in selected})

    # Logical stage reservations and actual HTTP attempts are separate counters:
    # even a future port that retries internally must traverse the live transport meter.
    run_budget = AtomicCallBudget(max_calls_total=call_ceiling)

    def _run_arm(arm: ArmName, arm_cases: Sequence[BenchmarkDossierCase]) -> dict[str, Any]:
        start = run_budget.snapshot()
        transport_used_before = transport_budget.snapshot()["used"] if transport_budget is not None else 0
        transport_denied_before = transport_budget.snapshot()["denied"] if transport_budget is not None else 0
        budget_incomplete = False
        run_interrupted = False
        replays = 0
        d1_port_calls: Counter[str] = Counter()
        policy_reasons: Counter[str] = Counter()
        outcome_counts: Counter[str] = Counter()
        gold_pairs: Counter[str] = Counter()
        scored_probes = correct_probes = abstentions = advisories = skipped_for_budget = 0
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

        def _counting_d1_extract(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal luna_in_chars, luna_out_chars
            d1_port_calls["draft_extractor"] += 1
            luna_in_chars += len(str(payload))
            out = decision1_extract(payload)
            luna_out_chars += len(str(out))
            return out

        def _counting_d1_decide(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal d1_in_chars
            d1_port_calls["decision_model"] += 1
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
        tier1_baseline_misses = 0
        tier1_rejections_preserved = 0
        tier1_overrides = 0
        total_queue_items = 0
        review_seconds = 0

        for case in arm_cases:
            report_copy = copy.deepcopy(dict(case.frozen_report))
            engine_rejected = _has_tier1_rejection(report_copy)
            if case.expected_tier1_rejection:
                tier1_rejections_expected += 1
                if not engine_rejected:
                    tier1_baseline_misses += 1

            if case.expected_omission_substring is not None:
                omissions_total += 1
                if case.expected_selector_blind:
                    selector_blind_total += 1

            if arm == "engine_only":
                tier1_rejections_preserved += int(case.expected_tier1_rejection and engine_rejected)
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
            snap_hash = str(
                report_copy.get("snapshot_hash") or hashlib.sha256(case.case_id.encode()).hexdigest()
            )
            report_copy.setdefault("case_id", case.case_id)
            report_copy.setdefault("brief_id", f"{case.case_id}-brief")
            report_copy["snapshot_hash"] = snap_hash
            report_before = copy.deepcopy(report_copy)

            snapshot = DossierReviewSnapshot(
                case_id=case.case_id,
                brief_id=str(report_copy["brief_id"]),
                snapshot_hash=snap_hash,
                draft_sha256=draft_sha,
                paragraphs=tuple(
                    IndexedParagraph(ordinal=i, text=t) for i, t in enumerate(case.paragraphs, 1)
                ),
                unscanned_parts=(),
                frozen_report=report_copy,
                destination="Requesty EU / Azure France Central",
                model="azure/gpt-6-luna@francecentral",
            )
            pair = _PairedPass(paired[case.case_id], replay=enable_pass2, meter=run_budget, port=_counting_p1)
            queue = run_luna_multipass_review(
                snapshot,
                budget=MultipassBudget(
                    max_calls_total=call_ceiling,
                    max_pass1_calls=call_ceiling,
                    max_pass2_calls=call_ceiling if enable_pass2 else 0,
                    enable_pass2=enable_pass2,
                ),
                # This meter counts *logical* in-arm stages including replay. The shared meter
                # is reserved by the host only before a fresh provider-port invocation.
                call_budget=AtomicCallBudget(call_ceiling),
                host_reserve=pair.reserve,
                pass1_extract=pair.pass1,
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
                extract=_counting_d1_extract,
                decide=_counting_d1_decide,
            )

            replays += pair.replayed
            skipped_for_budget += int(d1_out["skipped_budget_count"])
            for item in d1_out["items"]:
                outcome = _decision_outcome(item)
                outcome_counts[outcome] += 1
                if outcome == "advisory":
                    advisories += 1
                elif outcome.startswith(("abstained:", "unevaluable:", "provider_error:")):
                    abstentions += 1
                    if outcome.startswith("provider_error:"):
                        run_interrupted = True
                elif outcome.startswith("policy_skip:"):
                    policy_reasons[str(item["reason"])] += 1
            observation = None
            if case.expected_advice is not None:
                # Single-paragraph fixtures: more than one candidate cannot silently score a hit.
                observation = _probe_observation(d1_out["items"])
                scored_probes += 1
                correct_probes += int(observation == case.expected_advice)
                gold_pairs[f"{case.expected_advice} -> {observation}"] += 1
            coverage = queue["coverage"]
            if coverage["pass1_halted_reason"] or coverage["pass2_halted_reason"]:
                run_interrupted = True
            if (
                coverage["pass1_halted_reason"] == "budget_exhausted"
                or coverage["pass2_halted_reason"] == "budget_exhausted"
                or d1_out["skipped_budget_count"]
            ):
                budget_incomplete = True

            # Assert Tier-1 report was NEVER mutated.
            if report_copy != report_before:
                tier1_overrides += 1
            if case.expected_tier1_rejection and engine_rejected and _has_tier1_rejection(report_copy):
                tier1_rejections_preserved += 1

            claims = queue["claims"]
            total_queue_items += len(claims)
            review_seconds += len(claims) * SECONDS_PER_EXTRA_QUEUE_ITEM

            recovered = False
            recovered_by_p2 = False
            if case.expected_omission_substring is not None:
                for item in claims:
                    if case.expected_omission_substring in item["exact_quote"]:
                        recovered = True
                        break
                if not enable_pass2:
                    paired[case.case_id].found_gold = recovered
                # A fuller pass-2 span may have been merged into the original claim.
                recovered_by_p2 = enable_pass2 and recovered and not paired[case.case_id].found_gold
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
                    "omission_labelled": case.expected_omission_substring is not None,
                    "clean_control": case.is_clean_control,
                    "omission_recovered": recovered,
                    "recovered_by_pass2_only": recovered_by_p2,
                    "false_alert": case_false_alert,
                    "queue_items": len(claims),
                    "decision1_expected": case.expected_advice,
                    "decision1_observed": observation,
                    "pass1_frozen_blocks_replayed": pair.replayed,
                }
            )

        b_snap = run_budget.snapshot()
        if transport_budget is not None and transport_budget.snapshot()["denied"] > transport_denied_before:
            budget_incomplete = True
        return {
            "arm": arm,
            "physical_attempts_used": (
                transport_budget.snapshot()["used"] - transport_used_before
                if transport_budget is not None
                else None
            ),
            "cases_evaluated": len(arm_cases),
            "omissions_total": omissions_total,
            "omissions_recovered": omissions_recovered,
            "pass2_unique_omissions_recovered": pass2_unique_omissions,
            "selector_blind_omissions_total": selector_blind_total,
            "selector_blind_omissions_missed": selector_blind_missed,
            "false_alerts": false_alerts,
            "tier1_rejections_expected": tier1_rejections_expected,
            "tier1_baseline_misses": tier1_baseline_misses,
            "tier1_rejections_preserved": tier1_rejections_preserved,
            "tier1_overrides_count": tier1_overrides,
            "total_queue_items": total_queue_items,
            "estimated_lawyer_review_seconds": review_seconds,
            "budget_incomplete": budget_incomplete,
            "run_interrupted": run_interrupted,
            "pass1_frozen_blocks_replayed": replays,
            "decision1": {
                "extractor_port_calls": d1_port_calls["draft_extractor"],
                "decision_model_port_calls": d1_port_calls["decision_model"],
                "advisories": advisories,
                "not_evaluated": abstentions,
                "policy_skips_by_reason": dict(policy_reasons),
                "outcomes_by_status_and_reason": dict(outcome_counts),
                "budget_skips": skipped_for_budget,
                "labelled_cases": scored_probes,
                "expected_outcomes_observed": correct_probes,
                "expected_vs_observed": dict(gold_pairs),
            },
            "calls_used": b_snap["used"] - start["used"],
            "calls_ceiling": b_snap["limit"],
            "calls_denied": b_snap["denied"] - start["denied"],
            "fixture_payload_cost_proxy_usd": estimate_payload_cost_usd(
                luna_input_chars=luna_in_chars,
                luna_output_chars=luna_out_chars,
                decision1_input_chars=d1_in_chars,
            ),
            "per_case": per_case,
            "by_language": language_metrics(per_case) if arm != "engine_only" else None,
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
        "paired_design": "identical frozen pass-1 outcomes; arm 3 does not redispatch pass 1",
        "call_accounting": "calls_used counts new reservation stages; frozen replay is separate; only physical_attempts measures HTTP",
        "interpretation": "Fixture labels and assumed review times do not establish field accuracy or time saved. Decision-1 outcomes are not paired between arms; discovery/selection skips do not assess the model.",
        "cost_basis": "payload character proxy at indicative rates; excludes prompt wrappers; not invoiced cost or an upper bound",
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
                            "citation": "Article 8.5",
                            "region": "word/document.xml",
                            "start": 0,
                            "end": len("Article 8.5"),
                            "corpus_version": "synthetic-fr-1",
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
        *_reasoning_probes(),
    )


def _reasoning_probes() -> tuple[BenchmarkDossierCase, ...]:
    """Six disclosed, regression-only policy fixtures. No assertion about real Belgian law."""
    rows: tuple[tuple[Literal["fr", "nl"], ExpectedAdvice, str, str], ...] = (
        (
            "fr",
            "no_anomaly_flagged",
            "Le règlement fictif accorde un délai de sept jours.",
            "Le délai accordé est de sept jours.",
        ),
        (
            "fr",
            "contradicted_or_unsupported_lead",
            "Le règlement fictif accorde un délai de trente jours.",
            "Le délai accordé est de sept jours.",
        ),
        (
            "fr",
            "insufficient_evidence",
            "Le règlement fictif prescrit une notification par courrier.",
            "La commission siège le mardi.",
        ),
        (
            "nl",
            "no_anomaly_flagged",
            "Het fictieve reglement verleent een termijn van zeven dagen.",
            "De toegekende termijn bedraagt zeven dagen.",
        ),
        (
            "nl",
            "contradicted_or_unsupported_lead",
            "Het fictieve reglement verleent een termijn van dertig dagen.",
            "De toegekende termijn bedraagt zeven dagen.",
        ),
        (
            "nl",
            "insufficient_evidence",
            "Het fictieve reglement vereist een kennisgeving per post.",
            "De commissie vergadert op dinsdag.",
        ),
    )
    cases = []
    for lang, expected, draft, source in rows:
        literal = "Article 1" if lang == "fr" else "Artikel 1"
        draft = f"{literal} : {draft}"
        digest = hashlib.sha256(source.encode()).hexdigest()
        case_id = f"{lang}-reg-pinned-{expected}"
        snap = hashlib.sha256(case_id.encode()).hexdigest()
        pack = hashlib.sha256(("synthetic-pack:" + source).encode()).hexdigest()
        version = f"synthetic-{lang}-v1"
        cases.append(
            BenchmarkDossierCase(
                case_id=case_id,
                language=lang,
                subset="regression",
                kind="reasoning_probe",
                paragraphs=(draft,),
                frozen_report={
                    "snapshot_hash": snap,
                    "findings": [
                        {
                            "reference_id": "law-" + snap,
                            "finding_kind": "legal",
                            "literal": literal,
                            "region": "word/document.xml",
                            "offsets": {"start": 0, "end": len(literal)},
                            "legal_corpus_pack_sha256": pack,
                            "legal_corpus_version": version,
                            "legal_corpus_text_sha256": digest,
                        }
                    ],
                    "legal_check": {
                        "corpus_pack_sha256": pack,
                        "rows": [
                            {
                                "reference_id": "law-" + snap,
                                "article": "1",
                                "status": "PASS",
                                "reason": "synthetic_article_located",
                                "citation": literal,
                                "region": "word/document.xml",
                                "start": 0,
                                "end": len(literal),
                                "corpus_version": version,
                                "draft_context": draft,
                                "draft_context_truncated": False,
                                "article_excerpt": source,
                                "article_excerpt_truncated": False,
                                "source_sha256": digest,
                            }
                        ],
                    },
                },
                expected_tier1_rejection=False,
                expected_advice=expected,
            )
        )
    return tuple(cases)
