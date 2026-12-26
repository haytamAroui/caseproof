"""Offline internal-research CLI. Never installs the result into CaseProof runtime."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from infrastructure.legal_sources.discovery_lexifina import LEXIFINA_PIN, import_native_history


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--internal-research-only", action="store_true", required=True)
    args = parser.parse_args()
    # User authorization for local research must precede invocation. A CLI
    # flag is not an acquisition grant or a commercial reuse/release approval.
    if args.output.exists() or args.output.is_symlink():
        raise SystemExit("output must be a new local file")
    index = import_native_history(args.checkout, pin=LEXIFINA_PIN)
    fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(index.metadata(), out, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        out.write("\n")
    print(json.dumps(index.summary, sort_keys=True))


if __name__ == "__main__":
    main()
