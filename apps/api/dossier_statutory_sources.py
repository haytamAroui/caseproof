"""Snapshot-scoped reading of frozen statutory metadata; not an original-byte or AI grant."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Protocol

from fastapi import APIRouter, Header, HTTPException, Response

from application.litigation.statutory_release import statutory_evidence
from apps.api.access_control import AccessFailure, AccessRejected


class _Reader(Protocol):
    def frozen_report(
        self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False,
    ) -> dict[str, Any]: ...


def bind_statutory_source_reads(router: APIRouter, base: str, active: Callable[[str | None], tuple[_Reader, str]]) -> None:
    def read(
        store: _Reader, bearer: str, case_id: str, brief_id: str, snapshot: str, ref: str,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", snapshot) or not re.fullmatch(r"law-[a-f0-9]{64}", ref):
            raise HTTPException(422, "invalid snapshot or statutory reference")
        # This access checks current account membership, the signed snapshot and exact Word revision.
        report = store.frozen_report(bearer, case_id, brief_id, snapshot, historical=True)
        if (report.get("case_id"), report.get("brief_id"), report.get("snapshot_hash")) != (case_id, brief_id, snapshot):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        try:
            law = statutory_evidence(report)
        except ValueError:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if law is None:
            raise HTTPException(409, "legacy snapshot does not attest statutory editions")
        row = next((r for r in law["rows"] if r["reference_id"] == ref), None)
        if row is None:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return {"case_id": case_id, "brief_id": brief_id, "snapshot_hash": snapshot,
                "corpus_pack_sha256": law["corpus_pack_sha256"], **row}

    def protect(response: Response) -> None:
        response.headers.update({"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
                                 "X-Content-Type-Options": "nosniff"})

    @router.get(base + "/snapshots/{snapshot_hash}/legal/{reference_id}/source")
    def source(
        case_id: str, brief_id: str, snapshot_hash: str, reference_id: str, response: Response,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        store, bearer = active(authorization)
        row = read(store, bearer, case_id, brief_id, snapshot_hash, reference_id)
        protect(response)
        return {"schema": "caseproof-frozen-statutory-source-v1", **row, "mode": "metadata_only",
                "applicability": "human_review_required", "original_access": "not_granted_by_this_view"}

    @router.get(base + "/snapshots/{snapshot_hash}/legal/{reference_id}/compare")
    def compare(
        case_id: str, brief_id: str, snapshot_hash: str, reference_id: str, other_brief_id: str,
        other_snapshot_hash: str, other_reference_id: str, response: Response,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not 0 < len(other_brief_id) <= 200:
            raise HTTPException(422, "invalid comparison draft")
        store, bearer = active(authorization)
        left = read(store, bearer, case_id, brief_id, snapshot_hash, reference_id)
        right = read(store, bearer, case_id, other_brief_id, other_snapshot_hash, other_reference_id)
        a, b = left["edition_source"], right["edition_source"]
        if not a or not b or any(a[k] != b[k] for k in ("act", "article", "language")):
            raise HTTPException(409, "unmatched provision or missing edition")
        protect(response)
        return {"schema": "caseproof-frozen-statutory-comparison-v1", "left": left, "right": right,
                "same_text": a["derived_sha256"] == b["derived_sha256"],
                "same_original": a["original_sha256"] == b["original_sha256"],
                "pin_changed": False, "applicability": "human_review_required"}
