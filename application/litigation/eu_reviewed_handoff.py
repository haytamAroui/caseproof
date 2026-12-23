"""Operator-only handoff from reviewed release selection to exact EU quote checking."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from application.litigation.edition_resolution import resolve_edition
from application.litigation.eu_citations import EUReferenceError, Representation
from application.litigation.legal_references import LegalCorpusConfig, check_bound_article_quote
from application.litigation.publication_evidence import EvidenceError
from application.litigation.reviewed_selection import PublicationBinding
from infrastructure.legal_sources.eurlex import EURLexCatalog, inspect_eurlex_provision


@dataclass(frozen=True, slots=True)
class EUOperatorScope:
    """Trusted configuration for one approved regulation and one paired scope."""

    celex: str
    scope: str
    logical_pack_sha256: str
    reviewed_manifest_sha256: str
    edition_catalog_sha256: str
    # Provenance receipt pin used by the local authoritative release resolver.
    release_sha256: str

    def __post_init__(self) -> None:
        if (not re.fullmatch(r"3[0-9]{4}R[0-9]{4}", self.celex)
                or not re.fullmatch(r"[a-z0-9][a-z0-9:_-]{0,159}", self.scope) or not all(
            re.fullmatch(r"[a-f0-9]{64}", digest)
            for digest in (
                self.logical_pack_sha256, self.reviewed_manifest_sha256,
                self.edition_catalog_sha256, self.release_sha256,
            )
        )):
            raise EUReferenceError("complete approved operator pins required")


@dataclass(frozen=True, slots=True)
class EUQuoteResult:
    status: str
    reason: str
    instrument: str | None = None
    edition_celex: str | None = None
    locator: str | None = None
    source_basis: str | None = None
    claim_support: str = "not_assessed"


def check_reviewed_eu_quote(
    *, operator: EUOperatorScope, catalog: EURLexCatalog,
    released_selection_for: Callable[[str, str, datetime], LegalCorpusConfig | None],
    registered_uri: Callable[[str], str | None],
    publication_for: Callable[[str], PublicationBinding],
    scope: str, now: datetime,
    instrument_label: str, locator: str, language: str, requested: date,
    representation: Representation, quote: str, edition_celex: str | None = None,
    date_basis: Literal["lawyer_selected_date", "draft_stated_date"] = "lawyer_selected_date",
) -> EUQuoteResult:
    """No applicant-supplied paths, free network URLs or automatic activation.

    Callbacks must read the authoritative release ledger/registry and current
    operation rights. This helper is not independently a signed route.
    """
    refusal = EUQuoteResult("UNDETERMINED", "reviewed_eu_source_unavailable")
    if (
        now.utcoffset() is None or scope != operator.scope or catalog.instrument.celex != operator.celex
        or {e.language for e in catalog.editions if e.instrument.celex == operator.celex} != {"fr", "nl"}
        or representation == Representation.CORRIGENDUM
    ):
        return refusal
    try:
        # Locate precisely before touching the reviewed release or raw objects.
        provision = catalog.resolve(
            instrument_label, locator, language, requested,
            representation=representation, edition_celex=edition_celex,
        )
        config = released_selection_for(operator.scope, operator.release_sha256, now)
        if (
            config is None or config.failures or config.synthetic_test_dataset
            or config.pack_sha256 != operator.logical_pack_sha256
            or config.reviewed_manifest_sha256 != operator.reviewed_manifest_sha256
            or config.edition_catalog is None
            or config.edition_catalog.sha256 != operator.edition_catalog_sha256
            or config.edition_catalog.corpus_pack_sha256 != config.pack_sha256
        ):
            return refusal
        act = f"eu:celex:{operator.celex}"
        matches = [
            record for record in config.records
            if (record.act, record.article, record.language, record.version)
            == (act, provision.locator.key, language, provision.edition.edition_celex)
        ]
        if len(matches) != 1:
            return refusal
        record = matches[0]
        if (
            record.source_uri != provision.edition.eli or record.original_sha256 != provision.edition.original_sha256
            or hashlib.sha256(record.derived_text.encode()).hexdigest() != record.derived_sha256
            or record.consolidated != (representation == Representation.CONSOLIDATION)
            or record.source_artifact_kind == "synthetic" or "fixture" in record.source_notes.casefold()
        ):
            return refusal
        resolution = resolve_edition(
            config.edition_catalog, act=act, article=record.article, language=language,
            requested_date=requested.isoformat(), date_basis=date_basis, selected_record=record,
        )
        if resolution.state != "pinned_text" or not resolution.source_evidence_sha256:
            return refusal
        binding = publication_for(resolution.source_evidence_sha256)
        if (
            hashlib.sha256(binding.receipt_bytes()).hexdigest() != resolution.source_evidence_sha256
            or binding.link != provision.link
        ):
            return refusal
        basis = inspect_eurlex_provision(
            provision, artifact=binding.artifact, registered_uri=registered_uri, read_object=binding.read_object,
            rights=binding.rights, scope=scope, now=now, find_approval=lambda _: binding.approval,
            read_page_layer=binding.read_page_layer, resolve_parent=binding.resolve_parent,
        )
        if basis not in {"reviewed_publication", "consolidation_not_original"}:
            return refusal
        # The approved excerpt is the sole match corpus for the nested locator.
        # A nearby sentence in the same act or parent article must not qualify.
        link = binding.link
        if (
            link.quote is None or link.quote != record.derived_text or binding.approval.reviewed_link != link
            or not binding.approval.reviewer_id.strip() or not binding.approval.receipt_reference.strip()
            or not {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"}
            <= binding.approval.checks
        ):
            return refusal
        status, reason = check_bound_article_quote(record, quote)
        return EUQuoteResult(str(status), reason, act, record.version, record.article, basis)
    except (EUReferenceError, EvidenceError, OSError, LookupError, TypeError, ValueError):
        return refusal
