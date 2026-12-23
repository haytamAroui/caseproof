"""Offline bridge for one Flemish amendment. Does not fetch, promote, or determine applicability.

The protected operator supplies independently reviewed registry decisions, preserved bytes,
publication proofs and a pinned edition catalogue. No raw Word strings, URLs or broad discovery.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import TypeAlias

from application.litigation.edition_resolution import Basis, EditionResolutionView, resolve_edition
from application.litigation.issuing_authorities import (
    ACT,
    ARTICLE,
    BASE_ID,
    COLLECTION,
    ERRATUM_NUMAC,
    REGISTRY,
    CodexSource,
    SelectedProvision,
    diagnose,
)
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.legal_source_registry import OPERATIONS, SourceRegistry
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    EvidenceError,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    Relation,
    validate_publication_evidence,
)

ReadObject: TypeAlias = Callable[[str], bytes]
PageLayer: TypeAlias = Callable[[str, int], bytes]


@dataclass(frozen=True, slots=True)
class Proof:
    link: PublicationEvidence
    artifact: PublicationArtifact
    approval: ProvenanceApproval


@dataclass(frozen=True, slots=True)
class AmendmentChain:
    base: Proof
    amendment: Proof
    amending_provision: str  # Separate from target article I.2 and from a printed page.
    # Supplied by trusted independent review; this adapter cannot clear a relevant erratum by itself.
    erratum_id: str
    erratum_treatment: str
    erratum_review_receipt: str


@dataclass(frozen=True, slots=True)
class SelectionResult:
    reason: str
    edition: EditionResolutionView | None = None
    status: str = "not_verified"
    wording_representation: str = "vlaamse_codex_consolidation"
    publication_representation: str = "separate_original_issue"
    applicability: str = "human_review_required"
    source_sha256: str | None = None
    derived_sha256: str | None = None


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def chain_pin(chain: AmendmentChain) -> str:
    """Canonical commitment to both publications, physical locators & correction-review receipt, not just original bytes."""
    items = []
    for proof in (chain.base, chain.amendment):
        p = proof.link
        items.append([p.resource_id, p.article, p.relation.value, p.expected_issue.publisher_record_id,
                      p.expected_issue.publication_date.isoformat(), p.expected_issue.issue_id, p.expected_issue.language,
                      p.original_sha256, p.physical_pdf_page, p.printed_page, p.layer_sha256, p.text_start, p.text_end,
                      p.layer_kind.value if p.layer_kind else None, p.parent_link_id,
                      proof.approval.reviewer_id, proof.approval.receipt_reference])
    data = ["caseproof-regional-chain-v1", COLLECTION, ACT, ARTICLE, "nl", chain.amending_provision, *items,
            chain.erratum_id, chain.erratum_treatment, chain.erratum_review_receipt]
    return _hash(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())


def _registered(registry: SourceRegistry, rid: str, op: Operation, now: datetime) -> CodexSource:
    registered = registry.require(rid)
    fixed = REGISTRY.require(rid)
    identity_fields = ("resource_id", "act", "subdivision", "language", "publisher", "representation", "document_id",
                       "title", "url", "approved_redirects")
    if (not isinstance(registered, CodexSource)
            or any(getattr(registered, name) != getattr(fixed, name) for name in identity_fields)
            or not registered.accepts_url(registered.url)
            or registered.allowed_operations & registered.denied_operations
            or (registered.allowed_operations | registered.denied_operations) - OPERATIONS
            or registered.expires_on is None or registered.rights_evidence.strip().lower() in {"", "unknown", "pending"}
            or registered.rights_evidence == fixed.rights_evidence
            or not registered.permitted(op.value, on=now.date())):
        raise EvidenceError("regional_operation_not_authorized")
    return registered


def _check_publications(chain: AmendmentChain, rights: EditionRightsRegistry, read_object: ReadObject,
                        now: datetime, read_page_layer: PageLayer | None) -> None:
    base, amend = chain.base, chain.amendment
    if (chain.amending_provision != "2" or chain.erratum_id != ERRATUM_NUMAC
            or chain.erratum_treatment != "reviewed_no_change_to_selected_provision" or not chain.erratum_review_receipt.strip()
            or base.link.original_sha256 == amend.link.original_sha256
            or base.link.parent_link_id is not None
            or amend.link.parent_link_id != base.approval.receipt_reference):
        raise EvidenceError("regional_amendment_or_correction_unresolved")
    for p, numac, published, relation in (
        (base, "2018032457", date(2018, 12, 19), Relation.ENACTED_BY),
        (amend, "2021021275", date(2021, 7, 8), Relation.AMENDED_BY),
    ):
        link = p.link
        if ((link.resource_id, link.article, link.relation) != (BASE_ID, ARTICLE, relation)
                or (link.expected_issue.publisher_record_id, link.expected_issue.publication_date,
                    link.expected_issue.language) != (numac, published, "nl")):
            raise EvidenceError("regional_publication_identity_mismatch")
        status = validate_publication_evidence(
            link, artifact=p.artifact, read_object=read_object, rights=rights, scope=COLLECTION, now=now,
            approval=p.approval, operation=Operation.PROMOTE, read_page_layer=read_page_layer,
            resolve_parent=lambda ref: base.link if ref == base.approval.receipt_reference else None,
        )
        if status != "reviewed_publication":
            raise EvidenceError("regional_original_not_reviewed")


def reviewed_handoff(
    selection: SelectedProvision, *, requested_date: str | None, date_basis: Basis, config: LegalCorpusConfig,
    trusted_pack_pin: str, trusted_catalog_pin: str, chain: AmendmentChain, registry: SourceRegistry, rights: EditionRightsRegistry,
    read_object: ReadObject, now: datetime, enabled: bool = False, read_page_layer: PageLayer | None = None,
) -> SelectionResult:
    """Prepare a metadata-only selection. No publication or subsystem toggles are changed."""
    if not enabled:
        return SelectionResult("collection_disabled")
    reason = diagnose(selection)
    if reason:
        return SelectionResult(reason)
    if requested_date is None or date_basis not in {"lawyer_selected_date", "draft_stated_date"}:
        return SelectionResult("date_required")
    try:
        when = date.fromisoformat(requested_date)
    except ValueError:
        return SelectionResult("invalid_requested_date")
    if when.isoformat() != requested_date:
        return SelectionResult("invalid_requested_date")
    # Known next intervention in this provision is out of this two-document pilot.
    # These are coverage limits ONLY; an authorised narrower interval is still required below.
    if not date(2021, 7, 17) <= when < date(2022, 12, 11):
        return SelectionResult("outside_bounded_amendment_coverage")
    cat = config.edition_catalog
    if (config.failures or cat is None or cat.sha256 != trusted_catalog_pin
            or config.pack_sha256 != trusted_pack_pin or cat.corpus_pack_sha256 != trusted_pack_pin):
        return SelectionResult("unbound_reviewed_edition")
    records = [r for r in config.records if (r.act, r.article, r.language, r.version) ==
               (selection.act, selection.article, selection.language, config.chosen_versions.get(selection.act))]
    if len(records) != 1:
        return SelectionResult("missing_or_ambiguous_selected_record")
    record = records[0]
    edition = resolve_edition(cat, act=ACT, article=ARTICLE, language=selection.language,
                              requested_date=requested_date, date_basis=date_basis, selected_record=record)
    if edition.state != "pinned_text":
        return SelectionResult(edition.reason, edition)
    if edition.subdivision != "titel-I" or edition.source_evidence_sha256 != chain_pin(chain):
        return SelectionResult("edition_publication_chain_mismatch")
    try:
        src = _registered(registry, BASE_ID, Operation.EXTRACT, now)
        if not record.consolidated or record.source_uri != src.url or record.source_artifact_kind not in {"official_text_capture", "publisher_file"}:
            return SelectionResult("consolidation_origin_unverified")
        rights.require(record.original_sha256, COLLECTION, Operation.EXTRACT, now=now)
        # Approvals and current rights are checked before reading the relevant resource bytes.
        _check_publications(chain, rights, read_object, now, read_page_layer)
        if _hash(read_object(record.original_sha256)) != record.original_sha256 or _hash(record.derived_text.encode()) != record.derived_sha256:
            return SelectionResult("regional_capture_changed")
    except (KeyError, OSError, ValueError):
        return SelectionResult("regional_rights_or_publication_evidence_unavailable")
    return SelectionResult("dated_edition_evidence_bound", edition, "candidate_not_promoted",
                           source_sha256=record.original_sha256, derived_sha256=record.derived_sha256)


def regional_reference(
    selection: SelectedProvision, *, pinned: SelectionResult, operation: Operation, registry: SourceRegistry,
    rights: EditionRightsRegistry, now: datetime,
) -> dict[str, object]:
    """Viewer/citation export metadata only, for an already pinned result. Re-authorise on every opening.

    Historical evidence remains identified after withdrawal; no original, excerpt, model transfer
    or rights approval is implied. The host must authenticate the stored result before calling.
    """
    if diagnose(selection) or pinned.status != "candidate_not_promoted" or pinned.edition is None:
        raise EvidenceError("no_selected_regional_evidence")
    ed = pinned.edition
    if ((ed.act, ed.article, ed.language) != (selection.act, selection.article, selection.language)
            or ed.state != "pinned_text" or not pinned.source_sha256 or not pinned.derived_sha256
            or operation not in {Operation.DISPLAY, Operation.EXPORT_CITATION}):
        raise EvidenceError("regional_projection_not_permitted")
    metadata: dict[str, object] = {
        "collection": COLLECTION, "issuer": selection.legislature, "jurisdictions": list(selection.jurisdictions),
        "instrument_type": selection.instrument_type, "act": selection.act, "article": selection.article,
        "language": selection.language, "edition": ed.selected_edition_id, "requested_date": ed.requested_date,
        "corpus_catalog_sha256": ed.catalog_sha256, "wording_representation": pinned.wording_representation,
        "applicability": "human_review_required", "scope": "one_provision_one_amendment",
    }
    try:
        _registered(registry, BASE_ID, operation, now)
        rights.require(pinned.source_sha256, COLLECTION, operation, now=now)
    except ValueError:
        return {**metadata, "access": "restricted", "citation": None}
    return {**metadata, "access": "citation_metadata_only", "citation": REGISTRY.require(BASE_ID).url,
            "source_sha256": pinned.source_sha256, "derived_sha256": pinned.derived_sha256,
            "source_evidence_sha256": ed.source_evidence_sha256}
