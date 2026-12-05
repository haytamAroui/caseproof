"""Cold verification of a legal-review slice exported by the workbench.

No network, database or installed corpus is needed. The checkpoint must come
from a separate trusted channel. It detects changes, not legal correctness.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from application.litigation.offline_legal_pack import MAX_BYTES, MAX_OFFLINE_DOCX_BYTES, verify_legal_pack


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--original-docx", type=Path, help="Local original Word file to compare to the recorded hash")
    args = parser.parse_args()
    with args.pack.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    original = None
    if args.original_docx is not None:
        with args.original_docx.open("rb") as stream:
            original = stream.read(MAX_OFFLINE_DOCX_BYTES + 1)
    body = verify_legal_pack(raw, expected_sha256=args.expected_sha256, original_docx=original)
    print(json.dumps({"integrity": "checkpoint_matched_and_legal_checks_replayed",
                      "corpus_pack_sha256": body["corpus_pack_sha256"],
                      "references": [{"status": r["status"], "reason": r["reason"],
                                      "version": r["corpus_version"]} for r in body["references"]],
                      "scope": "legal_reference_slice_only", "applicability": "not_assessed",
                      "claim_support": "not_assessed",
                      "original_docx_integrity": "sha256_matched" if original is not None else "not_checked"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
