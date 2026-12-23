"""Allowlisted edition identities in signed dossier manifests; no statutory/draft text or AI."""
from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from application.litigation.dossier_legal_findings import legal_row_basis
from application.litigation.edition_resolution import EditionResolutionView
from application.litigation.statutory_occurrence import DocumentArticleRoutes, UnassessedArticleInventory
from application.litigation.statutory_provenance import StatutoryProvenance

_HEX = re.compile(r"[a-f0-9]{64}\Z")
_REF = re.compile(r"law-[a-f0-9]{64}\Z")
_STATUS = {"not_configured", "corpus_unavailable", "checked_scope", "partial_scope"}
_EDITION_KEYS = {"act", "article", "language", "edition", "original_sha256", "derived_sha256",
                 "source_kind", "acquired_at", "consolidated"}


def _text(value: object, max_len: int) -> bool:
    return type(value) is str and 0 < len(value) <= max_len


def _digest(value: object) -> bool:
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def statutory_evidence(report: dict[str, Any]) -> dict[str, Any] | None:
    """Build only from a new, frozen check; an old report cannot acquire today's evidence."""
    check = report.get("legal_check")
    if check is not None and not isinstance(check, dict):
        raise ValueError("invalid frozen legal check")
    if check is None or check.get("edition_evidence_schema") is None:
        return None  # Legacy reports have no such attestation.
    if type(check["edition_evidence_schema"]) is not int or check["edition_evidence_schema"] != 1 or check.get("status") not in _STATUS or check.get("claim_support") != "not_assessed":
        raise ValueError("invalid frozen legal scope")
    pack = check.get("corpus_pack_sha256")
    if (pack is not None and not _digest(pack)) or (check["status"] in {"checked_scope", "partial_scope"} and not _digest(pack)):
        raise ValueError("invalid frozen corpus digest")
    selection: dict[str, Any] = {}
    if "reviewed_manifest_sha256" in check:
        if not _digest(check["reviewed_manifest_sha256"]):
            raise ValueError("invalid reviewed corpus manifest")
        selection["reviewed_manifest_sha256"] = check["reviewed_manifest_sha256"]
    if "reviewed_release_sha256" in check:
        if not _digest(check["reviewed_release_sha256"]) or "reviewed_manifest_sha256" not in selection:
            raise ValueError("invalid frozen statutory release")
        selection["reviewed_release_sha256"] = check["reviewed_release_sha256"]
    if "dataset_scope" in check:
        if check["dataset_scope"] != "synthetic_fixture_not_authority":
            raise ValueError("invalid statutory dataset scope")
        selection["dataset_scope"] = check["dataset_scope"]
    choices = report.get("legal_edition_bindings", {})
    if not isinstance(choices, dict):
        raise ValueError("invalid lawyer edition bindings")
    rows = check.get("rows")
    skipped = check.get("skipped_regions")
    omitted = check.get("omitted_rows")
    if (not isinstance(rows, list) or len(rows) > 200 or type(omitted) is not int or omitted < 0
            or not isinstance(skipped, list) or any(not _text(v, 512) for v in skipped)):
        raise ValueError("invalid frozen legal scope counts")
    findings = {f.get("reference_id"): f for f in report.get("findings", []) if f.get("finding_kind") == "legal"}
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid frozen legal row")
        ref = row.get("reference_id")
        if not isinstance(ref, str) or not _REF.fullmatch(ref) or ref in seen:
            raise ValueError("invalid frozen legal reference")
        seen.add(ref)
        f = findings.get(ref)
        a, b = row.get("start"), row.get("end")
        if (not f or f.get("region") != row.get("region") or not _text(row.get("region"), 512)
                or f.get("offsets") != {"start": a, "end": b} or type(a) is not int or type(b) is not int or not 0 <= a < b
                or f.get("legal_status") != row.get("status") or f.get("legal_reason") != row.get("reason")
                or row.get("status") not in {"PASS", "FAIL", "UNVERIFIED", "UNDETERMINED"}
                or not _text(row.get("reason"), 200) or f.get("legal_basis_sha256") != legal_row_basis(row)
                or f.get("legal_corpus_pack_sha256") != pack or f.get("legal_corpus_text_sha256") != row.get("source_sha256")
                or f.get("legal_corpus_version") != row.get("corpus_version")):
            raise ValueError("legal reference does not match frozen finding")
        edition = row.get("edition_source")
        if edition is not None:
            if (not isinstance(edition, dict) or set(edition) != _EDITION_KEYS
                    or not _digest(edition["original_sha256"]) or not _digest(edition["derived_sha256"])
                    or edition["derived_sha256"] != row.get("source_sha256") or edition["article"] != row.get("article")
                    or edition["edition"] != row.get("corpus_version") or type(edition["consolidated"]) is not bool
                    or any(not _text(edition[k], 256) for k in ("act", "article", "language", "edition", "source_kind", "acquired_at"))):
                raise ValueError("invalid frozen statutory edition")
        elif row.get("source_sha256") is not None or row.get("corpus_version") is not None:
            raise ValueError("bound article missing edition evidence")
        metadata = {}
        for field, validator in (("edition_resolution", EditionResolutionView),
                                 ("reviewed_provenance", StatutoryProvenance)):
            if row.get(field) is not None:
                obj = validator.model_validate_json(json.dumps(row[field]))
                metadata[field] = obj.model_dump(mode="json")
        if (prov := metadata.get("reviewed_provenance")) and (
            "reviewed_manifest_sha256" in selection and prov["manifest_sha256"] != selection["reviewed_manifest_sha256"]
        ):
            raise ValueError("frozen provision differs from the reviewed manifest")
        if prov and "reviewed_release_sha256" in selection and prov["release_sha256"] != selection["reviewed_release_sha256"]:
            raise ValueError("frozen provision differs from the reviewed release")
        if ref in choices:
            choice = choices[ref]
            resolution = metadata.get("edition_resolution")
            if (not isinstance(choice, dict) or set(choice) != {
                    "reference_id", "edition_id", "request_id", "actor_id", "catalog_sha256", "parent_snapshot_hash"
                } or choice["reference_id"] != ref or not resolution or resolution["state"] != "pinned_text"
                or resolution["selected_edition_id"] != choice["edition_id"]
                or resolution["catalog_sha256"] != choice["catalog_sha256"]
                or not _digest(choice["parent_snapshot_hash"])
                or any(not isinstance(choice[k], str) or str(UUID(choice[k])) != choice[k] for k in ("request_id", "actor_id"))):
                raise ValueError("invalid frozen lawyer edition choice")
            metadata["lawyer_edition_choice"] = dict(choice)
        if "reviewed_provenance" in metadata and edition is None:
            raise ValueError("reviewed provenance has no bound edition")
        result.append({"reference_id": ref, "region": row["region"], "start": a, "end": b,
                       "article": row.get("article"), "status": row["status"], "reason": row["reason"],
                       "finding_basis_sha256": f["legal_basis_sha256"], **metadata,
                       "edition_source": dict(edition) if edition is not None else None})
    if set(findings) != seen or set(choices) - seen:
        raise ValueError("frozen statutory reference set mismatch")
    source_less = {}
    if check.get("unassessed_article_inventory") is not None:
        if result or check["status"] not in {"not_configured", "corpus_unavailable"}:
            raise ValueError("draft-only inventory mixed with a checked source")
        # No client wording, excerpts or legal findings. Do not synthesize missing
        # locations in older signed manifests using the current parser.
        inventory = UnassessedArticleInventory.model_validate(check["unassessed_article_inventory"])
        source_less["unassessed_article_inventory"] = inventory.model_dump(mode="json")
    if check.get("document_article_routes") is not None:
        routes = DocumentArticleRoutes.model_validate(check["document_article_routes"])
        source_less["document_article_routes"] = routes.model_dump(mode="json")
    return {"schema": "caseproof-statutory-evidence-v1", "status": check["status"], "corpus_pack_sha256": pack,
            **selection, **source_less, "claim_support": "not_assessed", "rows": result, "omitted_rows": omitted, "skipped_regions": list(skipped)}


def citation_only_export(report: dict[str, Any]) -> dict[str, Any]:
    """The dossier export grant is not a law publisher's reproduction grant.

    Never mutate the signed input. Pre-extension releases remain reproducible.
    This conservative export copies identities and outcomes, not external law excerpts.
    The lawyer's own supplied Word document is of course retained in the derivative.
    """
    law = statutory_evidence(report)
    if law is None or not law["rows"]:
        return report
    check = report["legal_check"]
    # Preserve the frozen scope and citation offsets so readers can find the row again.
    legal = {key: check[key] for key in ("status", "edition_evidence_schema", "corpus_pack_sha256", "claim_support",
                                         "scanned_regions", "skipped_regions", "omitted_rows")}
    legal.update({k: law[k] for k in ("reviewed_manifest_sha256", "reviewed_release_sha256", "dataset_scope") if k in law})
    if "document_article_routes" in law:
        legal["document_article_routes"] = law["document_article_routes"]
    safe_rows = []
    for row in check["rows"]:
        safe = {key: row.get(key) for key in ("region", "reference_id", "start", "end", "citation", "status",
                "reason", "article", "corpus_version", "source_uri", "source_sha256", "edition_source")}
        safe.update(draft_context="", draft_context_truncated=True, quote=None, article_excerpt=None,
                    article_excerpt_truncated=True, semantic_advisory=None)
        safe_rows.append(safe)
    legal["rows"] = safe_rows
    return {**report, "legal_check": legal,
            "statutory_export": {"mode": "citation_metadata_only", "source_text_reproduced": False, "evidence": law},
            "findings": [{**f, "legal_semantic_advisory": None} if f.get("finding_kind") == "legal" else f
                         for f in report["findings"]]}
