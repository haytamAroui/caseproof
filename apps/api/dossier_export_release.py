"""Bounded, version-bound reviewed delivery. A release is not a legal certificate."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal, cast
from urllib.parse import quote
from uuid import UUID

from docx import Document
from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from application.capacity_envelope import CAPACITY_POLICY
from application.extraction.contracts import ExtractionError
from application.litigation.release_completeness import (
    ReleaseIntegrityError,
    select_release_scope,
)
from application.litigation.release_completeness import (
    release_completeness as evaluate_completeness,
)
from application.litigation.report_projection import canonical as canonical_report
from application.litigation.report_projection import render_dossier_export
from application.litigation.reviewed_release_projection import PROJECTION_NOTICE, project_reviewed_release
from application.litigation.statutory_release import statutory_evidence
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.export_rights_manifest import (
    attest_export_rights,
    validate_export_rights,
)
from infrastructure.parsers.dossier_docx_export import annotated_docx
from infrastructure.parsers.filing_pdf_parity_adapter import (
    MAX_FILING_PDF_BYTES,
    check_filing_pdf_parity,
)

HEX64 = r"^[0-9a-f]{64}$"
ACK_VERSION = "caseproof-release-ack-v1"
ACK_INTENT = "AUTHORIZE_REVIEW_RECORD_RELEASE"
ACK_NOTICE = (
    "I authorize creation of this immutable CaseProof review record for the "
    "displayed snapshot, review scope and limitations. This is not a legal "
    "signature, filing approval or certification of the dossier."
)
FORMATS = ("json", "markdown", "docx")
LIMITS = {
    "json": int(CAPACITY_POLICY["max_export_json_bytes"]),
    "markdown": int(CAPACITY_POLICY["max_export_markdown_bytes"]),
    "docx": int(CAPACITY_POLICY["max_export_docx_bytes"]),
}
MEDIA = {
    "json": "application/json",
    "markdown": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


async def read_bound_filing_pdf(request: Request, expected_length: int, expected_sha256: str) -> bytes:
    """Bound the received stream as well as the declared size before any parsing."""
    if not 0 < expected_length <= MAX_FILING_PDF_BYTES:
        raise HTTPException(422, "filing PDF exceeds supported size limit")
    body = bytearray()
    digest = hashlib.sha256()
    try:
        async for chunk in request.stream():
            if len(chunk) > expected_length - len(body):
                raise HTTPException(422, "filing PDF length or SHA-256 mismatch")
            body.extend(chunk)
            digest.update(chunk)
    except ClientDisconnect:
        raise HTTPException(422, "filing PDF body incomplete") from None
    if len(body) != expected_length or not hmac.compare_digest(digest.hexdigest(), expected_sha256):
        raise HTTPException(422, "filing PDF length or SHA-256 mismatch")
    return bytes(body)


class ReleaseCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    release_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
    snapshot_hash: str = Field(pattern=HEX64)
    release_type: Literal["complete_review", "partial_review"] = "complete_review"
    partial_acknowledged: bool = False
    release_acknowledged: Literal[True]
    acknowledgement_version: Literal["caseproof-release-ack-v1"]


def checked_acknowledgement(value: object, *, release_id: str, snapshot_hash: str) -> None:
    """Validate a frozen release acknowledgment without trusting browser identity."""
    if not isinstance(value, dict) or set(value) != {
        "schema", "intent", "actor_id", "actor_label", "actor_label_type",
        "release_id", "snapshot_hash", "release_type", "acknowledged_at",
        "notice",
    }:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    try:
        actor = str(UUID(value["actor_id"]))
        timestamp = datetime.fromisoformat(value["acknowledged_at"].replace("Z", "+00:00"))
    except (ValueError, TypeError, KeyError, AttributeError):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
    if (
        value["schema"] != ACK_VERSION
        or value["intent"] != ACK_INTENT
        or value["notice"] != ACK_NOTICE
        or actor != value["actor_id"]
        or not isinstance(value["actor_label"], str)
        or not 1 <= len(value["actor_label"]) <= 254
        or any(ord(char) < 32 for char in value["actor_label"])
        or value["actor_label_type"] not in ("confirmed_email", "account_id")
        or value["release_id"] != release_id
        or value["snapshot_hash"] != snapshot_hash
        or value["release_type"] not in ("complete_review", "partial_review")
        or timestamp.tzinfo is None
        or timestamp.utcoffset() is None
    ):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _checked_artifacts(report: dict[str, Any], original: bytes) -> dict[str, bytes]:
    """One frozen source report generates all formats without machine reassessment."""
    try:
        projected, _ = project_reviewed_release(report)
        # v1 release has no typed, authorized AI-summary contract. Do not copy
        # arbitrary advisory content into any signed derivative. Frozen input
        # remains unchanged; historic stored artifacts are never regenerated.
        projected.pop("ai_summary", None)
        artifacts = {
            "json": render_dossier_export(projected, "json").encode("utf-8"),
            "markdown": render_dossier_export(projected, "markdown").encode("utf-8"),
        }
        # Check cheaper output limits before building the DOCX derivative.
        for kind, raw in artifacts.items():
            if not 0 < len(raw) <= LIMITS[kind]:
                raise HTTPException(422, "export exceeds supported size; no release created")
        artifacts["docx"] = annotated_docx(original, projected)
        if not 0 < len(artifacts["docx"]) <= LIMITS["docx"]:
            raise HTTPException(422, "export exceeds supported size; no release created")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "unsupported export structure; no release created") from None
    # Independent parsing of actual output; a ZIP signature is not a DOCX proof.
    try:
        Document(io.BytesIO(artifacts["docx"]))
    except (ValueError, OSError, KeyError, TypeError):
        raise HTTPException(422, "generated DOCX cannot be reopened") from None
    return artifacts


def _validate_frozen_report(report: dict[str, Any]) -> None:
    """Reject invalid backend data before preview or artifact creation."""
    sources = report.get("sources")
    decisions = report.get("human_decisions")
    findings = report.get("findings")
    if (
        not all(
            isinstance(report.get(key), str) and report[key]
            for key in ("case_id", "brief_id", "snapshot_hash", "bundle_signature")
        )
        or not isinstance(report.get("coverage"), dict)
        or not isinstance(sources, list)
        or not sources
        or not isinstance(decisions, list)
        or not isinstance(findings, list)
        or not all(isinstance(finding, dict) for finding in findings)
    ):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    for row in sources:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) and row[key] for key in ("version_id", "sha256", "role")
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    if any(re.fullmatch(HEX64, row["sha256"]) is None for row in sources):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    if len({row["version_id"] for row in sources}) != len(sources):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    if not all(isinstance(d, dict) and isinstance(d.get("request_id"), str) for d in decisions):
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    for finding in findings:
        if not isinstance(finding.get("reference_id"), str) or not finding["reference_id"]:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if finding.get("version_id") is not None and not isinstance(finding["version_id"], str):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        visual = finding.get("visual_assessment", {})
        if (
            not isinstance(visual, dict)
            or not isinstance(visual.get("regions", []), list)
            or not all(isinstance(region, dict) for region in visual.get("regions", []))
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)


def release_completeness(report: dict[str, Any]) -> dict[str, Any]:
    try:
        return evaluate_completeness(report)
    except ReleaseIntegrityError:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None


def release_manifest(
    report: dict[str, Any],
    artifacts: dict[str, bytes],
    *,
    release_scope: dict[str, Any] | None = None,
    rights_attestation: dict[str, Any] | None = None,
    release_acknowledgement: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """No general VERIFIED flag: scopes, abstentions and decisions remain separate."""
    _validate_frozen_report(report)
    policy = release_completeness(report)
    if release_scope is None:
        release_scope = select_release_scope(policy, "complete_review", False)
    else:
        try:
            expected = select_release_scope(
                policy, release_scope["release_type"], release_scope["partial_acknowledged"]
            )
        except (KeyError, ValueError, TypeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if release_scope != expected:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    try:
        frozen_law = statutory_evidence(report)
        projection: dict[str, Any] | None = None
        if "json" in artifacts:
            _, projection = project_reviewed_release(report)
            # The signed manifest must describe the actual JSON derivative,
            # not just the intended omission policy. Legacy single-format
            # validation helpers need not claim this new projection.
            derivative = json.loads(artifacts["json"])
            if not isinstance(derivative, dict) or derivative.get("visual_export_projection") != projection:
                raise ValueError("reviewed JSON projection mismatch")
    except ValueError:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
    sources = report["sources"]
    if rights_attestation is not None:
        validate_export_rights(rights_attestation, sources)
    decisions = report["human_decisions"]
    selected = []
    for row in sources:
        selected.append(
            {
                "version_id": row["version_id"],
                "sha256": row["sha256"],
                "role": row["role"],
            }
        )
    # Link destination paths are derived exclusively from frozen source IDs and
    # the selected finding, not from external URL fields or caller input.
    source_by_id = {
        row["version_id"]: row for row in selected if row["role"] in {"exhibit", "draft", "inventory"}
    }
    case_path = quote(str(report["case_id"]), safe="")
    brief_path = quote(str(report["brief_id"]), safe="")
    snapshot_path = quote(str(report["snapshot_hash"]), safe="")
    original_base = f"/v2/matters/{case_path}/briefs/{brief_path}/dossier/history/{snapshot_path}/sources"
    source_links = [
        {
            "version_id": row["version_id"],
            "role": row["role"],
            "sha256": row["sha256"],
            "original_path": f"{original_base}/{quote(str(row['version_id']), safe='')}/original",
        }
        for row in selected
    ]
    reference_links = []
    for finding in report["findings"]:
        reference = finding.get("reference_id")
        version = finding.get("version_id")
        if not reference or not version or version not in source_by_id:
            continue
        page = finding.get("pdf_page")
        mapped = finding.get("page_mapping") == "mapped"
        physical = page if mapped and type(page) is int and page > 0 else None
        reference_links.append(
            {
                "reference_id": reference,
                "source_version_id": version,
                "original_sha256": source_by_id[version]["sha256"],
                "pdf_page": physical,
                "viewer_path": (
                    f"/matters/{case_path}/briefs/{brief_path}"
                    f"?snapshot={snapshot_path}&finding={quote(reference, safe='')}"
                ),
                "page_space": "physical_pdf_page" if physical is not None else "unmapped",
            }
        )
    return {
        "schema": "caseproof-reviewed-release-v1",
        **({"statutory_evidence": frozen_law} if frozen_law is not None else {}),
        **({"visual_export_projection": projection} if projection is not None else {}),
        "case_id": report["case_id"],
        "brief_id": report["brief_id"],
        "snapshot_hash": report["snapshot_hash"],
        "bundle_signature": report["bundle_signature"],
        "confirmation_id": report.get("confirmation_id"),
        "sources": selected,
        "source_links": source_links,
        "reference_links": reference_links,
        "coverage": report["coverage"],
        "finding_count": len(report["findings"]),
        "review_count": len(decisions),
        "review_completeness": release_scope,
        "review_request_ids": [d["request_id"] for d in decisions],
        "review_sha256": _hash(canonical_report(decisions).encode()),
        "reviewer_ids": sorted({str(d["reviewer_id"]) for d in decisions}),
        **(
            {"release_acknowledgement": release_acknowledgement}
            if release_acknowledgement is not None else {}
        ),
        **({"rights_attestation": rights_attestation} if rights_attestation is not None else {}),
        "artifacts": {
            kind: {"sha256": _hash(raw), "byte_length": len(raw), "media_type": MEDIA[kind]}
            for kind, raw in artifacts.items()
        },
        "limitations": [
            "Machine checks are not semantic legal support or filing approval.",
            "Unchecked, incomplete and OCR-unreliable regions remain explicitly unresolved.",
            "This release is a frozen historical artifact, not a statement of currentness.",
            *([PROJECTION_NOTICE] if projection is not None else []),
        ],
    }


def verify_signed_export_artifact(
    manifest: dict[str, Any],
    artifact_bytes: bytes,
    *,
    kind: str,
    verify_receipt: Callable[[dict[str, Any], str], bool],
    expected_case_id: str,
    expected_brief_id: str,
    expected_release_id: str,
    expected_snapshot_hash: str,
    expected_source_sha256: str | None = None,
    expected_review_request_ids: list[str] | None = None,
    expected_review_sha256: str | None = None,
    expected_statutory_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Independently verify a downloaded signed export artifact against its manifest.

    Checks schema, matter/draft/release/snapshot bindings, optional reviewed-source
    and review-decision bindings, canonical manifest_sha256, HMAC server_receipt,
    and artifact SHA-256 + byte_length. Never requires false byte equality between
    an annotated DOCX derivative and the original reviewed DOCX source.
    """
    from apps.api.dossier_journey import canonical

    if not isinstance(manifest, dict) or kind not in MEDIA:
        raise ValueError("INVALID_MANIFEST_OR_ARTIFACT_KIND")
    if "release_acknowledgement" in manifest:
        checked_acknowledgement(
            manifest["release_acknowledgement"],
            release_id=expected_release_id,
            snapshot_hash=manifest.get("snapshot_hash", ""),
        )
    if manifest.get("schema") != "caseproof-reviewed-release-v1":
        raise ValueError("MANIFEST_SCHEMA_MISMATCH")
    if manifest.get("case_id") != expected_case_id:
        raise ValueError("CROSS_DOSSIER_CASE_MISMATCH")
    if manifest.get("brief_id") != expected_brief_id:
        raise ValueError("REVISION_BRIEF_ID_MISMATCH")
    if manifest.get("release_id") != expected_release_id:
        raise ValueError("RELEASE_ID_MISMATCH")
    if manifest.get("snapshot_hash") != expected_snapshot_hash or len(expected_snapshot_hash) != 64:
        raise ValueError("SNAPSHOT_HASH_MISMATCH")
    if "rights_attestation" in manifest:
        validate_export_rights(manifest["rights_attestation"], manifest.get("sources", []))
    if expected_source_sha256 is not None:
        draft_hashes = [
            row.get("sha256")
            for row in manifest.get("sources", [])
            if isinstance(row, dict) and row.get("version_id") == expected_brief_id and row.get("role") == "draft"
        ]
        if draft_hashes != [expected_source_sha256]:
            raise ValueError("REVIEWED_SOURCE_SHA256_MISMATCH")
    if expected_review_request_ids is not None and manifest.get("review_request_ids") != expected_review_request_ids:
        raise ValueError("STALE_REVIEW_DECISIONS_MISMATCH")
    if expected_review_sha256 is not None and manifest.get("review_sha256") != expected_review_sha256:
        raise ValueError("REVIEW_DIGEST_MISMATCH")

    if expected_statutory_evidence is not None and manifest.get("statutory_evidence") != expected_statutory_evidence:
        raise ValueError("STATUTORY_EVIDENCE_BINDING_MISMATCH")

    receipt = manifest.get("server_receipt")
    unsigned = {key: value for key, value in manifest.items() if key != "server_receipt"}
    claimed_hash = unsigned.get("manifest_sha256")
    unsigned_without_hash = {key: value for key, value in unsigned.items() if key != "manifest_sha256"}
    recomputed_hash = _hash(canonical(unsigned_without_hash).encode())
    if (
        not isinstance(claimed_hash, str)
        or len(claimed_hash) != 64
        or not hmac.compare_digest(claimed_hash, recomputed_hash)
    ):
        raise ValueError("MANIFEST_SUBSTITUTED_OR_TAMPERED")
    if not isinstance(receipt, str) or len(receipt) != 64 or not verify_receipt(unsigned, receipt):
        raise ValueError("INVALID_MANIFEST_SIGNATURE")

    artifacts = manifest.get("artifacts")
    meta = artifacts.get(kind) if isinstance(artifacts, dict) else None
    if not isinstance(meta, dict):
        raise ValueError("ARTIFACT_ENTRY_MISSING")
    actual_sha = _hash(artifact_bytes)
    if meta.get("sha256") != actual_sha or meta.get("byte_length") != len(artifact_bytes):
        raise ValueError("ARTIFACT_BYTES_HASH_MISMATCH")
    return {
        "verified": True,
        "artifact_kind": kind,
        "artifact_sha256": actual_sha,
        "byte_length": len(artifact_bytes),
        "manifest_sha256": recomputed_hash,
        "case_id": expected_case_id,
        "brief_id": expected_brief_id,
        "snapshot_hash": expected_snapshot_hash,
        "release_id": expected_release_id,
    }


def require_citation_export(store: Any, case: str, law: Any, *, historical: bool = False) -> None:
    # This is a separate, revocable right. The lawyer's grant on the Word
    # does not license a publisher's citations, excerpts or originals.
    if not isinstance(law, dict) or "reviewed_manifest_sha256" not in law:
        return  # Pre-governance formats keep their own signed, historical contract.
    library = getattr(store, "reviewed_law_library", None)
    if library is None:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    try:
        # The very same check accepts frozen report rows before signing and the citation-only
        # rows in a verified release receipt afterwards. Do not query today's article as a replacement.
        releases = {row["reviewed_provenance"]["release_sha256"] for row in law["rows"] if row.get("reviewed_provenance")}
        if law.get("reviewed_release_sha256") is not None:
            releases.add(law["reviewed_release_sha256"])
        catalogs = {row["edition_resolution"]["catalog_sha256"] for row in law["rows"] if row.get("edition_resolution")}
        if len(releases) > 1 or len(catalogs) > 1:
            raise ValueError("inconsistent signed statutory selection")
        library.require_citation_export(
            case, manifest_sha256=law["reviewed_manifest_sha256"],
            frozen_release_sha256=next(iter(releases), None), frozen_catalog_sha256=next(iter(catalogs), None),
            logical_pack_sha256=law["corpus_pack_sha256"], historical=historical,
        )
    except (ValueError, KeyError) as exc:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED) from exc



def create_release_router(store: Any) -> APIRouter:
    """Always authenticate via the existing signed host and scoped release RPC."""
    from apps.api.dossier_journey import canonical, read_dossier_report
    from apps.api.litigation_evidence_app import _token

    router = APIRouter()
    base = "/v2/matters/{case_id}/briefs/{brief_id}/dossier/releases"

    def active(header: str | None) -> str:
        if store is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return _token(header)

    def check_id(value: str) -> str:
        try:
            uid = UUID(value)
        except ValueError:
            raise HTTPException(422, "invalid release identity") from None
        if str(uid) != value:
            raise HTTPException(422, "invalid release identity")
        return value

    def checked_manifest(raw: Any, case: str, brief: str, release_id: str) -> dict[str, Any]:
        """All replay, list, status and binary reads recheck the server receipt."""
        if not isinstance(raw, dict):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if "release_acknowledgement" in raw:
            checked_acknowledgement(
                raw["release_acknowledgement"],
                release_id=release_id,
                snapshot_hash=raw.get("snapshot_hash", ""),
            )
        if (
            raw.get("schema") != "caseproof-reviewed-release-v1"
            or raw.get("case_id") != case
            or raw.get("brief_id") != brief
            or raw.get("release_id") != release_id
            or not isinstance(raw.get("snapshot_hash"), str)
            or len(raw["snapshot_hash"]) != 64
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        # PR203 attestation is covered by the existing full-manifest HMAC.
        # Historical pre-203 signed releases without this extension remain
        # readable as legacy receipts, not retroactively rights-approved.
        if "rights_attestation" in raw:
            validate_export_rights(raw["rights_attestation"], raw.get("sources", []))
        receipt = raw.get("server_receipt")
        unsigned = {key: value for key, value in raw.items() if key != "server_receipt"}
        claimed_hash = unsigned.get("manifest_sha256")
        unsigned_without_hash = {key: value for key, value in unsigned.items() if key != "manifest_sha256"}
        verify = getattr(store, "verify_receipt", None)
        receipt_valid = (
            verify(unsigned, receipt)
            if callable(verify)
            else isinstance(receipt, str) and hmac.compare_digest(receipt, store.receipt(unsigned))
        )
        if (
            not isinstance(receipt, str)
            or not isinstance(claimed_hash, str)
            or len(receipt) != 64
            or len(claimed_hash) != 64
            or not hmac.compare_digest(claimed_hash, _hash(canonical(unsigned_without_hash).encode()))
            or not receipt_valid
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        require_citation_export(store, case, raw.get("statutory_evidence"), historical=True)
        return raw

    @router.get(base + "/preview")
    def preview(
        case_id: str, brief_id: str, snapshot_hash: str, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        bearer = active(authorization)
        if len(snapshot_hash) != 64 or any(ch not in "0123456789abcdef" for ch in snapshot_hash):
            raise HTTPException(422, "invalid snapshot")
        if store.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(409, "historical draft cannot be released as current")
        report, _ = read_dossier_report(store, bearer, case_id, brief_id, snapshot_hash, decisions=True)
        _validate_frozen_report(report)
        require_citation_export(store, case_id, report.get("legal_check"))
        gate = getattr(store, "rights_gate", None)
        if gate is not None:
            attest_export_rights(
                gate, bearer=bearer, case_id=case_id, sources=report["sources"],
            )
        policy = release_completeness(report)
        status = store.export_rpc(bearer, case_id, "authorize", None, {})
        actor = store.release_actor(bearer)
        if not status.get("authorized"):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return {
            "schema": "caseproof-release-preview-v1",
            "case_id": case_id,
            "brief_id": brief_id,
            "snapshot_hash": snapshot_hash,
            "finding_count": len(report["findings"]),
            "review_count": len(report["human_decisions"]),
            "coverage": report["coverage"],
            "formats": list(FORMATS),
            "release_ready": policy["can_release_complete"],
            "can_release": policy["can_release_complete"] or policy["can_release_partial"],
            "review_completeness": policy,
            "release_actor": actor,
            "acknowledgement_version": ACK_VERSION,
            "acknowledgement_notice": ACK_NOTICE,
            "limitations": [
                "Human review is not a legal certificate.",
                "Scope and abstentions remain visible.",
                PROJECTION_NOTICE,
            ],
        }

    @router.post(base)
    def release(
        case_id: str, brief_id: str, body: ReleaseCommand, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        bearer = active(authorization)
        # Check idempotent recovery FIRST. This path must not generate new bytes
        # after an acknowledged or lost-response release.
        actor = store.release_actor(bearer)
        existing = store.export_rpc(bearer, case_id, "status", str(body.release_id), {})
        if existing.get("state") == "released":
            if existing.get("snapshot_hash") != body.snapshot_hash or existing.get("brief_id") != brief_id:
                raise HTTPException(409, "release request identity already belongs to another snapshot")
            validated = checked_manifest(existing.get("manifest"), case_id, brief_id, str(body.release_id))
            if validated["snapshot_hash"] != body.snapshot_hash:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            frozen_ack = validated.get("release_acknowledgement")
            if not isinstance(frozen_ack, dict) or frozen_ack.get("actor_id") != actor["actor_id"]:
                raise HTTPException(409, "release identity already bound to another actor")
            frozen_scope = validated.get("review_completeness")
            if frozen_scope is not None:
                if not isinstance(frozen_scope, dict):
                    raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
                if (
                    frozen_scope.get("release_type") != body.release_type
                    or frozen_scope.get("partial_acknowledged") != body.partial_acknowledged
                ):
                    raise HTTPException(409, "release request identity already bound to another review scope")
            return cast(dict[str, Any], existing)
        if existing.get("state") != "absent":
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        if store.current_draft_version(bearer, case_id) != brief_id:
            raise HTTPException(409, "superseded draft cannot be released as current")
        report, original = read_dossier_report(
            store, bearer, case_id, brief_id, body.snapshot_hash, decisions=True
        )
        _validate_frozen_report(report)
        require_citation_export(store, case_id, report.get("legal_check"))
        policy = release_completeness(report)
        try:
            scope = select_release_scope(policy, body.release_type, body.partial_acknowledged)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        gate = getattr(store, "rights_gate", None)
        rights = (
            attest_export_rights(
                gate, bearer=bearer, case_id=case_id, sources=report["sources"],
            )
            if gate is not None else None
        )
        acknowledgement = {
            "schema": ACK_VERSION,
            "intent": ACK_INTENT,
            "actor_id": actor["actor_id"],
            "actor_label": actor["actor_label"],
            "actor_label_type": actor["actor_label_type"],
            "release_id": str(body.release_id),
            "snapshot_hash": body.snapshot_hash,
            "release_type": scope["release_type"],
            "acknowledged_at": datetime.now(UTC).isoformat(),
            "notice": ACK_NOTICE,
        }
        checked_acknowledgement(
            acknowledgement, release_id=str(body.release_id),
            snapshot_hash=body.snapshot_hash,
        )
        # Export derivatives disclose the same release scope signed in the
        # manifest, without changing or reassessing the frozen source report.
        export_report = {
            **report, "review_completeness": scope,
            "release_acknowledgement": acknowledgement,
        }
        artifacts = _checked_artifacts(export_report, original)
        manifest = release_manifest(
            report, artifacts, release_scope=scope, rights_attestation=rights,
            release_acknowledgement=acknowledgement,
        )
        manifest["release_id"] = str(body.release_id)
        manifest["manifest_sha256"] = _hash(canonical(manifest).encode())
        # The existing server-only snapshot receipt key attests the entire
        # released manifest. The browser never supplies signing authority.
        manifest["server_receipt"] = store.receipt(manifest)
        payload = {
            "manifest": manifest,
            "human_decisions": report["human_decisions"],
            "contents": {kind: base64.b64encode(raw).decode("ascii") for kind, raw in artifacts.items()},
        }
        if gate is not None:
            # Same policy version, not merely the same broad ALLOW, must still
            # hold before the trusted release write. The SQL trigger repeats
            # this check under the matter lock in the final transaction.
            latest = attest_export_rights(
                gate, bearer=bearer, case_id=case_id, sources=report["sources"],
            )
            if latest != rights:
                raise HTTPException(409, "source rights changed before release")
        require_citation_export(store, case_id, manifest.get("statutory_evidence"))
        result = store.export_rpc(bearer, case_id, "release", str(body.release_id), payload)
        if result.get("state") != "released" or result.get("manifest") != manifest:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return cast(dict[str, Any], result)

    @router.get(base)
    def list_releases(
        case_id: str, brief_id: str, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        bearer = active(authorization)
        result = store.export_rpc(bearer, case_id, "list", None, {"brief_id": brief_id})
        if not isinstance(result.get("releases"), list):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        for entry in result["releases"]:
            if not isinstance(entry, dict) or entry.get("state") != "released":
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            if entry.get("brief_id") != brief_id:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            identity = entry.get("release_id")
            if not isinstance(identity, str):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            validated = checked_manifest(entry.get("manifest"), case_id, brief_id, identity)
            if entry.get("snapshot_hash") != validated["snapshot_hash"]:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return cast(dict[str, Any], result)

    @router.get(base + "/{release_id}")
    def status(
        case_id: str, brief_id: str, release_id: str, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        bearer = active(authorization)
        result = store.export_rpc(bearer, case_id, "status", check_id(release_id), {})
        if result.get("state") == "absent":
            return cast(dict[str, Any], result)
        if result.get("state") != "released" or result.get("brief_id") != brief_id:
            raise HTTPException(404, "release not found")
        validated = checked_manifest(result.get("manifest"), case_id, brief_id, release_id)
        if result.get("snapshot_hash") != validated["snapshot_hash"]:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return cast(dict[str, Any], result)

    @router.get(base + "/{release_id}/artifacts/{kind}")
    def artifact(
        case_id: str,
        brief_id: str,
        release_id: str,
        kind: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        if kind not in FORMATS:
            raise HTTPException(404, "unsupported release format")
        bearer = active(authorization)
        record = store.export_rpc(bearer, case_id, "artifact", check_id(release_id), {"format": kind})
        manifest = checked_manifest(record.get("manifest"), case_id, brief_id, release_id)
        info = manifest.get("artifacts", {}).get(kind, {})
        try:
            raw = base64.b64decode(record["content_base64"], validate=True)
        except (KeyError, ValueError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        if (
            not 0 < len(raw) <= LIMITS[kind]
            or len(raw) != info.get("byte_length")
            or _hash(raw) != info.get("sha256")
        ):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return Response(
            raw,
            media_type=MEDIA[kind],
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": f"attachment; filename=caseproof-reviewed-{release_id}.{kind if kind != 'markdown' else 'md'}",
                "X-CaseProof-Export-SHA256": info["sha256"],
                "X-CaseProof-Export-Size": str(len(raw)),
                "X-CaseProof-Snapshot": manifest["snapshot_hash"],
            },
        )

    @router.post(base + "/filing-pdf-parity")
    async def filing_pdf_parity(
        case_id: str,
        brief_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        content_type: str | None = Header(default=None),
        x_caseproof_snapshot_hash: str | None = Header(default=None),
        x_caseproof_filing_pdf_sha256: str | None = Header(default=None),
        x_caseproof_byte_length: str | None = Header(default=None),
    ) -> JSONResponse:
        bearer = active(authorization)
        if not content_type or not content_type.split(";", 1)[0].strip().lower() == "application/pdf":
            raise HTTPException(422, "filing PDF must use application/pdf")
        if (
            not x_caseproof_snapshot_hash
            or re.fullmatch(HEX64, x_caseproof_snapshot_hash) is None
            or not x_caseproof_filing_pdf_sha256
            or re.fullmatch(HEX64, x_caseproof_filing_pdf_sha256) is None
        ):
            raise HTTPException(422, "valid snapshot and filing PDF SHA-256 headers required")
        try:
            expected_length = int(x_caseproof_byte_length or "")
        except ValueError:
            raise HTTPException(422, "valid byte-length header required") from None
        pdf_bytes = await read_bound_filing_pdf(request, expected_length, x_caseproof_filing_pdf_sha256)
        snapshot = x_caseproof_snapshot_hash

        def verify_bound_pdf() -> dict[str, Any]:
            # This is new processing of the signed Word (not historical artifact retrieval).
            # A missing rights adapter is not permission. Bind to the full frozen bundle,
            # recheck current PROCESS before extraction and once more before disclosure.
            if getattr(store, "rights_gate", None) is None:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            if store.current_draft_version(bearer, case_id) != brief_id:
                raise HTTPException(409, "superseded draft cannot be verified as current filing PDF")
            report, original = read_dossier_report(
                store, bearer, case_id, brief_id, snapshot, decisions=True
            )
            _validate_frozen_report(report)
            store.require_current_processing_scope(bearer, report)
            try:
                result = check_filing_pdf_parity(
                    original_docx=original,
                    filing_pdf=pdf_bytes,
                    case_id=case_id,
                    brief_id=brief_id,
                    snapshot_hash=snapshot,
                )
            except ExtractionError as exc:
                raise HTTPException(422, f"invalid_filing_pdf:{exc}") from None
            # The signed read also checks active bundle, confirmation and edition
            # head; never return newly extracted text after those become stale.
            current = store.frozen_report(bearer, case_id, brief_id, snapshot)
            store.require_current_processing_scope(bearer, current)
            return result

        result = await run_in_threadpool(verify_bound_pdf)
        return JSONResponse(
            content=result,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return router
