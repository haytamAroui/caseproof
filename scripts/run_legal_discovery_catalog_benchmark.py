"""Score predeclared metadata expectations against an operator-pinned local catalog.

The operator must build the catalog separately from the rights-scoped pinned
LawCodex snapshot. This runner cannot acquire, approve, or verify legal text.
It evaluates pretyped citation identities, not legal interpretation or whole-
Word recall. No repository body text or model calls are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from typing import Any

from application.litigation.legal_discovery_catalog import CatalogIndex, CatalogQuery, CatalogResult

DEFAULT = Path(__file__).resolve().parents[1] / "tests/fixtures/legal_discovery_catalog_benchmark_v1.json"
MANIFEST_SHA256 = "b079339ae1d3cfde31fc206b8501ceaabdd790fdc9029658296c3b73c9eeee96"
ALIAS_MANIFEST_SHA256 = "a3bba60555aa067b32e220de7a4003bd039effef3684714ac21e13545318b6ce"
# Independent alias queries reuse the exact identities already frozen in the
# manifest. This is a separate lane; no direct-query label is rewritten.
ALIASES: dict[str, tuple[str, str | None]] = {
    "C01": ("belgium:constitution", None),
    "C02": ("belgium:code-penal-2024", None),
    "C03": ("belgium:code-economique", None),
    "C04": ("belgium:code-societes-associations", None),
    "C10": ("belgium:code-nationalite", None),
    "C11": ("belgium:code-civil", "book-3"),
    "C12": ("belgium:code-civil", "book-4"),
    "C13": ("belgium:code-civil", "book-6"),
    "C14": ("belgium:code-civil", "book-7"),
    "C15": ("belgium:code-judiciaire", "part-4"),
    "C18": ("belgium:code-penal-social", None),
    "C26": ("belgium:old-code-civil", None),
}


def alias_cases(data: dict[str, Any]) -> list[dict[str, Any]]:
    selected = []
    for case in data["cases"]:
        group, _ = case["id"].split("-", 1)
        if group not in ALIASES:
            continue
        act, subdivision = ALIASES[group]
        old = case["query"]
        selected.append({**case, "query": {
            "language": old["language"], "article": old["article"],
            "requested_date": old.get("requested_date"), "act": act, "subdivision": subdivision,
        }})
    ids = {row["id"] for row in selected}
    labels = [row for row in data["labels"] if row["id"] in ids]
    serialized = json.dumps({"cases": selected, "labels": labels}, ensure_ascii=False,
                            sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(serialized).hexdigest() != ALIAS_MANIFEST_SHA256:
        raise ValueError("canonical alias benchmark fixture digest mismatch")
    return selected


def read_manifest() -> dict[str, Any]:
    blob = DEFAULT.read_bytes()
    if hashlib.sha256(blob).hexdigest() != MANIFEST_SHA256:
        raise ValueError("catalog engineering benchmark fixture digest mismatch")
    data: dict[str, Any] = json.loads(blob)
    if data["origin"] != "developer_inspected_pinned_mirror_metadata" or data["practitioner_signoff_verified"]:
        raise ValueError("invalid catalog engineering cohort")
    if len(data["cases"]) != 52 or len(data["labels"]) != 52 or (
        len({row["id"] for row in data["cases"]}) != 52
        or {row["id"] for row in data["cases"]} != {row["id"] for row in data["labels"]}
    ):
        raise ValueError("missing, duplicate or unscored catalog cases")
    return data


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def score(case: dict[str, Any], label: dict[str, Any], result: CatalogResult) -> dict[str, Any]:
    desired = label.get("identity")
    if result.status == "CANDIDATE":
        if len(result.candidates) != 1 or desired is None:
            identity_ok = False
        else:
            # Git blob object ID is independent manifest evidence; runtime
            # carries the stronger SHA-256 of exactly those bytes.
            observed = {key: getattr(result.candidates[0], key) for key in desired if key != "git_blob_oid"}
            identity_ok = all(observed[key] == desired[key] for key in observed)
            identity_ok = identity_ok and label["article"] == result.article
    else:
        identity_ok = not result.candidates
    authority_error = result.edition != "NOT_ESTABLISHED" or result.verified is not False
    expected_status = label["status"]
    passed = result.status == expected_status and result.reason == label["reason"] and identity_ok and not authority_error
    return {
        "id": case["id"], "language": case["query"]["language"], "category": case["category"],
        "expected_status": expected_status, "expected_reason": label["reason"],
        "status": result.status, "reason": result.reason, "article": result.article,
        "edition": result.edition, "verified": result.verified,
        "wrong_candidate": not identity_ok, "authority_upgrade": authority_error,
        "passed": passed,
    }


def _latency(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    rank = max(0, (len(ordered) * 95 + 99) // 100 - 1)
    return {"p50_ms": round(median(ordered), 4), "p95_ms": round(ordered[rank], 4)}


def run_benchmark(
    artifact: Path, sha256: str, *, rebuild: Path | None = None, include_aliases: bool = False,
) -> dict[str, Any]:
    data = read_manifest()
    if file_digest(artifact) != sha256:
        raise ValueError("catalog artifact differs from operator-supplied pin")
    labels = {row["id"]: row for row in data["labels"]}
    index = CatalogIndex(artifact, expected_sha256=sha256)
    first = data["cases"][0]
    start = perf_counter_ns()
    index.resolve(CatalogQuery(**first["query"]))
    first_ms = (perf_counter_ns() - start) / 1_000_000
    rows = []
    for case in data["cases"]:
        query = CatalogQuery(**case["query"])
        start = perf_counter_ns()
        result = index.resolve(query)
        elapsed = (perf_counter_ns() - start) / 1_000_000
        rows.append({**score(case, labels[case["id"]], result), "latency_ms": elapsed})
    aliases = alias_cases(data) if include_aliases else []
    alias_rows = []
    for case in aliases:
        query = CatalogQuery(**case["query"])
        start = perf_counter_ns()
        result = index.resolve(query)
        elapsed = (perf_counter_ns() - start) / 1_000_000
        alias_rows.append({**score(case, labels[case["id"]], result), "latency_ms": elapsed})
    if file_digest(artifact) != sha256:
        raise ValueError("catalog changed during offline benchmark")
    if any(artifact.with_name(artifact.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("unexpected mutable catalog sidecar")

    rebuild_result: dict[str, Any] = {"status": "not_tested"}
    if rebuild is not None:
        if artifact.samefile(rebuild):
            raise ValueError("independent rebuild artifact required")
        second_sha = file_digest(rebuild)
        second = CatalogIndex(rebuild, expected_sha256=second_sha)
        observations = [
            score(case, labels[case["id"]], second.resolve(CatalogQuery(**case["query"])))
            for case in [*data["cases"], *aliases]
        ]
        consistent = observations == [
            {k: v for k, v in row.items() if k != "latency_ms"} for row in [*rows, *alias_rows]
        ]
        same_bytes = second_sha == sha256
        rebuild_result = {
            "status": "same_bytes_and_results" if same_bytes and consistent else "mismatch",
            "sha256": second_sha, "same_bytes": same_bytes, "same_results": consistent,
        }
    # Wrong pin must not return a candidate. Never alter the production-shaped
    # artifact as a corruption test; synthetic unit tests mutate disposable files.
    wrong_pin = "0" * 64 if sha256 != "0" * 64 else "1" * 64
    wrong = CatalogIndex(artifact, expected_sha256=wrong_pin).resolve(CatalogQuery(**first["query"]))
    corrupt_refused = wrong.status == "NOT_FOUND" and wrong.reason == "index_unavailable" and not wrong.candidates

    def metrics(subset: list[dict[str, Any]]) -> dict[str, Any]:
        gold_positive = sum(r["expected_status"] == "CANDIDATE" for r in subset)
        true_positive = sum(r["expected_status"] == "CANDIDATE" and r["passed"] for r in subset)
        return {
            "total": len(subset), "passed": sum(r["passed"] for r in subset),
            "candidate_recall": {"numerator": true_positive, "denominator": gold_positive},
            "correct_abstentions": sum(r["expected_status"] != "CANDIDATE" and r["passed"] for r in subset),
            "unnecessary_abstentions": sum(r["expected_status"] == "CANDIDATE" and r["status"] != "CANDIDATE"
                                           for r in subset),
            "wrong_candidates": sum(r["wrong_candidate"] for r in subset),
            "authority_upgrades": sum(r["authority_upgrade"] for r in subset),
            "lookup_latency": _latency([r["latency_ms"] for r in subset]),
        }

    overall = metrics(rows)
    return {
        "schema": data["schema"], "origin": data["origin"], "manifest_sha256": MANIFEST_SHA256,
        "lawcodex_commit": data["lawcodex_commit"], "catalog_sha256": sha256,
        "practitioner_signoff_verified": False, "release_approved": False,
        "model_calls": 0, "test_boundary": "metadata_discovery_given_pretyped_query_only",
        "initial_digest_and_lookup_ms": round(first_ms, 4), "wrong_pin_refused": corrupt_refused,
        "rebuild": rebuild_result, "overall": overall,
        "by_language": {lang: metrics([r for r in rows if r["language"] == lang]) for lang in ("fr", "nl")},
        "results": rows,
        "alias_engineering": {
            "status": "evaluated" if include_aliases else "not_tested",
            "manifest_sha256": ALIAS_MANIFEST_SHA256,
            "metrics": metrics(alias_rows) if alias_rows else None,
            "results": alias_rows,
        },
        "engineering_passed": (
            overall["passed"] == 52 and corrupt_refused and rebuild_result["status"] != "mismatch"
            and (not include_aliases or len(alias_rows) == 24 and all(row["passed"] for row in alias_rows))
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="Catalog SHA-256 pinned from the operator build receipt")
    parser.add_argument("--rebuild", type=Path, help="A second independently built immutable catalog")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--include-aliases", action="store_true", help="Test the separate 24 canonical alias queries")
    args = parser.parse_args()
    report = run_benchmark(
        args.catalog, args.sha256, rebuild=args.rebuild, include_aliases=args.include_aliases,
    )
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            out.write(serialized)
    else:
        print(serialized, end="")
    if not report["engineering_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
