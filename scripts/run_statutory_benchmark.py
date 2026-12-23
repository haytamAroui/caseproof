"""Run or score the statutory benchmark entirely offline. No publisher/provider calls."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from application.litigation.belgian_corpus_reference import build_belgian_reference_pack
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.statutory_benchmark import (
    CASE_PIN,
    DEFAULT,
    LABEL_PIN,
    blind_payload,
    digest,
    evaluate,
    freeze,
    holdout_check,
    input_id,
    read_pinned,
)


def engine_observations(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only runs the deterministic engine against #291's developer fixtures."""
    corpus = build_belgian_reference_pack().config
    results = []
    for case in cases:
        inp = case["input"]
        if inp["pack_sha256"] != corpus.pack_sha256:
            raise ValueError("the installed synthetic pack does not match the pinned case")
        mode = inp["source_mode"]
        if mode not in {"fixture", "no_pack", "empty_pack", "quarantined_pack"}:
            raise ValueError("unsupported development source mode")
        config = None if mode == "no_pack" else corpus
        if mode == "empty_pack":
            config = replace(corpus, records=())
        if mode == "quarantined_pack":
            config = replace(corpus, failures=("unapproved fixture",))
        result = build_dossier_legal_check({inp["region"]: inp["claim_quote"]}, config)
        results.append({"id": case["id"], "lane": "engine", "input_sha256": input_id(case),
                        "state": "evaluated", "evidence_ref": digest(result), "result": result})
    return results


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", type=Path, default=DEFAULT / "cases.json")
    p.add_argument("--labels", type=Path, default=DEFAULT / "labels.json")
    p.add_argument("--case-pin", default=CASE_PIN)
    p.add_argument("--label-pin", default=LABEL_PIN)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--verify", action="store_true")
    g.add_argument("--blind-packet", action="store_true")
    g.add_argument("--engine", action="store_true")
    g.add_argument("--score", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args(argv)
    inputs = read_pinned(args.cases, args.case_pin)
    labels = read_pinned(args.labels, args.label_pin)
    cases, gold = freeze(inputs, labels)
    if inputs["origin"] == "private_for_review":
        dev = read_pinned(DEFAULT / "cases.json", CASE_PIN)
        holdout_check(cases, dev["cases"])
    if args.verify:
        result: Any = {"schema": inputs["schema"], "origin": inputs["origin"], "pairs": len(cases)//2,
                       "cases": len(cases), "labels_sha256": args.label_pin, "inputs_sha256": args.case_pin,
                       "external_calls": 0, "practitioner_signoff_verified": False}
    elif args.blind_packet:
        result = [{"id": c["id"], "input_sha256": input_id(c), "input": blind_payload(c)} for c in cases]
    else:
        if args.engine:
            if inputs["origin"] != "development_synthetic":
                raise ValueError("native demo engine is synthetic only; replay a rights-cleared acceptance capture")
            obs = engine_observations(cases)
        else:
            obs = json.loads(args.score.read_text(encoding="utf-8"))
            if not isinstance(obs, list):
                raise ValueError("expected observation list")
        current_sources = None
        if inputs["origin"] == "private_for_review" and any(
            row.get("lane") == "engine" and row.get("state") == "evaluated" for row in obs
        ):
            # Use only out-of-band operator configuration: never a directory, key or "rights=true" from a prediction.
            from infrastructure.legal_sources.reviewed_access import from_environ

            current_sources = from_environ(os.environ)
        result = evaluate(cases, gold, obs, origin=inputs["origin"], current_sources=current_sources)
        result.update({"inputs_sha256": args.case_pin, "labels_sha256": args.label_pin,
                       "observations_sha256": digest(obs), "new_provider_calls": 0})
    output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        # Never overwrite an earlier benchmark receipt by accident.
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            out.write(output)
        print(f"saved_sha256={hashlib.sha256(output.encode()).hexdigest()}")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
