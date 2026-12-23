"""Snapshot-scoped reading of frozen statutory metadata; not an original-byte or AI grant."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Protocol

from fastapi import APIRouter, Header, HTTPException, Response

from application.litigation.statutory_release import statutory_evidence
from apps.api.access_control import AccessFailure, AccessRejected
from infrastructure.legal_sources.reviewed_access import ReviewedLawLibrary, Unavailable


class _Reader(Protocol):
    reviewed_law_library: ReviewedLawLibrary | None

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

    @router.get(base + "/snapshots/{snapshot_hash}/legal/{reference_id}/consolidation")
    def consolidation(
        case_id: str, brief_id: str, snapshot_hash: str, reference_id: str,
        response: Response, authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        store, bearer = active(authorization)
        row = read(store, bearer, case_id, brief_id, snapshot_hash, reference_id)
        library: ReviewedLawLibrary | None = getattr(store, "reviewed_law_library", None)
        if library is None:
            raise HTTPException(404, "source unavailable")
        try:
            view = library.consolidation(case=case_id, frozen=row)
        except Unavailable:
            raise HTTPException(404, "source unavailable") from None
        read(store, bearer, case_id, brief_id, snapshot_hash, reference_id)
        protect(response)
        return view

    @router.get(base + "/snapshots/{snapshot_hash}/legal/{reference_id}/publications/{receipt}/{mode}")
    def publication(
        case_id: str, brief_id: str, snapshot_hash: str, reference_id: str, receipt: str, mode: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        from fastapi.responses import JSONResponse

        store, bearer = active(authorization)
        row = read(store, bearer, case_id, brief_id, snapshot_hash, reference_id)
        library: ReviewedLawLibrary | None = getattr(store, "reviewed_law_library", None)
        if (library is None or mode not in {"metadata", "original"} or
                not re.fullmatch(r"[a-f0-9]{64}", receipt)):
            raise HTTPException(404, "publication unavailable")
        try:
            original = library.original(case=case_id, frozen=row, receipt=receipt)
        except Unavailable:
            raise HTTPException(404, "publication unavailable") from None
        # A long private object read is not a permanent grant to the signed dossier.
        read(store, bearer, case_id, brief_id, snapshot_hash, reference_id)
        result: Response
        if mode == "metadata":
            result = JSONResponse({"schema": "caseproof-reviewed-original-v1", "reference_id": reference_id,
                                 "snapshot_hash": snapshot_hash, "receipt_sha256": receipt,
                                 "original_sha256": original.sha256, "byte_length": len(original.raw),
                                 "physical_page": original.page, "printed_page": original.printed_page})
        else:
            result = Response(original.raw, media_type="application/pdf", headers={
                "Content-Disposition": 'attachment; filename="publication.pdf"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "X-CaseProof-Snapshot": snapshot_hash, "X-CaseProof-Original-SHA256": original.sha256})
        protect(result)
        return result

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
        if not a or not b or (a["act"], a["article"]) != (b["act"], b["article"]):
            raise HTTPException(409, "unmatched provision or missing edition")
        parallel = a["language"] != b["language"]
        if parallel:
            x, y = left.get("reviewed_provenance"), right.get("reviewed_provenance")
            if not x or not y or any(x[k] != y[k] for k in (
                "release_sha256", "manifest_sha256", "subdivision", "provision_id",
            )):
                raise HTTPException(409, "counterpart not mapped by the same reviewed corpus")

        protect(response)
        return {"schema": "caseproof-frozen-statutory-comparison-v1", "left": left, "right": right,
                "comparison_kind": "parallel_language" if parallel else "edition",
                "translation_equivalence": "not_assessed",
                "same_text": a["derived_sha256"] == b["derived_sha256"],
                "same_original": a["original_sha256"] == b["original_sha256"],
                "pin_changed": False, "applicability": "human_review_required"}
