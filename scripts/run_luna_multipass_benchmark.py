"""CLI runner for the 3-arm Luna multi-pass + Decision-1 empirical comparison.

Use ``--benchmark selected-decision1`` for the six separately scored synthetic
preselected claims (no Luna calls). Default mode is ``simulated`` ($0, zero network, synthetic fixtures) for CI and
local harness verification. Live EU Requesty calls are strictly gated behind
``CASEPROOF_LIVE_MULTIPASS_BENCHMARK=YES``, ``CASEPROOF_BENCH_REQUESTY_KEY``, and
``--authorize-billable-calls N``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Any

from application.litigation.luna_multipass_orchestrator import (
    HARD_MAX_CALLS_CAP,
    AtomicCallBudget,
    BudgetExhaustedError,
)
from application.litigation.multipass_benchmark import (
    builtin_synthetic_fr_nl_cases,
    run_three_arm_benchmark,
)
from apps.api.requesty_legal_review import (
    CHAT_ENDPOINT,
    DECISION_ENDPOINT,
    DOSSIER_EXTRACTOR_MODEL,
    Post,
    ProviderTransportError,
    _transport,
    provider_ports,
)
from apps.api.requesty_multipass_adapter import multipass_provider_ports
from scripts.selected_decision1_benchmark import run_selected_decision1_probes


def _simulated_ports() -> tuple[Any, Any, Any, Any]:
    def pass1(payload: dict[str, Any]) -> dict[str, Any]:
        claims = []
        for para in payload["paragraphs"]:
            text: str = para["text"]
            # Simulate realistic Pass-1 recall: captures first sentence/clause,
            # misses trailing reservations or uncovered dispositive paragraphs.
            if text.startswith(("Article 1 :", "Artikel 1 :")):
                claims.append(
                    {
                        "paragraph_ordinal": para["ordinal"],
                        "exact_quote": text,
                        "invoked_reference_raw": text.split(" :")[0],
                        "claim_kind": "legal_reasoning",
                    }
                )
            elif "sous réserve" in text:
                quote = text.split(", sous réserve")[0]
                claims.append(
                    {
                        "paragraph_ordinal": para["ordinal"],
                        "exact_quote": quote,
                        "invoked_reference_raw": None,
                        "claim_kind": "factual",
                    }
                )
            elif "Daaruit volgt" in text:
                continue  # Missed in Pass 1 -> targeted by Pass 2
            elif ". " in text:
                first_sentence = text.split(". ", 1)[0] + "."
                claims.append(
                    {
                        "paragraph_ordinal": para["ordinal"],
                        "exact_quote": first_sentence,
                        "invoked_reference_raw": None,
                        "claim_kind": "factual",
                    }
                )
            else:
                claims.append(
                    {
                        "paragraph_ordinal": para["ordinal"],
                        "exact_quote": text,
                        "invoked_reference_raw": None,
                        "claim_kind": "factual",
                    }
                )
        return {"claims": claims}

    def pass2(payload: dict[str, Any]) -> dict[str, Any]:
        claims = []
        for para in payload["paragraphs"]:
            text: str = para["text"]
            if "sous réserve" in text:
                idx = text.index("sous réserve")
                claims.append(
                    {
                        "paragraph_ordinal": para["ordinal"],
                        "exact_quote": text[idx:],
                        "invoked_reference_raw": None,
                        "claim_kind": "quantified",
                    }
                )
            elif "Daaruit volgt" in text:
                claims.append(
                    {
                        "paragraph_ordinal": para["ordinal"],
                        "exact_quote": text,
                        "invoked_reference_raw": None,
                        "claim_kind": "dispositive",
                    }
                )
        return {"claims": claims}

    def d1_extract(data: dict[str, Any]) -> dict[str, Any]:
        return {"claim_quote": data["draft_context"]}

    def d1_decide(payload: dict[str, Any]) -> dict[str, Any]:
        # Deliberately scripted reference responses; this tests scoring, not model accuracy.
        claim = payload["draft_claim"]
        if "notification par courrier" in claim or "kennisgeving per post" in claim:
            return {"disposition": "insufficient_context", "source_option": "none"}
        if "trente jours" in claim or "dertig dagen" in claim:
            return {"disposition": "possible_overstatement", "source_option": "p1"}
        return {"disposition": "no_issue_suggested", "source_option": "p1"}

    return pass1, pass2, d1_extract, d1_decide


def _budgeted_post(
    budget: AtomicCallBudget, single_attempt: Post, outcomes: Counter[str] | None = None,
    samples: list[dict[str, Any]] | None = None,
) -> Post:
    """Reserve before each transport attempt, including failures; never refund or retry."""

    def post(key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not budget.reserve("http_post"):
            raise BudgetExhaustedError("benchmark transport budget exhausted")
        endpoint = "decision1" if url == DECISION_ENDPOINT else "chat" if url == CHAT_ENDPOINT else "other"
        started = perf_counter()
        sample: dict[str, Any] = {"endpoint": endpoint, "tokens": None, "cost_usd": None}
        try:
            response = single_attempt(key, url, payload)
        except ProviderTransportError as exc:
            if outcomes is not None:
                outcome = f"http_{exc.http_status}" if exc.http_status is not None else "transport_unknown"
                outcomes[f"{endpoint}:{outcome}"] += 1
            raise
        except Exception:
            if outcomes is not None:
                outcomes[f"{endpoint}:transport_unknown"] += 1
            raise
        finally:
            sample["latency_ms"] = round((perf_counter() - started) * 1000, 3)
            if samples is not None:
                samples.append(sample)
        usage = response.get("usage") if isinstance(response, dict) else None
        if isinstance(usage, dict):
            tokens = usage.get("total_tokens")
            cost = usage.get("cost_usd")
            if type(tokens) is int and tokens >= 0:
                sample["tokens"] = tokens
            if type(cost) in (float, int) and 0 <= cost < float("inf"):
                sample["cost_usd"] = cost
        if outcomes is not None:
            outcomes[f"{endpoint}:json_received"] += 1
        return response

    return post


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 3-arm Luna multi-pass + Decision-1 comparison.")
    parser.add_argument("--benchmark", choices=("paired", "selected-decision1"), default="paired")
    parser.add_argument("--mode", choices=("simulated", "live"), default="simulated")
    parser.add_argument("--subset", choices=("held_out", "regression", "all"), default="all")
    parser.add_argument(
        "--authorize-billable-calls",
        type=int,
        help="One ceiling for this entire invocation, across both paid arms and all subsets.",
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.benchmark == "selected-decision1" and args.subset == "held_out":
        print("Refused: selected Decision-1 controls belong to the regression subset.", file=sys.stderr)
        return 2
    started = perf_counter()
    outcomes: Counter[str] = Counter()
    samples: list[dict[str, Any]] = []
    cases = builtin_synthetic_fr_nl_cases()
    transport_budget = None
    if args.mode == "simulated":
        p1, p2, d1_ext, d1_dec = _simulated_ports()
        ceiling = (
            HARD_MAX_CALLS_CAP if args.authorize_billable_calls is None else args.authorize_billable_calls
        )
        if not 0 <= ceiling <= HARD_MAX_CALLS_CAP:
            print(f"Refused: simulated ceiling must be between 0 and {HARD_MAX_CALLS_CAP}.", file=sys.stderr)
            return 2
    else:
        if os.getenv("CASEPROOF_LIVE_MULTIPASS_BENCHMARK") != "YES":
            print("Refused: set CASEPROOF_LIVE_MULTIPASS_BENCHMARK=YES for live calls.", file=sys.stderr)
            return 2
        api_key = os.getenv("CASEPROOF_BENCH_REQUESTY_KEY", "")
        if not api_key:
            print("Refused: CASEPROOF_BENCH_REQUESTY_KEY is missing.", file=sys.stderr)
            return 2
        if (
            args.authorize_billable_calls is None
            or not 1 <= args.authorize_billable_calls <= HARD_MAX_CALLS_CAP
        ):
            print("Refused: --authorize-billable-calls must be between 1 and 40.", file=sys.stderr)
            return 2
        model = os.getenv("CASEPROOF_BENCH_EXTRACTOR_MODEL", DOSSIER_EXTRACTOR_MODEL)
        ceiling = args.authorize_billable_calls
        transport_budget = AtomicCallBudget(ceiling)
        post = _budgeted_post(transport_budget, _transport, outcomes, samples)
        p1, p2 = multipass_provider_ports(api_key, model, post=post)
        d1_ext, d1_dec = provider_ports(api_key, model, post=post)

    if args.benchmark == "selected-decision1":
        report = run_selected_decision1_probes(
            call_ceiling=ceiling, decide=d1_dec, transport_budget=transport_budget
        )
    else:
        report = run_three_arm_benchmark(
            cases,
            call_ceiling=ceiling,
            pass1_extract=p1,
            pass2_omissions=p2,
            decision1_extract=d1_ext,
            decision1_decide=d1_dec,
            subset_filter=args.subset,
            transport_budget=transport_budget,
        )
    report["provider_samples"] = samples if args.mode == "live" else None
    report["mode"] = args.mode
    report["synthetic_fixture"] = True
    report["transport_outcomes"] = dict(outcomes) if args.mode == "live" else None
    report["elapsed_seconds"] = round(perf_counter() - started, 3)

    serialized = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out is not None:
        args.out.write_text(serialized, encoding="utf-8")
    print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
