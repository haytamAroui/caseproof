"""Read-only operator handoff to the established official-source registry.

A discovered identity is never a RegisteredSource, a rights grant, an approved
publication, or a corpus release. Only an independently validated registry may
authorize existing capture workflows. No client/draft fields, writes or network.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from application.litigation.legal_discovery_catalog import CatalogResult
from application.litigation.legal_source_registry import SourceRegistry

HandoffStatus = Literal["REGISTRY_MATCH", "REGISTRY_REVIEW_REQUIRED", "NO_HANDOFF"]
HandoffReason = Literal[
    "candidate_unresolved", "synthetic_only", "official_locator_missing",
    "registry_identity_conflict", "registry_entry_missing", "exact_registry_identity",
]


@dataclass(frozen=True, slots=True)
class DiscoveryHandoff:
    status: HandoffStatus
    reason: HandoffReason
    document_id: str | None = None
    language: str | None = None
    official_locator: str | None = None
    mirror_commit: str | None = None
    mirror_blob_sha256: str | None = None
    resource_id: str | None = None
    # Deliberately never claims acquisition or display permission, source
    # release or an applicable edition. The existing operator workflow decides.
    source_verified: Literal[False] = False
    rights_granted: Literal[False] = False
    edition_established: Literal[False] = False

    def __post_init__(self) -> None:
        if (self.source_verified is not False or self.rights_granted is not False
                or self.edition_established is not False
                or (self.status == "REGISTRY_MATCH") != (self.resource_id is not None)):
            raise ValueError("discovery handoff cannot grant authority or rights")


def prepare_registry_handoff(result: CatalogResult, registry: SourceRegistry) -> DiscoveryHandoff:
    if result.status != "CANDIDATE" or len(result.candidates) != 1:
        return DiscoveryHandoff("NO_HANDOFF", "candidate_unresolved")
    doc = result.candidates[0]
    if doc.synthetic:
        return DiscoveryHandoff("NO_HANDOFF", "synthetic_only")
    def handoff(status: HandoffStatus, reason: HandoffReason, resource_id: str | None = None) -> DiscoveryHandoff:
        return DiscoveryHandoff(status, reason, doc.numac, doc.language, doc.eli,
                                doc.commit, doc.blob_sha256, resource_id)
    if doc.eli is None:
        return handoff("REGISTRY_REVIEW_REQUIRED", "official_locator_missing")
    declared = [src for src in registry.sources.values() if src.document_id == doc.numac and src.language == doc.language]
    exact = [src for src in declared if src.representation == "consolidated_text" and src.url == doc.eli
             and src.act == doc.act and src.subdivision == doc.subdivision]
    if len(exact) == 1 and len(declared) == 1:
        return handoff("REGISTRY_MATCH", "exact_registry_identity", exact[0].resource_id)
    if declared:
        return handoff("REGISTRY_REVIEW_REQUIRED", "registry_identity_conflict")
    return handoff("REGISTRY_REVIEW_REQUIRED", "registry_entry_missing")
