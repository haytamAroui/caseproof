"""Opt-in signed-dossier supplement for a reviewed, selected judgment copy. No publisher lookup."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from application.data_rights import Action
from application.litigation.judgment_evidence_view import PinnedJudgmentRow, judgment_section
from application.litigation.judgment_references import MAX_BYTES, Citation, Copy, Material, Operation
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore
from apps.api.litigation_evidence_app import _token
from apps.api.signed_supabase_originals import PrivateStorageFailure
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

HEX = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
MAX_PACKET = 2_500_000


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_copy: Copy  # copy_id = exact frozen exhibit version; no caller-provided selections/metadata
    citation: Citation
    paragraph_start: Annotated[int, Field(ge=0, le=2_000_000)]
    # Only for PDFs: reviewed page projection (bound to original + per-page digests).
    pdf_pages: tuple[str, ...] = ()


class Packet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["caseproof-selected-judgments-v1"]
    case_id: UUID
    brief_id: UUID
    snapshot: HEX
    entries: Annotated[tuple[Entry, ...], Field(max_length=16)]


def _unavailable() -> AccessRejected:
    return AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)


def _packet(root: Path, case: str, brief: str, snap: str) -> tuple[Packet, str] | None:
    # IDs come from validated UUID/SHA route parameters. Never accept a requester path.
    root = root.resolve(strict=True)
    target = (root / case / brief / (snap + ".json")).resolve()
    if not target.is_relative_to(root):
        raise _unavailable()
    try:
        with target.open("rb") as f:
            raw = f.read(MAX_PACKET + 1)
    except FileNotFoundError:
        return None
    if len(raw) > MAX_PACKET:
        raise _unavailable()
    try:
        data = Packet.model_validate_json(raw, strict=True)
    except (ValueError, ValidationError):
        raise _unavailable() from None
    if (str(data.case_id), str(data.brief_id), data.snapshot) != (case, brief, snap):
        raise _unavailable()
    return data, hashlib.sha256(raw).hexdigest()


def create_judgment_router(store: DossierStore | None, root: Path | None) -> APIRouter:
    router = APIRouter()
    base = "/v2/matters/{case}/briefs/{brief}/dossier/snapshots/{snapshot}/judgments"

    def run(case: UUID, brief: UUID, snapshot: str, token: str, export: bool) -> JSONResponse:
        if store is None:
            raise _unavailable()
        case_id, brief_id = str(case), str(brief)
        report = store.frozen_report(token, case_id, brief_id, snapshot)
        if (report.get("case_id"), report.get("brief_id"), report.get("snapshot_hash")) != (
            case_id,
            brief_id,
            snapshot,
        ):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        scope = {"case_id": case_id, "brief_id": brief_id, "snapshot": snapshot}
        headers = {
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Vary": "Authorization",
        }
        if export:
            headers["Content-Disposition"] = 'attachment; filename="selected-judgment-review.json"'
        if root is None:
            return JSONResponse({**scope, "state": "not_configured", "rows": []}, headers=headers)
        gate = store.rights_gate
        if gate is None:
            raise _unavailable()
        store.require_current_processing_scope(token, report)
        try:
            loaded = _packet(root, case_id, brief_id, snapshot)
        except OSError:
            raise _unavailable() from None
        if loaded is None:
            return JSONResponse({**scope, "state": "no_reviewed_selection", "rows": []}, headers=headers)
        packet, packet_digest = loaded
        rows = report["sources"]
        selected: dict[str, tuple[Entry, dict[str, Any]]] = {}
        for e in packet.entries:
            c = e.source_copy
            bound = [
                s
                for s in rows
                if s.get("role") == "exhibit"
                and s.get("version_id") == c.copy_id
                and s.get("media_type") == c.media_type
                and s.get("sha256") == c.sha256
            ]
            if c.matter_id != case_id or len(bound) != 1 or len(e.citation.raw) > 1200:
                raise HTTPException(412, "judgment selection no longer matches the frozen source")
            if c.copy_id in selected and (
                selected[c.copy_id][0].source_copy != c or selected[c.copy_id][0].pdf_pages != e.pdf_pages
            ):
                raise _unavailable()
            selected[c.copy_id] = (e, bound[0])
        drafts = [s for s in rows if s.get("role") == "draft" and s.get("version_id") == brief_id]
        if len(drafts) != 1:
            raise _unavailable()
        wanted = [drafts[0], *(s for _, s in selected.values())]
        if sum(s.get("byte_length", MAX_BYTES + 1) for s in wanted) > 40_000_000:
            raise HTTPException(413, "selected source budget exceeded")

        def check_rights() -> None:
            gate.require_bundle(bearer=token, case_id=case_id, sources=wanted, action=Action.PROCESS)
            if export:
                gate.require_bundle(bearer=token, case_id=case_id, sources=wanted, action=Action.EXPORT)

        def read(src: dict[str, Any]) -> bytes:
            if type(src.get("byte_length")) is not int or not 0 < src["byte_length"] <= MAX_BYTES:
                raise HTTPException(413, "selected source budget exceeded")
            try:
                raw = store.client.library.read(
                    bearer=token,
                    case_id=case_id,
                    document_id=src["document_id"],
                    version_id=src["version_id"],
                )
            except PrivateStorageFailure:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
            if len(raw) != src["byte_length"] or hashlib.sha256(raw).hexdigest() != src["sha256"]:
                raise _unavailable()
            return raw

        check_rights()
        extraction = extract_docx_text_regions(read(drafts[0]))
        main = [r.text for r in extraction.regions if r.part == "word/document.xml"]
        if len(main) != 1:
            raise HTTPException(422, "draft text unavailable")
        for entry in packet.entries:
            q, start = entry.citation, entry.paragraph_start
            stop = main[0].find("\n", start)
            paragraph = main[0][start : stop if stop >= 0 else None]
            if (
                start >= len(main[0])
                or start > 0
                and main[0][start - 1] != "\n"
                or not q.raw
                or not paragraph.startswith(q.raw)
                or (q.quotation and q.quotation not in paragraph)
            ):
                raise HTTPException(412, "judgment citation does not match the reviewed draft paragraph")

        class RequestSelection:
            # Cache verified originals only within this one authenticated request.
            material: dict[str, Material]

            def __init__(self) -> None:
                self.material = {}

            def visible(self, matter_id: str) -> tuple[Copy, ...]:
                return tuple(e.source_copy for e, _ in selected.values()) if matter_id == case_id else ()

            def open(self, matter_id: str, c: Copy, operation: Operation) -> Material | None:
                if (
                    matter_id != case_id
                    or c.copy_id not in selected
                    or operation != ("export_excerpt" if export else "inspect")
                ):
                    return None
                entry, src = selected[c.copy_id]
                if c != entry.source_copy or c.state != "readable":
                    return None
                if c.copy_id not in self.material:
                    raw = read(src)
                    try:
                        pages = (
                            tuple(raw.decode("utf-8").split("\f"))
                            if c.media_type == "text/plain"
                            else entry.pdf_pages
                        )
                    except UnicodeError:
                        return None
                    self.material[c.copy_id] = Material(raw, pages)
                return self.material[c.copy_id]

        section = judgment_section(
            RequestSelection(),
            case_id,
            tuple(PinnedJudgmentRow(e.citation, e.source_copy.copy_id, e.source_copy.sha256) for e in packet.entries),
            export=export,
        )
        # Revoke while rendering, changing sources, Word revision or operator withdrawal => no response bytes.
        store.require_current_processing_scope(token, report)
        check_rights()
        try:
            latest = _packet(root, case_id, brief_id, snapshot)
        except OSError:
            raise _unavailable() from None
        if not latest or latest[1] != packet_digest:
            raise HTTPException(412, "judgment selection changed")
        return JSONResponse(
            jsonable_encoder({**scope, "state": "reviewed_selection", **section}), headers=headers
        )

    @router.get(base)
    def inspect(
        case: UUID, brief: UUID, snapshot: HEX, authorization: str | None = Header(default=None)
    ) -> JSONResponse:
        return run(case, brief, snapshot, _token(authorization), False)

    @router.get(base + "/export")
    def export_metadata(
        case: UUID, brief: UUID, snapshot: HEX, authorization: str | None = Header(default=None)
    ) -> JSONResponse:
        return run(case, brief, snapshot, _token(authorization), True)

    return router
