"""Authenticated, explicit consent records for the development deep-review host."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, TypeVar

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from application.litigation.content_release import ContentRelease
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_selected_claim import SelectionUnavailable, rebound_quote
from apps.api.requesty_multipass_adapter import LunaMultipassAdvisor
from apps.api.review_content_grants import MAX_GRANT_SECONDS, REVIEW_CONSENT_TERMS


class SignedConsentScope(Protocol):
    @property
    def rights_gate(self) -> object | None: ...

    def current_draft_version(self, bearer: str, case: str) -> str: ...

    def require_current_model_scope(self, bearer: str, report: dict[str, Any]) -> None: ...

    def require_active_bundle_processing_rights(
        self, bearer: str, case_id: str, brief_id: str,
    ) -> None: ...

    def require_deep_review_issuer(
        self, bearer: str, case_id: str, *, verify_identity: bool = True,
    ) -> datetime | None: ...


class ConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    terms_version: str = Field(min_length=1, max_length=80)
    destination: str = Field(min_length=1, max_length=128)
    queue_item_id: str | None = Field(pattern=r"^lclaim-[a-f0-9]{32}$")


T = TypeVar("T", bound=SignedConsentScope)


def mount_native_consent(
    *,
    router: APIRouter,
    dossier_base: str,
    active: Callable[[str | None], tuple[T, str]],
    current_scope: Callable[[T, str, str, str, str], tuple[dict[str, Any], bytes]],
    respond: Callable[[dict[str, Any]], Response],
    multipass: LunaMultipassAdvisor,
    decision_destination: str | None,
) -> None:
    store = multipass.native_consent
    if store is None:
        return
    consent_path = dossier_base + "/snapshots/{snapshot_hash}/deep-review/consent"

    def signed(authorization: str | None) -> tuple[T, str]:
        dossier, bearer = active(authorization)
        if getattr(dossier, "rights_gate", None) is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return dossier, bearer

    def scope_receipt(case: str, brief: str) -> dict[str, Any]:
        return {
            "case_id": case,
            "brief_id": brief,
            "destination": multipass.destination,
            "terms_version": REVIEW_CONSENT_TERMS,
        }

    def validate_request(body: ConsentRequest, snapshot: str, if_match: str | None) -> None:
        if len(snapshot) != 64 or any(c not in "0123456789abcdef" for c in snapshot):
            raise HTTPException(422, "invalid snapshot")
        if if_match != "snapshot_id:" + snapshot:
            raise HTTPException(412, "snapshot precondition required")
        if body.terms_version != REVIEW_CONSENT_TERMS or body.destination != multipass.destination:
            raise HTTPException(412, "consent policy changed")

    @router.get(dossier_base + "/deep-review/consent-policy")
    def consent_policy(
        case_id: str, brief_id: str, authorization: str | None = Header(default=None),
    ) -> Response:
        dossier, bearer = signed(authorization)
        if not store.allows_native_scope(case_id, brief_id):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        dossier.require_deep_review_issuer(bearer, case_id, verify_identity=False)
        if dossier.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(412, "draft superseded")
        dossier.require_active_bundle_processing_rights(bearer, case_id, brief_id)
        return respond({
            "schema": "caseproof-deep-review-consent-policy-v1",
            **scope_receipt(case_id, brief_id),
        })

    @router.post(consent_path)
    def grant_deep_review_consent(
        case_id: str, brief_id: str, snapshot_hash: str, body: ConsentRequest,
        authorization: str | None = Header(default=None), if_match: str | None = Header(default=None),
    ) -> Response:
        dossier, bearer = signed(authorization)
        validate_request(body, snapshot_hash, if_match)
        if not store.allows_native_scope(case_id, brief_id):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        identity_expires = dossier.require_deep_review_issuer(bearer, case_id)
        now = datetime.now(UTC)
        if identity_expires is None or identity_expires <= now:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        report, original = current_scope(dossier, bearer, case_id, brief_id, snapshot_hash)
        ref = body.queue_item_id
        if ref is not None:
            if decision_destination != multipass.destination:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            item = multipass.resolve_queue_item(report, bearer, ref)
            if item is None:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            try:
                rebound_quote(item, original, report, ref)
            except SelectionUnavailable:
                raise HTTPException(412, "claim anchor changed") from None
            if (item.get("decision1_eligibility") != "eligible_on_selection"
                    or item.get("quote_omits_paragraph_qualifier") is not False):
                raise HTTPException(409, "selection not eligible")
        dossier.require_current_model_scope(bearer, report)
        release = ContentRelease(
            case_id=case_id, brief_id=brief_id, snapshot_hash=snapshot_hash,
            reference_id=ref, destination=multipass.destination,
            caller_digest=hashlib.sha256(bearer.encode()).hexdigest(),
            expires_at=min(identity_expires, datetime.now(UTC) + timedelta(seconds=MAX_GRANT_SECONDS)),
        )
        try:
            stored = store.record_grant(release, REVIEW_CONSENT_TERMS)
        except ValueError:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        return respond({
            "schema": "caseproof-deep-review-consent-v1",
            **scope_receipt(case_id, brief_id),
            "snapshot_hash": snapshot_hash,
            "queue_item_id": ref,
            "status": "granted",
            "expires_at": stored.expires_at.isoformat(),
        })

    @router.delete(consent_path)
    def revoke_deep_review_consent(
        case_id: str, brief_id: str, snapshot_hash: str, body: ConsentRequest,
        authorization: str | None = Header(default=None), if_match: str | None = Header(default=None),
    ) -> Response:
        dossier, bearer = signed(authorization)
        validate_request(body, snapshot_hash, if_match)
        # Reconfirm signed matter visibility, but do not require the old version to
        # be current or open protected documents simply to withdraw permission.
        dossier.current_draft_version(bearer, case_id)
        try:
            store.revoke_grant(case_id, brief_id, snapshot_hash, bearer, body.queue_item_id, multipass.destination)
        except ValueError:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        return respond({
            "schema": "caseproof-deep-review-consent-v1",
            **scope_receipt(case_id, brief_id),
            "snapshot_hash": snapshot_hash,
            "queue_item_id": body.queue_item_id,
            "status": "revoked",
            "expires_at": None,
        })
