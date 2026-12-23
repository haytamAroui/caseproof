"""Registered, offline EUR-Lex adapter; no enabled instruments by default."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from application.litigation.eu_citations import (
    EUEdition,
    EUInstrument,
    EULocator,
    EUReferenceError,
    Representation,
    parse_locator,
    resolve_edition,
    resolve_instrument,
)
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    Relation,
    validate_publication_evidence,
)
from application.litigation.publication_evidence import Representation as EvidenceRepresentation
from infrastructure.legal_sources.moniteur import import_publication_pdf


@dataclass(frozen=True, slots=True)
class EUProvision:
    edition: EUEdition
    locator: EULocator
    link: PublicationEvidence


@dataclass(frozen=True, slots=True)
class EURLexCatalog:
    instrument: EUInstrument
    editions: tuple[EUEdition, ...]
    provisions: tuple[EUProvision, ...]

    def resolve(self, instrument_label: str, phrase: str, language: str, requested: date, *,
                representation: Representation, edition_celex: str | None = None) -> EUProvision:
        instrument = resolve_instrument(instrument_label, (self.instrument,))
        edition = resolve_edition(
            instrument, language, requested, self.editions,
            representation=representation, edition_celex=edition_celex,
        )
        locator = parse_locator(phrase, language)
        matches = [p for p in self.provisions if p.edition == edition and p.locator == locator]
        if len(matches) != 1:
            raise EUReferenceError("EU provision absent or ambiguous in reviewed edition")
        return matches[0]


def _bound_edition(edition: EUEdition, registered_uri: Callable[[str], str | None]) -> None:
    if registered_uri(edition.resource_id) != edition.eli:
        raise EUReferenceError("EUR-Lex edition is not approved by the source registry")


def import_approved_eurlex(
    source: Path, *, import_root: Path, edition: EUEdition, issue: IssueIdentity,
    registered_uri: Callable[[str], str | None], rights: EditionRightsRegistry, scope: str, now: datetime,
    inspect_page_count: Callable[[bytes], int], put_by_digest: Callable[[str, bytes], None],
) -> PublicationArtifact:
    """Import one approved local PDF using the shared bounded acquisition path."""
    _bound_edition(edition, registered_uri)
    if issue.publisher_record_id != edition.edition_celex or issue.language != edition.language:
        raise EUReferenceError("publication issue does not match the CELEX language edition")
    kind = (EvidenceRepresentation.CONSOLIDATION if edition.representation == Representation.CONSOLIDATION
            else EvidenceRepresentation.ORIGINAL_ISSUE)
    return import_publication_pdf(
        source, import_root=import_root, issue=issue, expected_digest=edition.original_sha256,
        representation=kind, rights=rights, scope=scope, now=now,
        inspect_page_count=inspect_page_count, put_by_digest=put_by_digest,
    )


def inspect_eurlex_provision(
    provision: EUProvision, *, artifact: PublicationArtifact, registered_uri: Callable[[str], str | None],
    read_object: Callable[[str], bytes], rights: EditionRightsRegistry, scope: str, now: datetime,
    find_approval: Callable[[EUProvision], ProvenanceApproval | None],
    read_page_layer: Callable[[str, int], bytes] | None = None,
    resolve_parent: Callable[[str], PublicationEvidence | None] | None = None,
) -> str:
    """Verify an exact pin and return source basis, never a legal conclusion."""
    edition, link = provision.edition, provision.link
    _bound_edition(edition, registered_uri)
    expected_type = (EvidenceRepresentation.CONSOLIDATION if edition.representation == Representation.CONSOLIDATION
                     else EvidenceRepresentation.ORIGINAL_ISSUE)
    if (
        artifact.representation != expected_type or artifact.issue.publisher_record_id != edition.edition_celex
        or artifact.issue.language != edition.language or artifact.sha256 != edition.original_sha256
        or link.resource_id != edition.resource_id or link.article != provision.locator.key
        or (link.relation == Relation.CORRECTED_BY) != (edition.representation == Representation.CORRIGENDUM)
    ):
        raise EUReferenceError("resource, digest or representation does not match the pinned edition")
    def same_enactment(parent: PublicationEvidence, child: PublicationEvidence) -> bool:
        return bool(
            edition.representation == Representation.CORRIGENDUM
            and parent.expected_issue.publisher_record_id == edition.corrects_edition_celex
            and parent.expected_issue.language == child.expected_issue.language
            and registered_uri(parent.resource_id)
        )

    approval = find_approval(provision)
    basis = validate_publication_evidence(
        link, artifact=artifact, read_object=read_object, rights=rights, scope=scope, now=now,
        approval=approval, read_page_layer=read_page_layer, resolve_parent=resolve_parent,
        operation=Operation.DISPLAY,
        same_enactment=same_enactment if edition.representation == Representation.CORRIGENDUM else None,
    )
    if edition.representation == Representation.CORRIGENDUM and basis == "reviewed_publication":
        return "reviewed_corrigendum_not_replacement"
    return basis
