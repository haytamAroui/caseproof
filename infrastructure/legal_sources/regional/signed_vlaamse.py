"""Disabled by default, local-only regional source workspace; no HTTP fetcher, publisher or AI port."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from types import MappingProxyType
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from application.litigation.corpus import ArticleRecord
from application.litigation.corpus_release import Candidate
from application.litigation.edition_resolution import MAX_CATALOG_BYTES, decode_reviewed_editions
from application.litigation.issuing_authorities import (
    ACT,
    AMEND_ID,
    ARTICLE,
    BASE_ID,
    COLLECTION,
    JURISDICTIONS,
    KIND,
    LEGISLATURE,
    REGISTRY,
    SelectedProvision,
)
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.legal_source_registry import SourceRegistry
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    Operation,
    ProvenanceApproval,
    PublicationRights,
)
from application.litigation.regional_draft_lookup import RegionalAnchor, match_quote
from application.litigation.reviewed_selection import PublicationBinding
from application.litigation.statutory_provenance import ID, Digest
from infrastructure.legal_sources.regional.vlaamse_codex import (
    AmendmentChain,
    Proof,
    chain_pin,
    regional_reference,
    reviewed_handoff,
)
from infrastructure.legal_sources.reviewed_access import (
    Approval,
    CanonicalLink,
    ReviewedLawLibrary,
    Unavailable,
    from_environ,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Held(Strict):
    collection: Literal["be.vlaamse-codex.bestuursdecreet.v1"]
    resource: Literal["be.vl.codex.1030009.nl"]
    act: Literal["be:vl:decreet:2018-12-07:2018032457"]
    article: Literal["I.2"]
    language: Literal["nl"]
    representation: Literal["reviewed_utf8_text_capture"]
    version: ID
    acquired_at: AwareDatetime
    original_sha256: Digest
    article_sha256: Digest
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    source_uri: str = Field(max_length=400)
    logical_sha256: Digest
    catalog_sha256: Digest
    enactment_receipt: Digest
    amendment_receipt: Digest
    erratum_receipt: ID
    chain_sha256: Digest


class RegionPin(Strict):
    manifest_sha256: Digest
    original_sha256: Digest
    review_basis: ID
    dataset_scope: Literal["reviewed_legislation", "synthetic_rehearsal"]


class RegistryDecision(Strict):
    allowed: frozenset[Operation]
    starts_at: AwareDatetime
    expires_at: AwareDatetime
    basis: ID


class CorrectionReview(Strict):
    reviewer: ID
    numac: Literal["2019040049"]
    outcome: Literal["reviewed_no_change_to_selected_provision"]
    base: Digest
    amendment: Digest


class RegionalPolicy(Strict):
    schema_version: Literal[1]
    purpose: Literal["caseproof-reviewed-vlaamse-codex"]
    enabled_reviewers: frozenset[ID]
    releases: dict[Digest, RegionPin]
    approvals: dict[Digest, Approval]
    registry: dict[ID, RegistryDecision]
    rights: tuple[PublicationRights, ...] = Field(max_length=10000)
    errata: dict[ID, CorrectionReview]


class RegionalService:
    def __init__(self, protected: ReviewedLawLibrary, *, rehearsal: bool):
        self.store = protected
        self.rehearsal = rehearsal

    def _state(self, case: str, at: datetime) -> tuple[RegionalPolicy, Held, Candidate, dict[str, Any]]:
        digest = self.store.pins[case]
        p = RegionalPolicy.model_validate_json(self.store.protected_policy_bytes())
        pin = p.releases[digest]
        if pin.dataset_scope == "synthetic_rehearsal" and not self.rehearsal:
            raise Unavailable("test release cannot be used here")

        def verify(c: Candidate, basis: str, _at: datetime) -> bool:
            return (
                basis == pin.review_basis
                and c.digest == digest
                and c.manifest_sha256 == pin.manifest_sha256
                and c.pack_sha256 == pin.original_sha256
                and {r.resource_id for r in c.sources} == {BASE_ID, AMEND_ID}
            )

        cand = self.store.published_candidate(digest, verify=verify, reviewers=p.enabled_reviewers, now=at)
        h = Held.model_validate_json(self.store.protected_object(pin.manifest_sha256, limit=256 * 1024))
        if (
            h.original_sha256 != pin.original_sha256
            or h.source_uri != REGISTRY.require(BASE_ID).url
            or h.end <= h.start
            or h.end - h.start > 32000
            or h.acquired_at > at
            or next(r for r in cand.sources if r.resource_id == BASE_ID).original_sha256 != h.original_sha256
        ):
            raise Unavailable("unbound regional manifest")
        binding = {
            "schema": "caseproof-frozen-regional-identity-v1",
            "collection": COLLECTION,
            "issuer": LEGISLATURE,
            "act": ACT,
            "jurisdictions": list(JURISDICTIONS),
            "instrument_type": KIND,
            "language": "nl",
            "article": ARTICLE,
            "dataset_scope": pin.dataset_scope,
            "release_sha256": digest,
            "manifest_sha256": pin.manifest_sha256,
            "catalog_sha256": h.catalog_sha256,
            "source_sha256": h.original_sha256,
            "chain_sha256": h.chain_sha256,
            "derived_sha256": h.article_sha256,
        }
        return p, h, cand, binding

    def freeze(self, case: str) -> dict[str, Any] | None:
        if case not in self.store.pins:
            return None
        return self._state(case, self.store.clock())[3]

    def freeze_for_dossier(self, case: str) -> dict[str, Any] | None:
        """A missing optional layer must never suppress unrelated dossier verification."""
        try:
            return self.freeze(case)
        except (ValueError, KeyError, TypeError, OSError, StopIteration, sqlite3.Error):
            return {
                "schema": "caseproof-regional-unavailable-v1",
                "collection": COLLECTION,
                "source_status": "unavailable",
            }

    def _proof(self, p: RegionalPolicy, d: str, resource: str) -> Proof:
        a = p.approvals[d]
        if a.reviewer_id not in p.enabled_reviewers or a.publication_resource_id != resource:
            raise Unavailable("missing regional publication approval")
        raw = self.store.protected_object(d, limit=256 * 1024)
        src = CanonicalLink.model_validate_json(raw)
        approval = ProvenanceApproval(a.reviewer_id, src.link, a.receipt_reference, a.checks)
        proof = Proof(src.link, src.artifact, approval)

        # Reconstruct the declared binding exclusively with the separate policy's decisions.
        def no_read(_: str) -> bytes:
            raise Unavailable("this operation reads provenance only")

        b = PublicationBinding(proof.link, proof.artifact, proof.approval, EditionRightsRegistry(()), no_read)
        if b.receipt_bytes() != raw:
            raise Unavailable("publication and independent approval do not match")
        return proof

    def inspect(
        self, case: str, *, frozen: dict[str, Any], anchor: RegionalAnchor, passage: bool
    ) -> dict[str, Any]:
        at = self.store.clock()
        p, h, candidate, current = self._state(case, at)
        if current != frozen:
            raise Unavailable("regional pin changed")
        out = {
            "reference_id": anchor.reference_id,
            "region": "word/document.xml",
            "start": anchor.start,
            "end": anchor.end,
            "article": anchor.article,
            "language": anchor.language,
            "requested_date": anchor.date,
            "claim_support": "not_assessed",
            "reason": anchor.problem,
            "edition_id": None,
            "quote_status": "not_compared",
        }
        if anchor.problem or anchor.article != ARTICLE or anchor.language != "nl":
            if passage:
                raise Unavailable("wrong source scope")
            out["reason"] = anchor.problem or (
                "provision_outside_reviewed_coverage"
                if anchor.article != ARTICLE
                else "language_outside_reviewed_coverage"
            )
            return out
        rights = EditionRightsRegistry(p.rights)
        entries = {}
        for rid in (BASE_ID, AMEND_ID):
            grant = p.registry[rid]
            if not grant.starts_at <= at < grant.expires_at:
                raise Unavailable("current regional permissions unavailable")
            src = REGISTRY.require(rid)
            entries[rid] = replace(
                src,
                allowed_operations=frozenset(v.value for v in grant.allowed),
                reviewed_on=grant.starts_at.date(),
                expires_on=grant.expires_at.date(),
                rights_evidence=grant.basis,
            )
        registry = SourceRegistry(MappingProxyType(entries))
        if not all(
            entries[BASE_ID].permitted(op.value, on=at.date())
            for op in (Operation.EXTRACT, Operation.DISPLAY)
        ):
            raise Unavailable("regional processing/display not approved")
        for scope in (COLLECTION, case):
            for op in (Operation.EXTRACT, Operation.DISPLAY):
                rights.require(h.original_sha256, scope, op, now=at)
        raw = self.store.protected_object(h.original_sha256, limit=16 * 1024 * 1024)
        full = raw.decode("utf-8")
        if (
            h.end > len(full)
            or re.match(r"[\s\ufeff]*[<{%]", full)
            or re.search(r"<[/!A-Za-z][^>\n]{0,255}>|[\x00-\x08\x0b\x0c\x0e-\x1f]", full)
        ):
            raise Unavailable("unreviewed or unsupported source representation")
        wording = full[h.start : h.end]
        if not wording.strip() or hashlib.sha256(wording.encode()).hexdigest() != h.article_sha256:
            raise Unavailable("changed regional wording")
        rec = ArticleRecord(
            ACT,
            ARTICLE,
            "nl",
            h.version,
            h.source_uri,
            h.acquired_at.isoformat(),
            True,
            h.original_sha256,
            wording,
            h.article_sha256,
            source_artifact_kind="official_text_capture",
        )
        config = LegalCorpusConfig((rec,), {}, {ACT: rec.version})
        cat = decode_reviewed_editions(
            self.store.protected_object(h.catalog_sha256, limit=MAX_CATALOG_BYTES),
            expected_sha256=h.catalog_sha256,
            corpus_pack_sha256=config.pack_sha256,
        )
        config = replace(config, edition_catalog=cat)
        base = self._proof(p, h.enactment_receipt, BASE_ID)
        amendment = self._proof(p, h.amendment_receipt, AMEND_ID)
        correction = p.errata[h.erratum_receipt]
        if (
            correction.reviewer not in p.enabled_reviewers
            or correction.base != h.enactment_receipt
            or correction.amendment != h.amendment_receipt
            or next(r for r in candidate.sources if r.resource_id == AMEND_ID).original_sha256
            != amendment.artifact.sha256
        ):
            raise Unavailable("unbound regional correction or amendment")
        chain = AmendmentChain(base, amendment, "2", correction.numac, correction.outcome, h.erratum_receipt)
        if chain_pin(chain) != h.chain_sha256:
            raise Unavailable("regional chain pin changed")
        for rid, proof in ((BASE_ID, base), (AMEND_ID, amendment)):
            if not registry.require(rid).permitted("promote", on=at.date()) or proof.link.layer_sha256:
                # Quoted/OCR Gazette extracts need a separate defensible page-layer workflow.
                raise Unavailable("publication type or provenance use not admitted")
            for scope in (COLLECTION, case):
                rights.require(proof.artifact.sha256, scope, Operation.PROMOTE, now=at)

        def material(d: str) -> bytes:
            if d == h.original_sha256:
                return raw
            if d not in (base.artifact.sha256, amendment.artifact.sha256):
                raise Unavailable("unbound regional publication")
            blob = self.store.protected_object(d, limit=32 * 1024 * 1024)
            if not blob.startswith(b"%PDF-"):
                raise Unavailable("missing original publication")
            return blob

        selection = SelectedProvision(COLLECTION, ACT, LEGISLATURE, JURISDICTIONS, KIND, "nl", ARTICLE)
        res = reviewed_handoff(
            selection,
            requested_date=anchor.date,
            date_basis="draft_stated_date",
            config=config,
            trusted_pack_pin=h.logical_sha256,
            trusted_catalog_pin=h.catalog_sha256,
            chain=chain,
            registry=registry,
            rights=rights,
            read_object=material,
            now=at,
            enabled=True,
        )
        if res.reason == "dated_edition_evidence_bound":
            ref = regional_reference(
                selection, pinned=res, operation=Operation.DISPLAY, registry=registry, rights=rights, now=at
            )
            if ref["access"] != "citation_metadata_only":
                raise Unavailable("regional rights restricted")
            out.update(
                reason=res.reason,
                edition_id=ref["edition"],
                quote_status=match_quote(anchor.quote, wording) if anchor.quote else "no_quote_in_draft",
            )
            if passage:
                out.update(text=wording, representation="vlaamse_codex_consolidation")
        elif passage:
            raise Unavailable("regional edition unresolved")
        else:
            out["reason"] = res.reason
        at_end = self.store.clock()
        fresh = self._state(case, at_end)
        if (
            fresh[0] != p
            or fresh[3] != current
            or any(not p.registry[r].starts_at <= at_end < p.registry[r].expires_at for r in entries)
        ):
            raise Unavailable("regional rights changed")
        for who in (case, COLLECTION):
            for op in (Operation.DISPLAY, Operation.EXTRACT):
                rights.require(h.original_sha256, who, op, now=at_end)
            for proof in (base, amendment):
                rights.require(proof.artifact.sha256, who, Operation.PROMOTE, now=at_end)
        return out


def regional_from_env(env: Mapping[str, str]) -> RegionalService | None:
    # Separate active policy anchor and bundle from the federal catalogue; no inheriting grants or roots.
    prefix = "CASEPROOF_VLAAMSE_CODEX_"
    mapped = {
        ("CASEPROOF_REVIEWED_LAW_" + k.removeprefix(prefix)): v
        for k, v in env.items()
        if k.startswith(prefix)
    }
    if not mapped:
        return None
    mapped["CASEPROOF_SUPABASE_PROFILE"] = env.get("CASEPROOF_SUPABASE_PROFILE", "development")
    base = from_environ(mapped)
    if base is None:
        raise ValueError("regional source configuration incomplete")
    return RegionalService(base, rehearsal=mapped.get("CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE") == "YES")
