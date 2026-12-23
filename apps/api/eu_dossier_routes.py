"""Authenticated, read-only EUR-Lex check of explicit citations in a reopened snapshot."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, Header, HTTPException, Response

from application.litigation.eu_dossier_citations import AnchoredEUQuote, anchored_eu_quotes
from application.litigation.eu_reviewed_handoff import EUOperatorScope, EUQuoteResult, check_reviewed_eu_quote
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.reviewed_selection import PublicationBinding
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore
from apps.api.litigation_evidence_app import _token
from apps.api.reviewed_dossier_sources import read_frozen_draft
from infrastructure.legal_sources.eurlex import EURLexCatalog
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions


@dataclass(frozen=True, slots=True)
class EUReviewedDossierService:
    """Trusted composition only; never construct from request JSON or URLs."""

    operator_for: Callable[[str, datetime], EUOperatorScope | None]
    check: Callable[[EUOperatorScope, AnchoredEUQuote, datetime], EUQuoteResult]
    prepare: Callable[[EUOperatorScope, datetime], tuple[
        Callable[[AnchoredEUQuote], EUQuoteResult], Callable[[], bool]
    ] | None] | None = None


    @classmethod
    def from_reviewed_ports(
        cls, *,
        operator_for: Callable[[str, datetime], EUOperatorScope | None],
        catalog_for: Callable[[EUOperatorScope], EURLexCatalog],
        released_selection_for: Callable[[str, str, datetime], LegalCorpusConfig | None],
        registered_uri: Callable[[str], str | None],
        publication_for: Callable[[str], PublicationBinding],
    ) -> EUReviewedDossierService:
        def resolve(scope: EUOperatorScope, anchor: AnchoredEUQuote, now: datetime) -> EUQuoteResult:
            return check_reviewed_eu_quote(
                operator=scope, catalog=catalog_for(scope), released_selection_for=released_selection_for,
                registered_uri=registered_uri, publication_for=publication_for, scope=scope.scope, now=now,
                instrument_label=anchor.instrument, locator=anchor.locator, language=anchor.language,
                requested=anchor.date_requested, representation=anchor.representation,
                quote=anchor.quote, edition_celex=anchor.edition_celex, date_basis="draft_stated_date",
            )

        return cls(operator_for, resolve)


def create_eu_dossier_router(store: DossierStore | None, service: EUReviewedDossierService | None) -> APIRouter:
    router = APIRouter()
    if store is None or service is None or getattr(store, "rights_gate", None) is None:
        return router
    dossier_store, configured = store, service

    @router.get("/v2/matters/{case_id}/briefs/{brief_id}/dossier/snapshots/{snapshot_hash}/eu-legal-check")
    def check_reviewed_eu_dossier(
        case_id: str, brief_id: str, snapshot_hash: str, response: Response,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        if not re.fullmatch(r"[a-f0-9]{64}", snapshot_hash):
            raise HTTPException(422, "invalid snapshot identity")
        bearer = _token(authorization)
        report = dossier_store.frozen_report(bearer, case_id, brief_id, snapshot_hash)
        if (report.get("case_id"), report.get("brief_id"), report.get("snapshot_hash")) != (case_id, brief_id, snapshot_hash):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        dossier_store.require_current_processing_scope(bearer, report)
        now = datetime.now(UTC)
        scope = configured.operator_for(case_id, now)
        if scope is None:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        def default_resolver(anchor: AnchoredEUQuote) -> EUQuoteResult:
            return configured.check(scope, anchor, now)
        resolve: Callable[[AnchoredEUQuote], EUQuoteResult] = default_resolver
        validate_approval = None
        if configured.prepare is not None:
            prepared = configured.prepare(scope, now)
            if prepared is None:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            resolve, validate_approval = prepared
        original = read_frozen_draft(dossier_store, bearer, report)
        try:
            text = next(
                r.text for r in extract_docx_text_regions(original).regions if r.part == "word/document.xml"
            )
            anchors = anchored_eu_quotes(text)
        except (ValueError, StopIteration) as exc:
            raise HTTPException(422, "explicit EU citation scope unavailable") from exc
        rows = []
        for anchor in anchors:
            item = resolve(anchor) if scope.celex == anchor.instrument else EUQuoteResult(
                "UNDETERMINED", "instrument_outside_approved_scope",
            )
            # No source text, contentURL, provider invocation, or legal applicability claim.
            rows.append({
                "reference_id": anchor.reference_id, "region": "word/document.xml",
                "start": anchor.start, "end": anchor.end,
                "instrument": anchor.instrument, "locator": anchor.locator, "language": anchor.language,
                "date_requested": anchor.date_requested.isoformat(), "date_basis": "draft_stated_date", "edition_celex": anchor.edition_celex,
                "status": item.status, "reason": item.reason, "source_basis": item.source_basis,
                "claim_support": "not_assessed",
            })
        # Keep release and matter rights fresh before emitting attested metadata.
        fresh = dossier_store.frozen_report(bearer, case_id, brief_id, snapshot_hash)
        if fresh != report:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        dossier_store.require_current_processing_scope(bearer, fresh)
        if (
            configured.operator_for(case_id, datetime.now(UTC)) != scope
            or (validate_approval is not None and not validate_approval())
        ):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        payload = {
            "schema": "caseproof-reviewed-eu-dossier-v1", "case_id": case_id, "brief_id": brief_id,
            "snapshot_hash": snapshot_hash, "draft_sha256": hashlib.sha256(original).hexdigest(),
            "release_sha256": scope.release_sha256, "logical_pack_sha256": scope.logical_pack_sha256,
            "reviewed_manifest_sha256": scope.reviewed_manifest_sha256,
            "edition_catalog_sha256": scope.edition_catalog_sha256,
            "rows": rows, "claim_support": "not_assessed",
            "source_selection_basis": "approved_at_inspection_not_frozen_history",
            "inspected_at": now.isoformat(),

        }
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-CaseProof-Snapshot"] = snapshot_hash
        return {**payload, "server_receipt": dossier_store.receipt(payload)}

    return router
