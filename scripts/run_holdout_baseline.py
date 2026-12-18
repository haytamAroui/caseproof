"""Deterministic baseline over a held-out FR/NL case set. No provider calls, ever.

The cases are fictional and live outside the repository. This script reads them, runs
the same rules the product runs (exhibit reference and page location, then the legal
reference check over the chosen corpus) and writes per-case results. It never reads the
sealed answer key: scoring is a separate step so a run cannot be tuned to the answers.

Usage:
  uv run --locked python -m scripts.run_holdout_baseline \
      --cases /path/holdout/cases.json --corpus /path/corpus-pack --out /path/baseline.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from application.litigation.dossier_legal_check import build_dossier_legal_check  # noqa: E402
from application.litigation.exhibit_coverage import (  # noqa: E402
    BORDEREAU_FORMAT,
    _set_hash,
    exhibit_observations,
)
from apps.api.offline_docx_check import load_corpus_config  # noqa: E402


def _exhibit_set(case: dict) -> dict | None:
    rows = case.get("exhibits") or []
    if not rows:
        return None
    pieces = []
    for row in rows:
        pages = list(row.get("pages") or [])
        readable = any(page.strip() for page in pages)
        body = "\n".join(pages).encode()
        pieces.append({
            "number": str(row["number"]),
            "label": row["label"],
            "file": row["file"],
            "language": case["language"],
            "present": True,
            "sha256": hashlib.sha256(body).hexdigest(),
            "size": len(body),
            "pages": len(pages),
            "readable": readable,
            "page_texts": pages,
        })
    return {"format": BORDEREAU_FORMAT, "pieces": pieces, "set_sha256": _set_hash(pieces)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))["cases"]
    corpus = load_corpus_config(Path(args.corpus))
    results = []
    for case in cases:
        draft = case["draft"]
        exhibits = _exhibit_set(case)
        rows = []
        if exhibits is not None:
            for observation in exhibit_observations(draft, exhibits, first_id=1):
                rows.append({
                    "kind": "exhibit",
                    "reference_id": observation.reference_id,
                    "status": str(observation.status),
                    "reason": observation.reason,
                    "quote": observation.quote,
                })
        check = build_dossier_legal_check({"draft": draft}, corpus)
        for row in check.get("rows", []):
            rows.append({
                "kind": "legal",
                "reference_id": row.get("reference_id"),
                "article": row.get("article"),
                "status": row.get("status"),
                "reason": row.get("reason"),
                "quote": row.get("quote"),
            })
        results.append({
            "case_id": case["id"],
            "language": case["language"],
            "detected_references": len(rows),
            "rows": rows,
            "legal_status": check.get("status"),
        })

    payload = {
        "schema": "caseproof-holdout-baseline-v1",
        "arm": "engine_only",
        "corpus_pack_sha256": corpus.pack_sha256,
        "corpus_records": len(corpus.records),
        "cases_path_sha256": hashlib.sha256(Path(args.cases).read_bytes()).hexdigest(),
        "provider_calls": 0,
        "results": results,
    }
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "out": args.out,
        "cases": len(results),
        "with_references": sum(1 for r in results if r["detected_references"]),
        "without_references": [r["case_id"] for r in results if not r["detected_references"]],
        "provider_calls": 0,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
