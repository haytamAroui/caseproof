"""Offline local research inventory; not a legal-source install or release."""
from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from infrastructure.legal_sources.discovery_lexifina import LEXIFINA_PIN
from infrastructure.legal_sources.discovery_lexifina_instruments import import_instruments


def compare_numac(inventory: Path, lawcodex: Path) -> dict[str, int]:
    """Compare exact declared identifiers only, not text, editions or authority."""
    def numacs(path: Path, table: str, column: str) -> set[str]:
        if (table, column) not in {
            ("instruments", "declared_numac"), ("catalog_documents", "numac"),
        }:
            raise ValueError("unexpected inventory schema")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            if table == "instruments":
                if db.execute(
                    "SELECT source,pinned_commit,synthetic,research_only,edition FROM inventory_metadata"
                ).fetchall() != [("lexifina/belgium-law", LEXIFINA_PIN, 0, 1, "NOT_ESTABLISHED")]:
                    raise ValueError("unexpected historical research inventory")
            elif db.execute("SELECT synthetic FROM catalog_meta").fetchall() != [(0,)] or db.execute(
                "SELECT DISTINCT source,commit_sha FROM catalog_documents"
            ).fetchall() != [("LawCodex/be", "cbfb9da3336b0360cd663b8aadecefabd950ef4e")]:
                raise ValueError("unexpected LawCodex research inventory")
            return {row[0] for row in db.execute(
                f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL"
            )}
    left = numacs(inventory, "instruments", "declared_numac")
    right = numacs(lawcodex, "catalog_documents", "numac")
    return {
        "lexifina_declared_numac": len(left), "lawcodex_numac": len(right),
        "exact_overlap": len(left & right), "lexifina_only": len(left - right),
        "lawcodex_only": len(right - left),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--internal-research-only", action="store_true", required=True)
    parser.add_argument("--lawcodex-inventory", type=Path)
    args = parser.parse_args()
    summary = import_instruments(args.checkout, args.output)
    if args.lawcodex_inventory:
        summary["lawcodex_exact_numac_overlap"] = compare_numac(args.output, args.lawcodex_inventory)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
