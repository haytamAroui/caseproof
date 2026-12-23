"""Frozen dossier checks for one explicitly identified Vlaamse Codex provision."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Response

from application.litigation.regional_draft_lookup import regional_anchors
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore
from apps.api.litigation_evidence_app import _token
from apps.api.signed_supabase_originals import PrivateStorageFailure
from infrastructure.legal_sources.regional.signed_vlaamse import RegionalService
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions


def create_regional_dossier_router(store: DossierStore | None, service: RegionalService | None) -> APIRouter:
    router = APIRouter()
    if store is None or service is None or getattr(store, "rights_gate", None) is None:
        return router
    signed, installed = store, service
    path = "/v2/matters/{case_id}/briefs/{brief_id}/dossier/snapshots/{snapshot}/regional-law"

    def run(
        case: str, brief: str, snap: str, response: Response, auth: str | None, ref: str | None, passage: bool
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", snap) or (
            ref is not None and not re.fullmatch(r"vl-[a-f0-9]{64}", ref)
        ):
            raise HTTPException(422, "invalid snapshot or regional reference")
        bearer = _token(auth)
        report = signed.frozen_report(bearer, case, brief, snap)
        if (report.get("case_id"), report.get("brief_id"), report.get("snapshot_hash")) != (
            case,
            brief,
            snap,
        ):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        signed.require_current_processing_scope(bearer, report)
        binding = report.get("coverage", {}).get("reviewed_vlaamse_codex")
        if not isinstance(binding, dict) or binding.get("schema") != "caseproof-frozen-regional-identity-v1":
            raise HTTPException(409, "this snapshot did not pin the regional collection")
        try:
            if installed.freeze(case) != binding:
                raise ValueError("state changed")
            draft_rows = [r for r in report["sources"] if r["role"] == "draft" and r["version_id"] == brief]
            if len(draft_rows) != 1:
                raise ValueError("ambiguous draft")
            draft = draft_rows[0]
            if type(draft["byte_length"]) is not int or not (0 < draft["byte_length"] <= 100 * 1024 * 1024):
                raise ValueError("draft byte length unavailable or out of bounds")
            try:
                original = signed.client.library.read(
                    bearer=bearer, case_id=case, document_id=draft["document_id"], version_id=brief
                )
            except PrivateStorageFailure:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
            if (
                len(original) != draft["byte_length"]
                or hashlib.sha256(original).hexdigest() != draft["sha256"]
            ):
                raise ValueError("draft identity changed")
            text = next(
                r.text for r in extract_docx_text_regions(original).regions if r.part == "word/document.xml"
            )
            anchors = regional_anchors(text)
            if ref:
                anchor = next(a for a in anchors if a.reference_id == ref)
                rows = [installed.inspect(case, frozen=binding, anchor=anchor, passage=passage)]
            else:
                rows = [
                    {
                        "reference_id": a.reference_id,
                        "region": "word/document.xml",
                        "start": a.start,
                        "end": a.end,
                        "article": a.article,
                        "language": a.language,
                        "requested_date": a.date,
                        "reason": a.problem or "not_checked",
                        "quote_status": "not_compared",
                        "edition_id": None,
                        "claim_support": "not_assessed",
                    }
                    for a in anchors
                ]
            if installed.freeze(case) != binding:
                raise ValueError("state changed")
        except (ValueError, TypeError, KeyError, OSError, StopIteration, sqlite3.Error):
            raise HTTPException(409, "regional source unavailable for this snapshot") from None
        fresh = signed.frozen_report(bearer, case, brief, snap)
        if (fresh.get("case_id"), fresh.get("brief_id"), fresh.get("snapshot_hash")) != (
            case,
            brief,
            snap,
        ) or (fresh.get("coverage", {}).get("reviewed_vlaamse_codex") != binding):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        signed.require_current_processing_scope(bearer, fresh)
        res = {
            "schema": "caseproof-regional-dossier-v1",
            "case_id": case,
            "brief_id": brief,
            "snapshot_hash": snap,
            "word_sha256": hashlib.sha256(original).hexdigest(),
            "source": binding,
            "rows": rows,
            "scope": "explicit_main_body_regional_references_only",
            "legal_applicability": "not_assessed",
            "professional_certificate": False,
        }
        response.headers.update(
            {
                "Cache-Control": "private, no-store",
                "X-CaseProof-Snapshot": snap,
                "X-Content-Type-Options": "nosniff",
            }
        )
        return {**res, "server_receipt": signed.receipt(res)}

    @router.get(path)
    def references(
        case_id: str,
        brief_id: str,
        snapshot: str,
        response: Response,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        return run(case_id, brief_id, snapshot, response, authorization, None, False)

    @router.get(path + "/{reference_id}/{view}")
    def detail(
        case_id: str,
        brief_id: str,
        snapshot: str,
        reference_id: str,
        view: str,
        response: Response,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if view not in ("check", "passage"):
            raise HTTPException(404)
        return run(case_id, brief_id, snapshot, response, authorization, reference_id, view == "passage")

    return router
