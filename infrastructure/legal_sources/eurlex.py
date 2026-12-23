"""Offline import of a registered EUR-Lex publication; compatibility exports for the adapter."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from application.litigation.eu_citations import EUEdition, EUReferenceError, Representation
from application.litigation.eu_provision import (
    EUProvision as EUProvision,
)
from application.litigation.eu_provision import (
    EURLexCatalog as EURLexCatalog,
)
from application.litigation.eu_provision import (
    inspect_eurlex_provision as inspect_eurlex_provision,
)
from application.litigation.eu_provision import (
    require_registered_edition,
)
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    IssueIdentity,
    PublicationArtifact,
)
from application.litigation.publication_evidence import Representation as EvidenceRepresentation
from infrastructure.legal_sources.moniteur import import_publication_pdf


def import_approved_eurlex(
    source: Path, *, import_root: Path, edition: EUEdition, issue: IssueIdentity,
    registered_uri: Callable[[str], str | None], rights: EditionRightsRegistry, scope: str, now: datetime,
    inspect_page_count: Callable[[bytes], int], put_by_digest: Callable[[str, bytes], None],
) -> PublicationArtifact:
    """Import one approved local PDF using the shared bounded acquisition path."""
    require_registered_edition(edition, registered_uri)
    if issue.publisher_record_id != edition.edition_celex or issue.language != edition.language:
        raise EUReferenceError("publication issue does not match the CELEX language edition")
    kind = (EvidenceRepresentation.CONSOLIDATION if edition.representation == Representation.CONSOLIDATION
            else EvidenceRepresentation.ORIGINAL_ISSUE)
    return import_publication_pdf(
        source, import_root=import_root, issue=issue, expected_digest=edition.original_sha256,
        representation=kind, rights=rights, scope=scope, now=now,
        inspect_page_count=inspect_page_count, put_by_digest=put_by_digest,
    )
