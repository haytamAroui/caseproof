"""Run one arm of the held-out comparison. Simulated providers by default; live is gated.

Benchmark-only: nothing here is imported by the app or enabled by default. A live run
requires `--providers live`, `--authorize-billable-calls N` and the harness key in the
environment; without all three the script refuses before any network call.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bench.holdout_arms import (  # noqa: E402
    grade,
    read_record,
    run_arm,
    with_extraction_fallback,
    write_record,
)
from application.litigation.legal_model_pipeline import _source_choices  # noqa: E402
from domains.disputes.statute_parser import extract_anchored_statute_citations  # noqa: E402

_QUOTE = re.compile(r"«\s*([^«»\n]{4,400}?)\s*»")


def simulated_extractor(payload: dict) -> dict:
    match = _QUOTE.search(payload["draft_context"])
    return {"claim_quote": match.group(1) if match else None}


def simulated_verifier(payload: dict) -> dict:
    claim = payload.get("draft_claim") or ""
    article = payload.get("article_text") or ""
    options = payload.get("source_options") or {}
    if not options:
        return {"disposition": "insufficient_context", "source_option": "none"}
    first = next(iter(options))
    return {"disposition": "supports" if claim and claim in article else "insufficient", "source_option": first}


# The app's own guard pins Azure regions. A benchmark may pin another EU region, so the
# pattern is passed explicitly here and the default stays untouched for every app caller.
EU_EXTRACTOR_PATTERN = re.compile(
    # `@eu` is the marker this account's Vertex endpoints actually carry, so it is
    # accepted alongside the Azure region names and the explicit `europe-west1`.
    r"[a-z0-9._/-]+@(?:francecentral|swedencentral|europe-west1|eu)", re.IGNORECASE
)


def live_ports(api_key: str, extractor_model: str):
    """The two provider ports, wired from the pinned Requesty adapter.

    Imported lazily so a simulated run never touches the adapter, and so a test can
    replace this function without any network access.
    """
    from apps.api.requesty_legal_review import provider_ports

    return provider_ports(api_key, extractor_model, model_pattern=EU_EXTRACTOR_PATTERN)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--arm", choices=("engine", "extractor", "verifier"), default="engine")
    parser.add_argument("--providers", choices=("simulated", "live"), default="simulated")
    parser.add_argument("--authorize-billable-calls", type=int, default=0)
    parser.add_argument("--replay-in", help="frozen extractions to feed the verifier arm")
    parser.add_argument("--replay-out", help="write this arm's extractions here")
    parser.add_argument("--key", help="sealed key, for grading only")
    parser.add_argument("--subset", choices=("held_out", "regression", "all"), default="held_out")
    parser.add_argument(
        "--enable-live-providers",
        action="store_true",
        help="test-only opt-in: allow the live Requesty ports (still needs the key and an authorisation)",
    )
    parser.add_argument("--extractor-model", default="azure/gpt-6-luna@francecentral")
    parser.add_argument("--corpus", help="corpus pack, to derive the bounded source for the verifier arm")
    parser.add_argument(
        "--extractor-fallback",
        help="test-only extraction fallback model (for example vertex/claude-haiku-4-5@europe-west1); "
        "never used for the decision model",
    )
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))["cases"]
    if args.corpus:
        # The verifier needs the bounded source and the paragraph options. They come from
        # the chosen corpus, derived the same way the pipeline derives them, so the case
        # file stays exactly as sealed.
        from apps.api.offline_docx_check import load_corpus_config

        config = load_corpus_config(Path(args.corpus))
        by_article = {}
        for record in config.records:
            by_article[(record.article.strip(), record.language)] = record.derived_text
        for case in cases:
            cited = [
                c for c in extract_anchored_statute_citations(case["draft"])
                if getattr(c.citation, "article", None)
            ]
            if not cited:
                continue
            article = cited[0].citation.article.strip()
            text = by_article.get((article, case["language"])) or by_article.get((article, "fr"))
            if not text:
                continue
            choices = _source_choices(text)
            case["source_text"] = text
            case["source_options"] = {k: v["quote"] for k, v in choices.items()}
    replay = read_record(args.replay_in) if args.replay_in else None
    extractor_calls: list[str] = []
    record: dict = {}

    if args.providers == "live":
        if os.environ.get("CASEPROOF_BENCH_REQUESTY_KEY") is None:
            print("refused: CASEPROOF_BENCH_REQUESTY_KEY is not set", file=sys.stderr)
            return 2
        if args.authorize_billable_calls <= 0:
            print("refused: --authorize-billable-calls is required for a live run", file=sys.stderr)
            return 2
        if not args.enable_live_providers:
            print("refused: live providers need --enable-live-providers (test-only opt-in)", file=sys.stderr)
            return 2
        key = os.environ["CASEPROOF_BENCH_REQUESTY_KEY"]
        extract_live, decide_live = live_ports(key, args.extractor_model)
        if args.extractor_fallback:
            fallback_extract, _ = live_ports(key, args.extractor_fallback)
            extract_live = with_extraction_fallback(
                extract_live, fallback_extract, used=extractor_calls
            )
    else:
        extract_live = decide_live = None

    extract = extract_live or simulated_extractor
    decide = decide_live or simulated_verifier
    if args.arm == "engine":
        arm = run_arm(cases, max_calls=0)
    elif args.arm == "extractor":
        arm = run_arm(cases, extract=extract, max_calls=args.authorize_billable_calls, record=record)
    else:
        arm = run_arm(cases, extract=None if replay else extract, decide=decide,
                      max_calls=args.authorize_billable_calls, replay=replay, record=record)

    payload = {
        "schema": "caseproof-holdout-arm-v1",
        "providers": args.providers,
        "extractor_model": args.extractor_model,
        "extractor_fallback": args.extractor_fallback,
        "extractor_calls": extractor_calls,
        **arm,
    }
    if args.key:
        key = {row["id"]: row for row in json.loads(Path(args.key).read_text(encoding="utf-8"))["key"]}
        payload["grade"] = grade(arm["results"], key, subset=args.subset)
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.replay_out:
        write_record(args.replay_out, record)
    print(json.dumps({"out": args.out, "arm": arm["arm"], "calls": arm["calls"],
                      "stopped": arm["stopped"], "extractor_fallback": args.extractor_fallback,
                      "extractor_calls": extractor_calls,
                      "grade": payload.get("grade")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
