"""Offline CLI for PR #292 bilingual semantic reliability benchmark (0 paid AI calls)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from application.litigation.legal_decision_contract import RUBRIC_VERSION, RUBRIC_VERSION_V6
from application.litigation.semantic_reliability_benchmark import (
    DEFAULT_MANIFEST_PATH,
    evaluate_safeguards_only,
    evaluate_semantic_reliability,
    input_fingerprint,
    load_manifest,
    validate_manifest_integrity,
)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--rubric", choices=("v5", "v6"), default="v6")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify-manifest", action="store_true")
    group.add_argument("--fingerprints", action="store_true")
    group.add_argument("--dry-run-safeguards", action="store_true")
    group.add_argument("--replay", type=Path)
    args = parser.parse_args(argv)

    rubric = RUBRIC_VERSION if args.rubric == "v5" else RUBRIC_VERSION_V6
    cases = load_manifest(args.manifest)
    if args.verify_manifest:
        result: object = validate_manifest_integrity(cases)
    elif args.fingerprints:
        result = {c["case_id"]: input_fingerprint(c, rubric_version=rubric) for c in cases}
    elif args.dry_run_safeguards:
        result = evaluate_safeguards_only(cases)
    else:
        records = json.loads(args.replay.read_text(encoding="utf-8"))
        result = evaluate_semantic_reliability(cases, records, rubric_version=rubric)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
