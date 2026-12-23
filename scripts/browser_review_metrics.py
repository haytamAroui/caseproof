"""Read the same frozen report from POST /checks or GET /dossier for each browser run."""

import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import parse_qs, urlsplit

from application.litigation.statutory_occurrence import UnassessedArticleInventory


def report_path(url: str) -> bool:
    return urlsplit(url).path.rstrip("/").endswith(("/dossier", "/dossier/checks"))


def initial_report(
    reports: Iterable[dict[str, Any]], case: str, brief: str, snapshot: str,
) -> dict[str, Any]:
    for report in reports:
        if (
            (report.get("case_id"), report.get("brief_id"), report.get("snapshot_hash")) == (case, brief, snapshot)
            and isinstance(report.get("findings"), list)
            and isinstance(report.get("legal_check"), dict)
            and isinstance(report["legal_check"].get("rows"), list)
        ):
            return report
    raise ValueError("Initial dossier snapshot not captured; metrics unavailable")


def exhibit_pages(report: dict[str, Any]) -> list[tuple[int | None, str | None]]:
    pages = []
    for finding in report["findings"]:
        if finding.get("finding_kind") == "legal":
            continue
        requested = finding.get("requested_page")
        label = requested.get("label") if isinstance(requested, dict) else requested
        pages.append((finding.get("pdf_page"), str(label) if label is not None else None))
    return pages


def disposition(envelope: dict[str, Any]) -> str:
    payload = envelope["advisory"]
    if payload.get("state") != "advisory_only":
        raise ValueError("No evaluated advisory")
    result = payload.get("advisory", payload)
    value = result.get("disposition")
    if not isinstance(value, str) or not value:
        raise ValueError("Missing advisory disposition")
    return value

def statutory_occurrences(report: dict[str, Any]) -> list[tuple[Any, ...]]:
    """Compare every occurrence, not just distinct article numbers. Never log the captured words."""
    legal = report.get("legal_check")
    if not isinstance(legal, dict) or not isinstance(legal.get("rows"), list):
        raise ValueError("missing statutory rows")
    found = []
    for row in legal["rows"]:
        if not (isinstance(row, dict) and isinstance(row.get("region"), str)
                and isinstance(row.get("reference_id"), str) and type(row.get("start")) is int
                and type(row.get("end")) is int and 0 <= row["start"] < row["end"]
                and isinstance(row.get("status"), str) and isinstance(row.get("reason"), str)):
            raise ValueError("missing statutory occurrence identity, locator, or verdict")
        source = row.get("edition_source")  # Optional for pre-provenance records.
        if source is not None and (not isinstance(source, dict) or source.get("article") != row.get("article")
                or source.get("edition") != row.get("corpus_version")
                or source.get("derived_sha256") != row.get("source_sha256")
                or not all(isinstance(source.get(k), str) and re.fullmatch(r"[a-f0-9]{64}", source[k])
                           for k in ("derived_sha256", "original_sha256"))):
            raise ValueError("statutory edition binding mismatch")
        found.append(tuple(row.get(k) for k in ("reference_id", "region", "start", "end", "article",
                                                "status", "reason", "corpus_version", "source_sha256")) + (source,))
    inventory = legal.get("unassessed_article_inventory")
    if inventory is not None:
        if legal.get("rows") or legal.get("status") not in {"not_configured", "corpus_unavailable"}:
            raise ValueError("draft-only locations cannot be source checks")
        for loc in UnassessedArticleInventory.model_validate(inventory).locations:
            found.append((None, loc.region, loc.start, loc.end, loc.article, "UNASSESSED",
                          "draft_syntax_only", None, None, None))
    return found


def independent_reports(
    observations: Iterable[tuple[str, str, dict[str, Any]]], case: str, brief: str, snapshot: str,
) -> dict[str, Any]:
    """Require a separately captured real POST and GET on the exact matter/brief/snapshot."""
    base = f"/v2/matters/{case}/briefs/{brief}/dossier"
    captured = {}
    for method, url, body in observations:
        path = urlsplit(url).path
        if (method, path) not in {("POST", base + "/checks"), ("GET", base)}:
            continue
        if method == "GET" and parse_qs(urlsplit(url).query).get("snapshot_hash") != [snapshot]:
            continue
        if (body.get("case_id"), body.get("brief_id"), body.get("snapshot_hash")) != (case, brief, snapshot):
            continue
        if method in captured:
            raise ValueError("duplicate or ambiguous dossier capture")
        captured[method] = initial_report([body], case, brief, snapshot)
    if set(captured) != {"GET", "POST"}:
        raise ValueError("missing independent POST/GET dossier observations")
    post, get = captured["POST"], captured["GET"]
    for entry in (post, get):
        statutory_occurrences(entry)
    if post["legal_check"] != get["legal_check"] or post["findings"] != get["findings"]:
        raise ValueError("POST/GET discrepancy for pinned dossier findings")
    return get
