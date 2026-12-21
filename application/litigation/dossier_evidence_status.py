"""Snapshot-scoped advisory over already authorized, bounded, cited page text."""
from __future__ import annotations

import re
from typing import Any

from application.litigation.evidence_status_guards import RULES, reconcile_evidence_status_passages


def evidence_status(finding: dict[str, Any]) -> dict[str, Any]:
    """Offsets are Python character spans into this finding's frozen source_text_context."""
    result: dict[str, Any] = {
        "rules": RULES,
        "resolution": "not_assessed",
        "kind": None,
        "passages": {},
    }
    text = finding.get("source_text_context")
    guard = finding.get("paraphrase_guard") or {}
    claim = guard.get("draft_excerpt")
    if (
        finding.get("identity") != "resolved"
        or finding.get("page_mapping") != "mapped"
        or not all(finding.get(k) for k in ("source_id", "version_id", "source_sha256", "pdf_page"))
        or finding.get("source_text_context_partial") is not False
        or finding.get("translation_review_required")
        or finding.get("fidelity") in {"ocr_unreliable", "representation_conflict", "translation_review_required"}
        or finding.get("ocr_uncertainty") == "requires_human_confirmation"
        or not isinstance(text, str) or not text.strip() or len(text) > 4000
        or not isinstance(claim, str) or not claim.strip() or len(claim) > 1200
        or "DRAFT_PARAGRAPH_MISSING_OR_UNBOUNDED" in guard.get("reason_codes", [])
    ):
        return result

    # Never join material from other findings, versions or PDF pages.
    lines = [m for m in re.finditer(r"[^\r\n]+", text) if m.group().strip()]
    if len(lines) > 128:
        return result
    status = reconcile_evidence_status_passages(claim, [m.group() for m in lines])
    result.update(status)
    for role in ("warning", "confirming", "contradicting"):
        index = result.pop(role + "_passage_index")
        if index is not None:
            start, end = lines[index].span()
            result["passages"][role] = {
                "source_id": finding["source_id"],
                "version_id": finding["version_id"],
                "pdf_page": finding["pdf_page"],
                "start": start,
                "end": end,
            }
    return result
