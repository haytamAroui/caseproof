"""Inspect a bounded, previously authorized local Fedict title CSV. Never fetch or grant.

This research aid outputs document-locator proposals, not legal-text or article
candidates for the runtime. No output is emitted on a malformed batch.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import stat
from datetime import date
from pathlib import Path

_HEADER = ("ID", "JUSTEL", "DOCTYPE", "NUMAC", "DOCDATE", "PUBDATE", "LANG", "TYPE", "SOURCE", "TITLE")
_TYPES = {
    "LAW": {"fr": "loi", "nl": "wet"},
    "CONST": {"fr": "constitution", "nl": "grondwet"},
    "DECREE": {"fr": "decret", "nl": "decreet"},
    "ORD": {"fr": "ordonnance", "nl": "ordonnantie"},
}
_LIMIT = 1024 * 1024


def _iso_day(value: str) -> str:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("invalid date")
    return date.fromisoformat(value).isoformat()


def inspect_titles(raw: bytes, *, expected_sha256: str) -> dict[str, object]:
    """Accept only internally consistent instrument metadata; never guess a missing field."""
    if not 0 < len(raw) <= _LIMIT or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("invalid artifact or digest")
    if b"\x00" in raw:
        raise ValueError("invalid artifact")
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(next(reader, [])) != _HEADER:
        raise ValueError("unsupported schema")
    rows: dict[tuple[str, str], dict[str, str]] = {}
    seen = 0
    for seen, cells in enumerate(reader, 1):
        if seen > 2000 or len(cells) != len(_HEADER) or any(len(cell) > 4096 for cell in cells):
            raise ValueError("unsupported row or limit")
        ident, justel, kind, numac, signed, published, lang, typ, _source, _title = cells
        if _TYPES.get(kind, {}).get(lang) != typ or not re.fullmatch(r"[0-9]{4}[0-9A-Z][0-9]{5}", numac):
            raise ValueError("invalid document identity")
        signed = _iso_day(signed)
        published = _iso_day(published)
        stem = f"www.ejustice.just.fgov.be/eli/{typ}/{signed.replace('-', '/')}/{numac}"
        if ident not in {f"http://{stem}", f"https://{stem}"} or justel != ident + "/justel":
            raise ValueError("ELI, language, date or identifier mismatch")
        if published < signed:
            raise ValueError("chronology requires human review")
        key = numac, lang
        row = dict(numac=numac, language=lang, act_type=kind, document_date=signed,
                   publication_date=published, source_locator=justel)
        if key in rows and rows[key] != row:
            raise ValueError("conflicting duplicate")
        rows[key] = row
    if not rows:
        raise ValueError("no title metadata")
    return {
        "schema": "caseproof-research-federal-title-proposals-v1",
        "source_sha256": expected_sha256,
        "scope": "document_identity_only",
        "article_inventory": "not_examined",
        "edition": "not_established",
        "rights_granted": False,
        "input_rows": seen,
        "distinct_numac": len({numac for numac, _lang in rows}),
        "records": [rows[key] for key in sorted(rows)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        # lstat also rejects symlinks on platforms without O_NOFOLLOW.
        observed = args.csv.lstat()
        if not stat.S_ISREG(observed.st_mode) or not 1 <= observed.st_size <= _LIMIT:
            raise ValueError("unsupported file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(args.csv, flags), "rb") as stream:
            actual = os.fstat(stream.fileno())
            if not stat.S_ISREG(actual.st_mode) or (actual.st_dev, actual.st_ino) != (observed.st_dev, observed.st_ino):
                raise ValueError("file changed")
            raw = stream.read(_LIMIT + 1)
        result = inspect_titles(raw, expected_sha256=args.sha256)
    except (OSError, ValueError, UnicodeError, csv.Error):
        parser.exit(2, "Unusable local federal title file; no catalog written.\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
