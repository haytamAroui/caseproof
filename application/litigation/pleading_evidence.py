"""Read-only links from exact draft spans to references in one frozen report.

Neither a source match nor a missing reference determines whether the
statement is material, correct, supported, or ready to file.
"""
from __future__ import annotations

import hashlib
import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from application.capacity_envelope import MAX_SOURCE_BYTES
from application.litigation.argument_review import ArgumentPassage

_SHA = re.compile(r"[a-f0-9]{64}")
_REF = re.compile(r"(?:law-[a-f0-9]{64}|ref-[0-9]{4,5})")
MAX_LINKS_PER_PASSAGE = 4
MAX_LINKS = 192


def _bounded(value: object, size: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= size and bool(value.strip())


def _sha(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA.fullmatch(value))


def _legal_target(row: dict[str, Any], pack_hash: object) -> dict[str, Any] | None:
    if (
        not _sha(pack_hash) or not _sha(row.get("source_sha256"))
        or not _bounded(row.get("article"), 100) or not _bounded(row.get("corpus_version"), 120)
        or row.get("reason") in ("draft_version_not_resolved", "requested_version_absent_from_chosen_corpus")
    ):
        return None
    excerpt = row.get("article_excerpt")
    return {
        "article": row["article"],
        "version": row["corpus_version"],
        "sha256": row["source_sha256"],
        "pack_sha256": pack_hash,
        "excerpt": excerpt if (
            row.get("article_excerpt_truncated") is False
            and isinstance(excerpt, str) and 0 < len(excerpt) <= 480
            and hashlib.sha256(excerpt.encode()).hexdigest() == row["source_sha256"]
        ) else None,
    }


def _exhibit_target(
    finding: dict[str, Any], sources: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    version_id = finding.get("version_id")
    source = sources.get(version_id) if isinstance(version_id, str) else None
    if (
        source is None or finding.get("identity") != "resolved"
        or not _sha(source.get("sha256")) or source["sha256"] != finding.get("source_sha256")
        or not _bounded(source.get("filename"), 255) or not _bounded(version_id, 128)
        or source.get("readback") == "integrity_mismatch"
    ):
        return None
    page = finding.get("pdf_page")
    page_count = source.get("page_count")
    if (
        finding.get("page_mapping") != "mapped"
        or type(page) is not int or type(page_count) is not int or not 1 <= page <= page_count
    ):
        page = None
    length = source.get("byte_length")
    return {
        "version_id": version_id, "sha256": source["sha256"], "filename": source["filename"], "pdf_page": page,
        "byte_length": length if type(length) is int and 0 < length <= MAX_SOURCE_BYTES else None,
    }


def project_pleading_evidence(
    candidates: Iterable[ArgumentPassage], report: dict[str, Any],
) -> list[dict[str, Any]]:
    """Require containment in one passage and exact text at the signed offsets.

    Nearby citations and references spanning a segment boundary are not links.
    Unresolved targets remain visible. Never retrieve a URL or another source.
    """
    passages = list(candidates)
    if not passages:
        return []
    by_region: dict[str, list[ArgumentPassage]] = defaultdict(list)
    for passage in passages:
        by_region[passage.region].append(passage)
    for rows in by_region.values():
        rows.sort(key=lambda passage: passage.start)
    starts = {part: [p.start for p in rows] for part, rows in by_region.items()}
    sources: dict[str, dict[str, Any]] = {}
    seen_versions: set[str] = set()
    duplicate_versions: set[str] = set()
    for row in report.get("sources", []):
        version = row.get("version_id")
        if not isinstance(version, str):
            continue
        if version in seen_versions:
            duplicate_versions.add(version)
        seen_versions.add(version)
        if row.get("role") == "exhibit":
            sources[version] = row
    for version in duplicate_versions:
        sources.pop(version, None)

    legal = report.get("legal_check", {})
    legal = legal if isinstance(legal, dict) else {}
    legal_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in legal.get("rows", []):
        if isinstance(row.get("reference_id"), str):
            legal_by_id[row["reference_id"]].append(row)

    by_claim: dict[str, list[dict[str, Any]]] = defaultdict(list)
    omitted: dict[str, int] = defaultdict(int)
    count = 0
    findings = report.get("findings", [])
    identifiers: dict[str, int] = defaultdict(int)
    for row in findings:
        if isinstance(row.get("reference_id"), str):
            identifiers[row["reference_id"]] += 1
    for finding in findings:
        reference = finding.get("reference_id")
        region = finding.get("region")
        offsets = finding.get("offsets")
        if (
            not isinstance(reference, str) or not _REF.fullmatch(reference) or identifiers[reference] != 1
            or not isinstance(region, str) or region not in starts or not isinstance(offsets, dict)
        ):
            continue
        start, end = offsets.get("start"), offsets.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            continue
        index = bisect_right(starts[region], start) - 1
        if index < 0:
            continue
        passage = by_region[region][index]
        literal = passage.text[start - passage.start : end - passage.start]
        if end > passage.end or literal != finding.get("literal"):
            continue
        if count == MAX_LINKS or len(by_claim[passage.claim_id]) == MAX_LINKS_PER_PASSAGE or len(literal) > 160:
            omitted[passage.claim_id] += 1
            continue
        if finding.get("finding_kind") == "legal" and reference.startswith("law-"):
            kind = "legal"
            legal_rows = legal_by_id[reference]
            row = legal_rows[0] if len(legal_rows) == 1 else {}
            target = (
                _legal_target(row, legal.get("corpus_pack_sha256"))
                if (row.get("region"), row.get("start"), row.get("end")) == (region, start, end)
                and row.get("source_sha256") == finding.get("legal_corpus_text_sha256")
                and row.get("corpus_version") == finding.get("legal_corpus_version")
                and legal.get("corpus_pack_sha256") == finding.get("legal_corpus_pack_sha256")
                else None
            )
        elif finding.get("finding_kind") in (None, "exhibit") and reference.startswith("ref-"):
            kind = "exhibit"
            target = _exhibit_target(finding, sources)
        else:
            continue
        by_claim[passage.claim_id].append({
            "reference_id": reference, "kind": kind, "start": start, "end": end, "literal": literal, "target": target,
        })
        count += 1

    return [
        {"claim_id": p.claim_id, "links": by_claim[p.claim_id], "omitted_links": omitted[p.claim_id]}
        for p in passages if by_claim[p.claim_id] or omitted[p.claim_id]
    ]
