"""Read-only, bounded PDF identity check for a Moniteur evidence receipt.

This operator command is an integrity check only; it cannot publish evidence,
confer rights, or authenticate a publisher.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
from pathlib import Path

from infrastructure.legal_sources.moniteur import MAX_ORIGINAL_BYTES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original_pdf", type=Path)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    digest = hashlib.sha256()
    with args.original_pdf.open("rb") as stream:
        prefix = stream.read(5)
        if prefix != b"%PDF-":
            parser.error("not a PDF original")
        digest.update(prefix)
        size = len(prefix)
        while chunk := stream.read(65536):
            size += len(chunk)
            if size > MAX_ORIGINAL_BYTES:
                parser.error("publication size exceeds local bound")
            digest.update(chunk)
    if not hmac.compare_digest(digest.hexdigest(), args.expected_sha256):
        parser.error("original bytes do not match the independently approved receipt")
    print("Original byte integrity verified. Publisher provenance and rights are not verified.")


if __name__ == "__main__":
    main()
