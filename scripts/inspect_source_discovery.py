"""Inspect a saved, permitted public metadata response; never fetch or resolve a dossier."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

_SCHEMA = "caseproof-offline-source-inspection-v1"
_MAX_BYTES = 8 * 1024 * 1024


def _snapshot(info: os.stat_result) -> tuple[int, int, int, int, int]:
    if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= _MAX_BYTES:
        raise ValueError("invalid input")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read_pinned(path: Path, expected_digest: str) -> bytes:
    # Read one bounded local file, not a URL, a stream, an archive or a dossier.
    if not re.fullmatch(r"[a-f0-9]{64}", expected_digest, re.ASCII):
        raise ValueError("invalid pin")
    before = _snapshot(path.lstat())
    flags = (
        os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if _snapshot(os.fstat(stream.fileno())) != before:
            raise ValueError("replaced")
        data = stream.read(before[2] + 1)
        if _snapshot(os.fstat(stream.fileno())) != before or _snapshot(path.lstat()) != before:
            raise ValueError("changed")
    if len(data) != before[2] or hashlib.sha256(data).hexdigest() != expected_digest:
        raise ValueError("pin mismatch")
    return data


class _OperatorParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse normally echoes every unknown argument (including accidental matter names).
        print(
            json.dumps(
                {
                    "status": "NOT_EXAMINED",
                    "reason_code": "invalid_command_arguments",
                    "verified": False,
                    "edition": "NOT_ESTABLISHED",
                }
            ),
            file=sys.stderr,
        )
        raise SystemExit(2)


def _cli() -> argparse.ArgumentParser:
    p = _OperatorParser(description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="source", required=True)
    court = sub.add_parser("be-constitutional-court", allow_abbrev=False)
    eu = sub.add_parser("eu-cellar", allow_abbrev=False)
    region = sub.add_parser("be-vlaamse-codex", allow_abbrev=False)
    tax = sub.add_parser("be-fisconet", allow_abbrev=False)
    for parser in (court, eu, region, tax):
        parser.add_argument(
            "--capture",
            required=True,
            type=Path,
            help="Local permitted metadata capture or explicitly curated observation",
        )
        parser.add_argument("--sha256", required=True, help="Independent pin for these exact response bytes")
    for parser in (court, eu, region):
        parser.add_argument(
            "--source-url",
            required=True,
            help="Recorded source endpoint (for CELLAR: base SPARQL endpoint); never fetched",
        )
    for parser in (court, eu, tax):
        parser.add_argument("--language", required=True, choices=["fr", "nl"])
    tax.add_argument(
        "--act", required=True, choices=["CIR92", "WIB92"], help="Explicit law, not an article number alone"
    )
    tax.add_argument(
        "--article", required=True, help="Exact article (without subparagraph); collection metadata only"
    )
    region.add_argument(
        "--date", required=True, help="Requested ISO date; document-level dates are never used"
    )
    court.add_argument("--year", type=int, required=True)
    court.add_argument("--number", type=int, required=True, help="Judgment number within the specified year")
    eu.add_argument("--celex", required=True, help="Exact CELEX identifier, not a title or a legal question")
    return p


def _inspect(args: argparse.Namespace, data: bytes) -> dict[str, object]:
    # Separate imports/dispatch: unavailable or abstaining sources never fall across to another source.
    if args.source == "be-constitutional-court":
        from infrastructure.legal_sources.constitutional_court_metadata import (
            judgment_list_url,
            lookup_judgment_metadata,
        )

        if args.source_url != judgment_list_url(args.language, args.year):
            raise ValueError("unexpected source")

        return lookup_judgment_metadata(
            data,
            year=args.year,
            number=args.number,
            language=args.language,
        ).to_dict()
    if args.source == "eu-cellar":
        from infrastructure.legal_sources.cellar_discovery import inspect_cellar_notice

        if args.source_url != "https://publications.europa.eu/webapi/rdf/sparql":
            raise ValueError("unexpected source")
        return inspect_cellar_notice(data, celex=args.celex, language=args.language)
    if args.source == "be-vlaamse-codex":
        from infrastructure.legal_sources.regional.codex_version_diagnostic import inspect_versions

        return inspect_versions(
            data, source_url=args.source_url, expected_sha256=args.sha256, requested_date=args.date
        )
    if args.source == "be-fisconet":
        from infrastructure.legal_sources.fisconet_discovery import inspect_fisconet_record

        if (args.act, args.language) not in (("CIR92", "fr"), ("WIB92", "nl")):
            raise ValueError("unexpected act or language")
        return inspect_fisconet_record(
            data, expected_sha256=args.sha256, act=args.act, article=args.article, language=args.language
        )
    raise ValueError("unknown source")


_BASE_FIELDS = {"status", "reason", "reason_code", "verified", "edition"}
_EXTRA_FIELDS = {
    "be-constitutional-court": {"judgment"},
    "be-fisconet": {"collection", "act", "article", "language", "official_url", "document_class"},
    "be-vlaamse-codex": {
        "article_version_id",
        "registered_resource_id",
        "act",
        "article",
        "language",
        "source_url",
        "source_sha256",
        "requested_date",
        "publisher_start",
        "publisher_end_inclusive",
        "snapshot_observed_on",
    },
    "eu-cellar": {
        "celex",
        "language",
        "representation",
        "identifier_consolidation_date",
        "effective_date",
        "article_verified",
        "work_uri",
        "expression_uri",
    },
}


def _closed_projection(source: str, result: dict[str, object]) -> bool:
    # Independence boundary: do not publish new upstream fields (free text, parties, grants)
    # or positive claim-level facts simply because the source still labels itself "metadata".
    extras = _EXTRA_FIELDS[source]
    if set(result) - (_BASE_FIELDS | extras):
        return False
    if ("reason" in result) == ("reason_code" in result):
        return False
    reason = result.get("reason", result.get("reason_code"))
    if not isinstance(reason, str) or re.fullmatch(r"[a-zA-Z0-9_]{1,100}", reason, re.ASCII) is None:
        return False
    if result.get("status") in ("CANDIDATE", "RESEARCH_ONLY", "RESEARCH_LEAD"):
        if not extras.issubset(result):
            return False
    if source == "eu-cellar":
        if result.get("article_verified") is not False or result.get("effective_date") is not None:
            return False
    judgment = result.get("judgment")
    if judgment is not None:
        if (
            not isinstance(judgment, dict)
            or set(judgment) != {"court", "ecli", "language", "decision_date", "permalink", "metadata_source"}
            or not all(type(v) is str for v in judgment.values())
        ):
            return False
    elif result.get("status") == "CANDIDATE" and source == "be-constitutional-court":
        return False
    return all(k == "judgment" or v is None or type(v) in (str, bool, int) for k, v in result.items())


def main(argv: Sequence[str] | None = None) -> int:
    args = _cli().parse_args(argv)
    output: dict[str, object] = {
        "schema": _SCHEMA,
        "source": args.source,
        "network_used": False,
        "verified": False,
        "edition": "NOT_ESTABLISHED",
        "scope": "research_metadata_only",
        "origin_authenticated": False,
    }
    try:
        data = _read_pinned(args.capture, args.sha256)
    except (OSError, ValueError, OverflowError):
        output.update(status="NOT_EXAMINED", reason_code="capture_unavailable_or_pin_mismatch")
        print(json.dumps(output, sort_keys=True))
        return 2
    output["capture_sha256"] = args.sha256
    try:
        result = _inspect(args, data)
        status = result.get("status")
        if (
            status
            not in ("CANDIDATE", "RESEARCH_ONLY", "RESEARCH_LEAD", "NOT_EXAMINED", "NOT_FOUND", "AMBIGUOUS")
            or result.get("verified") is not False
            or result.get("edition") != "NOT_ESTABLISHED"
            or not _closed_projection(args.source, result)
        ):
            raise ValueError("unexpected projection")
    except (ValueError, KeyError, TypeError, RecursionError, UnicodeError, OverflowError):
        # Never echo paths, capture payloads, unparsed IDs or parser errors.
        output.update(status="NOT_EXAMINED", reason_code="invalid_or_unsupported_source_metadata")
        print(json.dumps(output, sort_keys=True))
        return 2
    lead = status in ("CANDIDATE", "RESEARCH_ONLY", "RESEARCH_LEAD")
    output.update(status="RESEARCH_ONLY" if lead else status, result=result)
    print(json.dumps(output, ensure_ascii=True, sort_keys=True))
    return 0 if lead else 2


if __name__ == "__main__":
    raise SystemExit(main())
