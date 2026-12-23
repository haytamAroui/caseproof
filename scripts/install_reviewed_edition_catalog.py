"""Install an independently reviewed, offline temporal catalogue at its immutable digest."""
from __future__ import annotations

import argparse
from pathlib import Path

from application.litigation.corpus import CorpusError
from application.litigation.edition_resolution import MAX_CATALOG_BYTES, install_reviewed_editions
from application.litigation.legal_references import load_corpus_config


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--corpus-directory", type=Path, required=True)
    p.add_argument("--catalog", type=Path, required=True)
    p.add_argument("--expected-sha256", required=True, help="Digest from independent review, not the input itself.")
    args = p.parse_args()
    cfg = load_corpus_config(args.corpus_directory)
    if not cfg.records or cfg.failures:
        raise CorpusError("invalid corpus selection; no catalogue installed")
    with args.catalog.open("rb") as handle:
        raw = handle.read(MAX_CATALOG_BYTES + 1)
    installed = install_reviewed_editions(
        args.corpus_directory, raw, expected_sha256=args.expected_sha256, corpus_pack_sha256=cfg.pack_sha256,
    )
    print(f"Installed reviewed edition catalogue {installed.sha256} for frozen corpus {installed.corpus_pack_sha256}")


if __name__ == "__main__":
    main()
