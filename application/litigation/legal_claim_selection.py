"""One exact adjacent text block, scoped separately from its citation."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from application.litigation.legal_model_review import MAX_DRAFT_CONTEXT


@dataclass(frozen=True, slots=True)
class LegalClaimSelection:
    selection_id: str
    text: str
    report: dict[str, Any]


def select_next_claim(
    report: dict[str, Any], reference_id: str, main_text: str, original_sha256: str,
) -> LegalClaimSelection | None:
    """Offer one paragraph, never append it or implicitly release it."""
    legal = report.get("legal_check")
    rows = legal.get("rows") if isinstance(legal, dict) else None
    if not isinstance(legal, dict) or not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return None
    matching = [r for r in rows if r.get("reference_id") == reference_id]
    if len(matching) != 1:
        return None
    row = matching[0]
    start, end = row.get("start"), row.get("end")
    if (
        row.get("region") != "word/document.xml"
        or row.get("draft_context_truncated") is not False
        or type(start) is not int or type(end) is not int
        or not 0 <= start < end <= len(main_text)
    ):
        return None
    boundary = main_text.find("\n", end)
    if boundary < 0:
        return None
    previous = main_text[main_text.rfind("\n", 0, start) + 1:boundary]
    if previous != row.get("draft_context") or "\n" in previous:
        return None
    claim_start = boundary + 1
    claim_end = main_text.find("\n", claim_start)
    claim_end = len(main_text) if claim_end < 0 else claim_end
    text = main_text[claim_start:claim_end]
    if not text.strip() or len(text) > MAX_DRAFT_CONTEXT:
        return None
    binding = (
        "next-claim-v1", report["case_id"], report["brief_id"], report["snapshot_hash"],
        reference_id, original_sha256, claim_start, claim_end, text,
        legal.get("corpus_pack_sha256"), row.get("source_sha256"),
    )
    selected_id = "law-" + hashlib.sha256(json.dumps(binding, ensure_ascii=False).encode()).hexdigest()
    chosen_row = {
        **row, "reference_id": selected_id, "draft_context": text,
        "start": claim_start, "end": claim_end,
    }
    scoped = {**report, "legal_check": {**legal, "rows": [chosen_row]}}
    return LegalClaimSelection(selected_id, text, scoped)
