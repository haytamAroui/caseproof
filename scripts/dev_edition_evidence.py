"""Allowlist synthetic evidence only; never stream raw hosted logs, URLs, credentials or text."""

import json
import re
import sys
from uuid import UUID


def marker(line: str) -> str | None:
    line = line.rstrip("\r\n")
    if line in {"DEV_EDITION_PHASE " + p for p in (
        "SYNTHETIC_PACK_READY", "PARENT_REQUIRES_SELECTION", "CHILD_AND_PARENT_VERIFIED",
        "PUBLICATION_READBACK", "CHILD_REVIEW_RECORDED", "RELEASE_DOWNLOADED",
    )}:
        return line
    if line == "ZERO_RESIDUAL_VERIFIED":
        return line
    if not line.startswith("DEV_EDITION_SIGNED_RESULT ") or len(line) > 4000:
        return None
    try:
        row = json.loads(line.split(" ", 1)[1])
        fields = {"commit", "language", "parent", "child", "reference", "request", "release",
                  "original_docx_sha256", "signed_docx_sha256", "publication_sha256", "zero_paid_ai_calls"}
        if not isinstance(row, dict) or set(row) != fields or row["language"] not in {"fr", "nl"}:
            return None
        if (row["zero_paid_ai_calls"] is not True or not re.fullmatch(r"[a-f0-9]{40}", row["commit"])
                or not all(re.fullmatch(r"[a-f0-9]{64}", row[k]) for k in (
                    "parent", "child", "original_docx_sha256", "signed_docx_sha256", "publication_sha256"))
                or any(str(UUID(row[k])) != row[k] for k in ("release", "request"))
                or row["parent"] == row["child"]):
            return None
        # Legal reference IDs are internal. Never reflect a possibly changed label or raw text into logs.
        return "DEV_EDITION_SIGNED_RESULT " + json.dumps({k: row[k] for k in sorted(fields - {"reference"})})
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def main():
    seen = []
    for line in sys.stdin:
        safe = marker(line)
        if safe is not None:
            print(safe, flush=True)
            if not safe.startswith("DEV_EDITION_PHASE "):
                seen.append(safe.split(" ", 1)[0])
    if seen != ["DEV_EDITION_SIGNED_RESULT", "ZERO_RESIDUAL_VERIFIED"]:
        print("DEV_EDITION_ACCEPTANCE_OR_CLEANUP_UNPROVEN", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
