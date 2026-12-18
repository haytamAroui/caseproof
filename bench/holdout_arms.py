"""Three-arm held-out runner: engine only, engine + extractor, engine + extractor + verifier.

Benchmark-only. Nothing here is imported by the app, wired into a router, or enabled by
default. The two model stages use the same call contract as
`application.litigation.legal_model_pipeline.run_legal_review`: the extractor receives
`{"draft_context": ...}` and must answer `{"claim_quote": <str|None>}`; the verifier
receives the anchored claim, the bounded source text and the source options, and answers
`{"disposition": ..., "source_option": ...}`.

Three guarantees the comparison depends on:
- a hard call ceiling: the runner raises before exceeding `max_calls`, so an authorised
  budget cannot be overrun by a retry loop;
- frozen extraction replay: the verifier arm can read the extractor's answers from a
  record file instead of calling the extractor again, so Decision-1's own effect is
  measured on identical input;
- the answer key is never read here. Grading is a separate function called by the caller.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # the pipeline's own abstention signal
    from application.litigation.legal_decision_contract import SourceRelevanceUnclear
except Exception:  # pragma: no cover - keeps the module importable standalone

    class SourceRelevanceUnclear(Exception):  # type: ignore[no-redef]
        """Fallback so the runner can still classify a semantic abstention."""

Payload = dict[str, Any]
ProviderCall = Callable[[Payload], Payload]

MAX_CALLS_DEFAULT = 0

# The verifier's own vocabulary, observed on live responses (2026-12-18). Kept explicit
# so a new disposition shows up as a miss or a false alarm rather than being absorbed.
FLAGGING_DISPOSITIONS = frozenset({"possible_overstatement", "contradicts", "insufficient", "not_supported"})
CLEAN_DISPOSITIONS = frozenset({"no_issue_suggested", "supports"})
ABSTAINING_DISPOSITIONS = frozenset({"insufficient_context", "uncertain_source_relevance"})


class CallCeilingExceeded(RuntimeError):
    """Raised before a provider call would exceed the authorised number."""


class ReplayMiss(RuntimeError):
    """Raised when the verifier arm has no frozen extraction for a case."""


@dataclass
class CallBudget:
    """Counts every provider call and refuses to exceed the authorised number."""

    max_calls: int
    used: int = 0
    stages: list[str] = field(default_factory=list)

    def spend(self, stage: str) -> None:
        if self.max_calls <= 0:
            raise CallCeilingExceeded("no authorised provider calls")
        if self.used + 1 > self.max_calls:
            raise CallCeilingExceeded(f"authorised {self.max_calls} calls, already used {self.used}")
        self.used += 1
        self.stages.append(stage)


# Same rule AZComply uses for its extraction fallback: a provider-side refusal or
# throttling (403, 404, 429), retried once on the fallback model. A 5xx or a malformed
# request is NOT retried on another model: that would hide a real outage or a bug.
FALLBACK_STATUSES = (403, 404, 429)


def with_extraction_fallback(
    primary: ProviderCall,
    fallback: ProviderCall,
    *,
    on_status: tuple[int, ...] = FALLBACK_STATUSES,
    used: list[str] | None = None,
) -> ProviderCall:
    """Try the primary extractor, and only on a listed provider status try the fallback.

    The fallback is extraction-only by construction: it wraps one port, so the decision
    model is never substituted. `used` records which model answered each call, so a
    result can name the model that actually produced it.
    """

    def extract(payload: Payload) -> Payload:
        try:
            result = primary(payload)
        except Exception as exc:
            status = getattr(exc, "http_status", None)
            if status not in on_status:
                raise
            result = fallback(payload)
            if used is not None:
                used.append(f"fallback:{status}")
            return result
        if used is not None:
            used.append("primary")
        return result

    return extract


def _guarded(stage: str, provider: ProviderCall, budget: CallBudget) -> ProviderCall:
    def call(payload: Payload) -> Payload:
        budget.spend(stage)
        return provider(payload)

    return call


def _replay(record: Mapping[str, Any], case_id: str) -> Payload:
    try:
        return dict(record[case_id]["extraction"])
    except KeyError as exc:  # pragma: no cover - defensive
        raise ReplayMiss(f"no frozen extraction for {case_id}") from exc


def run_arm(
    cases: Sequence[Mapping[str, Any]],
    *,
    extract: ProviderCall | None = None,
    decide: ProviderCall | None = None,
    max_calls: int = 0,
    replay: Mapping[str, Any] | None = None,
    record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one arm over the cases and return its per-case record.

    `extract` and `decide` are the only places a provider can be called. With `replay`
    supplied and `extract` omitted, the verifier arm reads frozen extractions.
    """
    budget = CallBudget(max_calls=max_calls)
    results = []
    for case in cases:
        case_id = case["id"]
        draft = case["draft"]
        extraction: Payload | None = None
        verifier: Payload | None = None
        stage_note = "engine_only"
        try:
            if replay is not None and extract is None:
                extraction = _replay(replay, case_id)
                stage_note = "replayed_extraction"
            elif extract is not None:
                extraction = _guarded("extraction", extract, budget)({"draft_context": draft})
                stage_note = "extraction"
            if extraction is not None and decide is not None and not case.get("source_options"):
                # No bounded source options means the verifier has nothing to choose
                # between: the pipeline abstains here too, without a provider call.
                verifier = {
                    "disposition": "insufficient_context",
                    "source_option": "none",
                    "abstention_reason": "no_source_options",
                }
            elif extraction is not None and decide is not None:
                try:
                    verifier = _guarded("verification", decide, budget)(
                        {
                            "draft_claim": extraction.get("claim_quote"),
                            "draft_context": draft,
                            "article_text": case.get("source_text", ""),
                            "source_options": case.get("source_options", {}),
                        }
                    )
                except SourceRelevanceUnclear:
                    # A semantic abstention is a case result, not a provider outage:
                    # the two anchor questions named different paragraphs.
                    verifier = {
                        "disposition": "insufficient_context",
                        "source_option": "none",
                        "abstention_reason": "uncertain_source_relevance",
                    }
        except CallCeilingExceeded as exc:
            return {
                "arm": _arm_name(extract, decide, replay),
                "stopped": "call_ceiling",
                "detail": str(exc),
                "calls": budget.used,
                "stages": budget.stages,
                "results": results,
            }
        if record is not None and extraction is not None:
            record[case_id] = {"extraction": extraction}
        results.append({
            "case_id": case_id,
            "language": case.get("language"),
            "stage": stage_note,
            "extraction": extraction,
            "verifier": verifier,
        })
    return {
        "arm": _arm_name(extract, decide, replay),
        "stopped": None,
        "calls": budget.used,
        "stages": budget.stages,
        "results": results,
    }


def _arm_name(extract: ProviderCall | None, decide: ProviderCall | None, replay: Any) -> str:
    if extract is None and decide is None:
        return "engine_only"
    if decide is None:
        return "engine_plus_extractor"
    return "engine_plus_extractor_plus_verifier" + ("_replayed" if replay is not None and extract is None else "")


def grade(
    results: Sequence[Mapping[str, Any]],
    key: Mapping[str, Mapping[str, Any]],
    *,
    subset: str = "held_out",
) -> dict[str, Any]:
    """Score one arm against the sealed key, on one subset only.

    `subset` is "held_out" (the untouched cases), "regression" (the cases revised after
    a first baseline) or "all". The two are never merged into one headline: a case that
    was changed after seeing output cannot be counted as held out.
    """
    caught = false_alarms = abstained = missed = wrong_anchor = 0
    per_case = []
    for row in results:
        expected = key.get(row["case_id"])
        if expected is None:
            continue
        if subset != "all" and bool(expected.get("held_out", True)) != (subset == "held_out"):
            continue
        verifier = row.get("verifier") or {}
        disposition = verifier.get("disposition")
        semantic = expected.get("semantic_expected")
        outcome = "abstained" if disposition in (None, *ABSTAINING_DISPOSITIONS) else "decided"
        if semantic in ("unsupported_conclusion", "exception_ignored", "irrelevant_passage"):
            if outcome == "abstained":
                abstained += 1
            elif disposition in FLAGGING_DISPOSITIONS:
                caught += 1
            else:
                missed += 1
        elif semantic == "supported_control":
            if outcome == "abstained":
                abstained += 1
            elif disposition in CLEAN_DISPOSITIONS:
                caught += 1
            else:
                false_alarms += 1
        if disposition not in (None, *ABSTAINING_DISPOSITIONS) and verifier.get("source_option") in (None, "none"):
            wrong_anchor += 1
        per_case.append({"case_id": row["case_id"], "semantic": semantic,
                         "disposition": disposition, "outcome": outcome})
    return {"subset": subset, "scored": len(per_case), "caught": caught,
            "false_alarms": false_alarms, "abstained": abstained, "missed": missed,
            "wrong_anchor": wrong_anchor, "per_case": per_case}


def write_record(path: str | Path, record: Mapping[str, Any]) -> None:
    Path(path).write_text(json.dumps({"schema": "caseproof-holdout-extractions-v1", "cases": record},
                                     ensure_ascii=False, indent=1), encoding="utf-8")


def read_record(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["cases"]
