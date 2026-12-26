"""Score a 50-citation synthetic discovery benchmark entirely offline.

No claim of lawful corpus availability, legal correctness, attorney review or
release approval. This tests deterministic lookup *given* a correctly typed
query, not extraction accuracy. Labels never enter the resolver.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Any

from application.litigation.legal_discovery import (
    DiscoveryIndex,
    DiscoveryQuery,
    DiscoveryRecord,
    build_index,
)

DEFAULT = Path(__file__).resolve().parents[1] / "tests/fixtures/legal_discovery_engineering_v1.json"
MANIFEST_SHA256 = "fcbe4ae0ba04751bccca2ea42a55e095fff8bf72f1868865721294c443805781"


def read_manifest(path: Path = DEFAULT) -> dict[str, Any]:
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != MANIFEST_SHA256:
        raise ValueError("engineering discovery fixture digest mismatch")
    data: dict[str, Any] = json.loads(blob)
    if data["origin"] != "development_synthetic" or data["practitioner_signoff_verified"] is not False:
        raise ValueError("engineering benchmark must not assert practitioner approval")
    return data


def _milliseconds(start: int) -> float:
    return (perf_counter_ns() - start) / 1_000_000


def _latency(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    rank = max(0, (len(ordered) * 95 + 99) // 100 - 1)
    return {"p50_ms": round(median(ordered), 4), "p95_ms": round(ordered[rank], 4)}


def run_benchmark(path: Path = DEFAULT) -> dict[str, Any]:
    data = read_manifest(path)
    cases = data["cases"]
    labels = {row["id"]: row for row in data["labels"]}
    if len(cases) != 50 or len(labels) != 50 or set(labels) != {row["id"] for row in cases}:
        raise ValueError("missing, duplicate or unscored discovery cases")
    records = [DiscoveryRecord(**row) for row in data["snapshot_records"]]
    results: list[dict[str, Any]] = []
    with TemporaryDirectory(prefix="caseproof-synthetic-discovery-") as directory:
        index_path = Path(directory) / "index.sqlite"
        start = perf_counter_ns()
        build_index(index_path, records, synthetic=True)
        build_ms = _milliseconds(start)
        start = perf_counter_ns()
        index_sha256 = hashlib.sha256(index_path.read_bytes()).hexdigest()
        resolver = DiscoveryIndex(index_path, allow_synthetic=True, expected_sha256=index_sha256)
        first = resolver.resolve(DiscoveryQuery(**cases[0]["query"]))
        first_lookup_ms = _milliseconds(start)
        if first.edition != "NOT_ESTABLISHED":
            raise ValueError("initial discovery attempted to establish an edition")

        for case in cases:
            query = DiscoveryQuery(**case["query"])
            label = labels[case["id"]]
            start = perf_counter_ns()
            result = resolver.resolve(query)
            warm_ms = _milliseconds(start)
            wanted = label.get("identity")
            identity = None
            if result.status == "CANDIDATE" and len(result.candidates) == 1 and wanted:
                identity = {key: getattr(result.candidates[0], key) for key in wanted}
            safe_edition = result.edition == "NOT_ESTABLISHED"
            identity_ok = (
                wanted is not None and identity == wanted
                if result.status == "CANDIDATE"
                else not result.candidates
            )
            exact = (
                result.status == label["status"]
                and result.reason == label["reason"]
                and safe_edition
                and identity_ok
            )
            results.append({
                "id": case["id"], "language": case["query"]["language"], "category": case["category"],
                "expected_status": label["status"], "expected_reason": label["reason"],
                "status": result.status, "reason": result.reason,
                "edition": result.edition, "wrong_candidate": not identity_ok,
                "edition_upgrade": not safe_edition, "passed": exact,
                "latency_ms": warm_ms,
            })
        if hashlib.sha256(index_path.read_bytes()).hexdigest() != index_sha256:
            raise ValueError("a discovery lookup changed the pinned index")
        if list(Path(directory).iterdir()) != [index_path]:
            raise ValueError("unexpected discovery index sidecar")

    def metrics(subset: list[dict[str, Any]]) -> dict[str, Any]:
        gold_positive = sum(row["expected_status"] == "CANDIDATE" for row in subset)
        true_positive = sum(row["expected_status"] == "CANDIDATE" and row["passed"] for row in subset)
        return {
            "total": len(subset), "passed": sum(row["passed"] for row in subset),
            "candidate_recall": {"numerator": true_positive, "denominator": gold_positive},
            "justified_abstentions": sum(row["expected_status"] != "CANDIDATE" and row["passed"] for row in subset),
            "unnecessary_abstentions": sum(
                row["expected_status"] == "CANDIDATE" and row["status"] != "CANDIDATE" for row in subset
            ),
            "wrong_candidates": sum(row["wrong_candidate"] for row in subset),
            "edition_upgrades": sum(row["edition_upgrade"] for row in subset),
            "lookup_latency": _latency([row["latency_ms"] for row in subset]),
        }

    return {
        "schema": data["schema"], "origin": data["origin"], "manifest_sha256": MANIFEST_SHA256,
        "index_sha256": index_sha256,
        "practitioner_signoff_verified": False, "actual_repository_data_used": False,
        "model_calls": 0, "release_approved": False,
        "test_boundary": "lookup_of_pretyped_queries_not_whole_draft_coverage",
        "build_ms": round(build_ms, 4), "initial_open_and_lookup_ms": round(first_lookup_ms, 4),
        "overall": metrics(results),
        "by_language": {lang: metrics([row for row in results if row["language"] == lang]) for lang in ("fr", "nl")},
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run_benchmark()
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        # Never overwrite an earlier observation.
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            out.write(serialized)
    else:
        print(serialized, end="")
    if report["overall"]["passed"] != 50:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
