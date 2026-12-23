"""Project legal checks to the existing signed review ledger (not proof of legal support)."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def legal_row_basis(row: dict[str, Any]) -> str:
    """The same canonical row basis protects human decisions and the frozen export."""
    return hashlib.sha256(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(),
    ).hexdigest()


def reviewable_legal_findings(
    legal_check: dict[str, Any],
    regions: dict[str, str],
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for row in legal_check["rows"]:
        region, start, end = row["region"], row["start"], row["end"]
        text = regions[region]
        if not 0 <= start < end <= len(text):
            continue
        row["reference_id"] = (
            "law-"
            + hashlib.sha256(
                (region + "\0" + row["reference_id"]).encode(),
            ).hexdigest()
        )
        basis = legal_row_basis(row)
        findings.append(
            {
                "reference_id": row["reference_id"],
                "finding_kind": "legal",
                "literal": text[start:end],
                "region": region,
                "offsets": {"start": start, "end": end},
                "legal_status": row["status"],
                "legal_reason": row["reason"],
                "legal_basis_sha256": basis,
                "legal_corpus_pack_sha256": legal_check["corpus_pack_sha256"],
                "legal_corpus_version": row["corpus_version"],
                "legal_corpus_text_sha256": row["source_sha256"],
                "legal_semantic_advisory": row["semantic_advisory"],
                # This is not a mapped exhibit, and an exact legal text match must
                # never unlock the exhibit-only affirmative disposition in the RPC.
                "identity": "not_assessed",
                "page_mapping": "unmapped",
                "fidelity": "not_assessed",
                "support": "not_assessed",
                "technical_check": "unresolved",
                "visual_assessment": {"regions": []},
            }
        )
    return findings
