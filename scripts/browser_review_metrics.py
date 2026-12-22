"""Read the same frozen report from POST /checks or GET /dossier for each browser run."""

from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit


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
