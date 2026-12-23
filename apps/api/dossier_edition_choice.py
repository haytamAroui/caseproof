"""Reviewer edition selection: preserve the old report, never edit a Word file or global corpus."""
from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.edition_resolution import Digest, Identifier, resolve_edition
from application.litigation.legal_references import LegalCorpusConfig
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.litigation_evidence_app import _token
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

if TYPE_CHECKING:
    from apps.api.dossier_journey import DossierStore


class EditionChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    reference_id: str = Field(pattern=r"^law-[0-9a-f]{64}$")
    catalog_sha256: Digest
    edition_id: Identifier


def _one(items: list[Any]) -> Any:
    if len(items) != 1:
        raise HTTPException(409, "reviewed edition selection unavailable")
    return items[0]


def selected_projection(
    old: dict[str, Any], draft: bytes, config: LegalCorpusConfig | None, body: EditionChoice,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Only the requested row and its corresponding deterministic finding may change."""
    catalog = config.edition_catalog if config else None
    lc = old["legal_check"]
    if (config is None or config.failures or catalog is None or catalog.sha256 != body.catalog_sha256
            or catalog.corpus_pack_sha256 != config.pack_sha256 or lc.get("corpus_pack_sha256") != config.pack_sha256
            or lc.get("reviewed_manifest_sha256") != config.reviewed_manifest_sha256
            or (lc.get("reviewed_release_sha256") is not None
                and lc["reviewed_release_sha256"] != getattr(config.reviewed_provisions, "release_sha256", None))
            or (lc.get("dataset_scope") == "synthetic_fixture_not_authority") != config.synthetic_test_dataset):
        raise HTTPException(409, "reviewed edition approval changed")
    old_row = _one([row for row in lc["rows"] if row["reference_id"] == body.reference_id])
    resolution = old_row.get("edition_resolution") or {}
    if (resolution.get("catalog_sha256") != catalog.sha256 or resolution.get("reason") != "edition_choice_required"
            or resolution.get("candidate_ids") != [body.edition_id]
            or resolution.get("date_basis") != "draft_stated_date"):
        raise HTTPException(409, "edition not offered for this dated assertion")
    act, article, language = (resolution[k] for k in ("act", "article", "language"))
    history = _one(list(catalog.histories.get((act, article, language), ())))
    entry = _one([x for x in history.intervals if x.edition_id == body.edition_id])
    record = _one([r for r in config.records if (r.act, r.article, r.language, r.version) ==
                   (act, article, language, entry.pack_version)])
    proof = resolve_edition(catalog, act=act, article=article, language=language,
                            requested_date=resolution["requested_date"], date_basis="draft_stated_date",
                            selected_record=record)
    if proof.state != "pinned_text" or proof.selected_edition_id != body.edition_id:
        raise HTTPException(409, "edition lacks reviewed source evidence")
    regions = {r.part: r.text for r in extract_docx_text_regions(draft, count_paragraphs=True).regions}
    # Re-run the same checker, with the original pack/catalog pin. Copy out only THIS occurrence.
    updated = build_dossier_legal_check(regions, config, edition_override=(act, entry.pack_version))
    findings = reviewable_legal_findings(updated, regions)
    row = _one([x for x in updated["rows"] if x["reference_id"] == body.reference_id])
    finding = _one([x for x in findings if x["reference_id"] == body.reference_id])
    if (row.get("edition_resolution") != proof.model_dump(mode="json") or row["source_sha256"] != entry.article_sha256
            or any(row[k] != old_row[k] for k in ("region", "start", "end", "citation", "quote"))):
        raise HTTPException(409, "pinned source recheck disagrees")
    return row, finding


def require_fresh_choices(report: dict[str, Any], config: LegalCorpusConfig | None) -> None:
    """A previously allowed catalogue cannot keep granting live use after withdrawal."""
    catalog = config.edition_catalog if config else None
    if not config or config.failures or not catalog or config.pack_sha256 != report["legal_check"]["corpus_pack_sha256"]:
        raise HTTPException(412, "edition approval no longer current")
    check = report["legal_check"]
    if (check.get("reviewed_manifest_sha256") != config.reviewed_manifest_sha256
            or (check.get("reviewed_release_sha256") is not None
                and check["reviewed_release_sha256"] != getattr(config.reviewed_provisions, "release_sha256", None))
            or (check.get("dataset_scope") == "synthetic_fixture_not_authority") != config.synthetic_test_dataset):
        raise HTTPException(412, "edition approval no longer current")
    for reference, choice in report["legal_edition_bindings"].items():
        row = _one([r for r in report["legal_check"]["rows"] if r["reference_id"] == reference])
        state = row["edition_resolution"]
        if choice["catalog_sha256"] != catalog.sha256 or state["selected_edition_id"] != choice["edition_id"]:
            raise HTTPException(412, "edition approval no longer current")
        record = _one([r for r in config.records if (r.act, r.article, r.language, r.version) ==
                       (state["act"], state["article"], state["language"], state["selected_version"])])
        held = row.get("reviewed_provenance")
        current = config.reviewed_provisions.by_record.get(record.key) if config.reviewed_provisions else None
        if held != (current.model_dump(mode="json") if current else None):
            raise HTTPException(412, "edition release no longer current")
        now = resolve_edition(catalog, act=state["act"], article=state["article"], language=state["language"],
                              requested_date=state["requested_date"], date_basis="draft_stated_date", selected_record=record)
        if now.state != "pinned_text" or now.model_dump(mode="json") != state:
            raise HTTPException(412, "edition source no longer current")


def create_edition_choice_router(store: DossierStore | None) -> APIRouter:
    from apps.api.dossier_journey import canonical

    router = APIRouter()
    path = "/v2/matters/{case_id}/briefs/{brief_id}/dossier/snapshots/{snapshot}/legal-edition-choices"

    @router.post(path)
    def choose(case_id: UUID, brief_id: UUID, snapshot: Digest, body: EditionChoice,
               authorization: str | None = Header(default=None), if_match: str | None = Header(default=None)) -> dict[str, Any]:
        bearer, case, brief = _token(authorization), str(case_id), str(brief_id)
        if if_match != "snapshot_id:" + snapshot:
            raise HTTPException(412, "snapshot precondition required")
        if store is None or store.legal_corpus_for is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        # SQL independently repeats exact reviewer checks under lock at commit, including replay.
        if store.rpc(bearer, case, "edition_authorize") != {"authorized": True}:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if store.current_draft_version(bearer, case) != brief:
            raise HTTPException(412, "snapshot is stale")
        # A previous identical request may already have committed: recover only from a signed immutable parent.
        old = store.frozen_report(bearer, case, brief, snapshot, historical=True)
        store.require_current_processing_scope(bearer, old)
        raw_source, draft = store.source_original(bearer, case, brief, brief)
        known = _one([s for s in old["sources"] if s["role"] == "draft" and s["version_id"] == brief])
        if known["sha256"] != raw_source["sha256"] or hashlib.sha256(draft).hexdigest() != known["sha256"]:
            raise HTTPException(412, "snapshot is stale")
        actor = store.release_actor(bearer)["actor_id"]
        row, finding = selected_projection(old, draft, store.legal_corpus_for(case), body)
        _one([f for f in old["findings"] if f["reference_id"] == body.reference_id])
        choice = {**body.model_dump(mode="json"), "actor_id": actor, "parent_snapshot_hash": snapshot}
        new = {k: v for k, v in old.items() if k not in ("snapshot_hash", "server_receipt")}
        new["legal_edition_choice"] = choice
        new["legal_edition_bindings"] = {**old.get("legal_edition_bindings", {}), body.reference_id: choice}
        new["legal_check"] = {**old["legal_check"], "rows": [row if x["reference_id"] == body.reference_id else x
                                                             for x in old["legal_check"]["rows"]]}
        new["findings"] = [finding if x["reference_id"] == body.reference_id else x for x in old["findings"]]
        require_fresh_choices(new, store.legal_corpus_for(case))
        new["server_receipt"] = store.receipt(new)
        serialized = canonical(new)
        if len(serialized.encode()) > 7_500_000:
            raise HTTPException(422, "review snapshot too large")
        digest = hashlib.sha256(serialized.encode()).hexdigest()
        payload = {"case_id": case, "brief_id": brief, "request_id": str(body.request_id),
                   "parent_snapshot_hash": snapshot, "snapshot_hash": digest, "serialized": serialized}
        authorizer = store.write_authorizer
        if authorizer is not None:
            result = authorizer.edition_choose(bearer=bearer, payload=payload)
        else:
            key = store.revisions.trusted_key
            if not key:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            result = store.revisions._rpc("caseproof_reviewed_edition_commit", {
                "p_actor": actor, "p_case": case, "p_brief": brief, "p_request": str(body.request_id),
                "p_parent": snapshot, "p_child": digest, "p_serial": serialized,
            }, key=key, bearer=key if key.startswith("eyJ") else None)
        expected = {**choice, "snapshot_hash": digest}
        if result != expected:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return expected

    return router
