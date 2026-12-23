"""Read-only, disabled-by-default operator EUR-Lex library; never fetches a URL."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal, TypeVar

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field

from application.litigation.edition_resolution import MAX_CATALOG_BYTES, decode_reviewed_editions
from application.litigation.eu_citations import EUEdition, EUInstrument, Representation, parse_locator
from application.litigation.eu_dossier_citations import AnchoredEUQuote
from application.litigation.eu_reviewed_handoff import EUOperatorScope, EUQuoteResult, check_reviewed_eu_quote
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.local_corpus_library import MAX_PACK_BYTES, decode_corpus_pack
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
)
from application.litigation.reviewed_selection import PublicationBinding
from infrastructure.legal_sources.eurlex import EUProvision, EURLexCatalog, inspect_eurlex_provision

_MAX_METADATA = 2 * 1024 * 1024
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Case = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_-]{0,159}$")]


Resource = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,159}$")]
_Model = TypeVar("_Model", bound=BaseModel)
PreparedCheck = tuple[Callable[[AnchoredEUQuote], EUQuoteResult], Callable[[], bool]]


class EULibraryUnavailable(ValueError):
    """Fixed public failure, no local file location or operator metadata."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Approval(_Strict):
    reviewer_id: Case
    receipt_reference: Case
    checks: frozenset[Case]


class Policy(_Strict):
    schema_version: Literal[1]
    enabled_reviewers: frozenset[Case]
    cases: dict[Case, Digest] = Field(min_length=1, max_length=32)
    approvals: dict[Digest, Approval] = Field(min_length=2, max_length=256)
    rights: tuple[PublicationRights, ...] = Field(min_length=2, max_length=1024)
    expires_at: datetime


class Edition(_Strict):
    celex: str
    language: Literal["fr", "nl"]
    representation: Literal["original_oj_publication", "dated_consolidation"]
    resource_id: Resource
    eli: str
    original_sha256: Digest
    supported_from: date
    supported_to: date


class Provision(_Strict):
    resource_id: Resource
    locator: str = Field(min_length=1, max_length=160)
    receipt: Digest


class Release(_Strict):
    schema_version: Literal[1]
    dataset_scope: Literal["reviewed_eu_legislation"]
    instrument: str
    logical_pack_sha256: Digest
    serialized_pack_sha256: Digest
    edition_catalog_sha256: Digest
    editions: tuple[Edition, ...] = Field(min_length=2, max_length=32)
    provisions: tuple[Provision, ...] = Field(min_length=2, max_length=128)


class Receipt(_Strict):
    schema_name: Literal["caseproof-reviewed-publication-binding-v1"] = Field(alias="schema")
    link: PublicationEvidence
    artifact: PublicationArtifact
    reviewer: Case
    approval_receipt: Case
    checks: tuple[Case, ...]


def _strict_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise EULibraryUnavailable("duplicate EU metadata")
        result[key] = value
    return result


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: Path, limit: int) -> bytes:
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_file():
        raise EULibraryUnavailable("protected EU object unavailable")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise EULibraryUnavailable("protected EU object size refused")
    return raw


def _json(model: type[_Model], raw: bytes) -> _Model:
    json.loads(raw, object_pairs_hook=_strict_pairs)
    return model.model_validate_json(raw)


class ReviewedEULibrary:
    def __init__(self, root: Path, active_pin: Path, public_key: Ed25519PublicKey):
        if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
            raise EULibraryUnavailable("invalid EU store")
        if not active_pin.is_absolute() or active_pin.is_relative_to(root):
            raise EULibraryUnavailable("independent active EU policy is required")
        self.root = root
        self.active_pin = active_pin
        self.public_key = public_key

    def _object(self, digest: str, limit: int = _MAX_METADATA) -> bytes:
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise EULibraryUnavailable("invalid EU object identity")
        raw = _read(self.root / "objects" / digest, limit)
        if _digest(raw) != digest:
            raise EULibraryUnavailable("EU object changed")
        return raw

    def _policy(self, now: datetime) -> tuple[str, Policy]:
        try:
            active = _read(self.active_pin, 66)
            if not re.fullmatch(rb"[0-9a-f]{64}(?:\r?\n)?", active):
                raise EULibraryUnavailable("invalid active EU pin")
            pin = active.strip().decode("ascii")
            raw = self._object(pin)
            self.public_key.verify(_read(self.root / "signatures" / pin, 64), raw)
            policy = _json(Policy, raw)
            if policy.expires_at.utcoffset() is None or policy.expires_at <= now:
                raise EULibraryUnavailable("EU policy expired")
            return pin, policy
        except (InvalidSignature, OSError, TypeError, ValueError) as exc:
            raise EULibraryUnavailable("current EU approval unavailable") from exc

    def _release(self, case: str, policy: Policy) -> tuple[EUOperatorScope, Release]:
        release_sha = policy.cases[case]
        release = _json(Release, self._object(release_sha))
        return EUOperatorScope(
            release.instrument, case, release.logical_pack_sha256, release_sha,
            release.edition_catalog_sha256, release_sha,
        ), release

    def _load(
        self, scope: EUOperatorScope, release: Release, policy: Policy, now: datetime,
    ) -> tuple[EURLexCatalog, LegalCorpusConfig, dict[str, str], dict[str, PublicationBinding]]:
        act = EUInstrument(scope.celex)
        editions = {
            row.resource_id: EUEdition(
                act, row.celex, row.language, Representation(row.representation), row.resource_id,
                row.eli, row.original_sha256, row.supported_from, row.supported_to,
            ) for row in release.editions
        }
        if len(editions) != len(release.editions) or {e.language for e in editions.values()} != {"fr", "nl"}:
            raise EULibraryUnavailable("EUR-Lex release needs unique bilingual source identities")
        if len({(e.edition_celex, e.language) for e in editions.values()}) != len(editions):
            raise EULibraryUnavailable("duplicate EUR-Lex edition")
        rights = EditionRightsRegistry(policy.rights)
        for e in editions.values():
            for operation in (Operation.STORE, Operation.EXTRACT, Operation.DISPLAY):
                rights.require(e.original_sha256, scope.scope, operation, now=now)
        # Shared transport embeds original bytes, so it is read only after STORE/EXTRACT.
        config = decode_corpus_pack(self._object(release.serialized_pack_sha256, MAX_PACK_BYTES))
        if config.failures or config.synthetic_test_dataset or config.pack_sha256 != scope.logical_pack_sha256:
            raise EULibraryUnavailable("EU pack is unavailable")
        catalog = decode_reviewed_editions(
            self._object(release.edition_catalog_sha256, MAX_CATALOG_BYTES),
            expected_sha256=release.edition_catalog_sha256, corpus_pack_sha256=config.pack_sha256,
        )
        if datetime.fromisoformat(catalog.reviewed_as_of) > now:
            raise EULibraryUnavailable("EU catalogue is not yet reviewed")
        bindings, provisions = {}, []
        records = {
            (r.act, r.version, r.language, r.article): r for r in config.records
        }
        urls = {key: value.eli for key, value in editions.items()}
        for p in release.provisions:
            e = editions[p.resource_id]
            locator = parse_locator(p.locator, e.language)
            held = _json(Receipt, self._object(p.receipt))
            trusted = policy.approvals[p.receipt]
            trusted_checks = frozenset(trusted.checks)
            if (
                p.receipt in bindings or trusted.reviewer_id not in policy.enabled_reviewers
                or len(held.checks) != len(frozenset(held.checks))
                or not {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"} <= trusted_checks
                or (held.reviewer, held.approval_receipt, frozenset(held.checks))
                != (trusted.reviewer_id, trusted.receipt_reference, trusted_checks)
            ):
                raise EULibraryUnavailable("independent EU provenance unavailable")
            link, artifact = held.link, held.artifact

            def read_original(digest: str, expected: str = artifact.sha256) -> bytes:
                if digest != expected:
                    raise EULibraryUnavailable("unbound original")
                raw = self._object(digest, MAX_PACK_BYTES)
                if not raw.startswith(b"%PDF-"):
                    raise EULibraryUnavailable("EU original is not a PDF")
                return raw

            def read_layer(digest: str, page: int, expected: PublicationEvidence = link) -> bytes:
                if digest != expected.original_sha256 or page != expected.physical_pdf_page or not expected.layer_sha256:
                    raise EULibraryUnavailable("unbound EU page layer")
                return self._object(expected.layer_sha256)

            approval = ProvenanceApproval(trusted.reviewer_id, link, trusted.receipt_reference, trusted_checks)
            def find_approval(_: EUProvision, approved: ProvenanceApproval = approval) -> ProvenanceApproval:
                return approved

            binding = PublicationBinding(link, artifact, approval, rights, read_original, read_layer)
            if _digest(binding.receipt_bytes()) != p.receipt:
                raise EULibraryUnavailable("EU receipt does not bind independent approval")
            provision = EUProvision(e, locator, link)
            evidence = inspect_eurlex_provision(
                provision, artifact=artifact, registered_uri=urls.get, read_object=read_original,
                rights=rights, scope=scope.scope, now=now, find_approval=find_approval,
                read_page_layer=read_layer,
            )
            rec = records.pop((f"eu:celex:{act.celex}", e.edition_celex, e.language, locator.key))
            hist = catalog.histories.get((rec.act, rec.article, rec.language), ())
            if (
                evidence not in {"reviewed_publication", "consolidation_not_original"}
                or rec.source_uri != e.eli or rec.original_sha256 != e.original_sha256
                or rec.source_artifact_kind == "synthetic" or "fixture" in rec.source_notes.casefold()
                or rec.consolidated != (e.representation == Representation.CONSOLIDATION)
                or rec.derived_text != link.quote
                or sum(
                    i.source_evidence_sha256 == p.receipt and i.source_sha256 == e.original_sha256
                    and i.article_sha256 == rec.derived_sha256 and i.pack_version == rec.version
                    for h in hist for i in h.intervals
                ) != 1
            ):
                raise EULibraryUnavailable("EU edition provenance disagrees")
            bindings[p.receipt] = binding
            provisions.append(provision)
        all_intervals = [
            interval.source_evidence_sha256
            for histories in catalog.histories.values()
            for history in histories
            for interval in history.intervals
        ]
        if (
            records or {p.edition.resource_id for p in provisions} != set(editions)
            or len(all_intervals) != len(bindings) or set(all_intervals) != set(bindings)
        ):
            raise EULibraryUnavailable("uncovered EU publication records")
        return (
            EURLexCatalog(act, tuple(editions.values()), tuple(provisions)),
            replace(config, edition_catalog=catalog, reviewed_manifest_sha256=scope.reviewed_manifest_sha256),
            urls, bindings,
        )

    def operator_for(self, case: str, now: datetime) -> EUOperatorScope | None:
        try:
            _, policy = self._policy(now)
            return self._release(case, policy)[0]
        except (OSError, ValueError, LookupError, TypeError):
            return None

    def prepare(self, scope: EUOperatorScope, now: datetime) -> PreparedCheck | None:
        """One immutable pack projection per request; never cache across actors or requests."""
        try:
            active, policy = self._policy(now)
            current, release = self._release(scope.scope, policy)
            if current != scope:
                return None
            cat, cfg, urls, bindings = self._load(scope, release, policy, now)
        except (OSError, ValueError, LookupError, TypeError):
            return None

        def check(anchor: AnchoredEUQuote) -> EUQuoteResult:
            return check_reviewed_eu_quote(
                operator=scope, catalog=cat, released_selection_for=lambda *_: cfg,
                registered_uri=urls.get, publication_for=bindings.__getitem__, scope=scope.scope, now=now,
                instrument_label=anchor.instrument, locator=anchor.locator, language=anchor.language,
                requested=anchor.date_requested, representation=anchor.representation,
                quote=anchor.quote, edition_celex=anchor.edition_celex, date_basis="draft_stated_date",
            )

        def still_current() -> bool:
            try:
                at = datetime.now(UTC)
                if self._policy(at)[0] != active:
                    return False
                rights = EditionRightsRegistry(policy.rights)
                for edition in cat.editions:
                    for op in (Operation.STORE, Operation.EXTRACT, Operation.DISPLAY):
                        rights.require(edition.original_sha256, scope.scope, op, now=at)
                return True
            except (OSError, ValueError, LookupError, TypeError):
                return False

        return (check, still_current) if still_current() else None

    def check(self, scope: EUOperatorScope, anchor: AnchoredEUQuote, now: datetime) -> EUQuoteResult:
        result = self.prepare(scope, now)
        if result is not None:
            check, still_current = result
            verdict = check(anchor)
            if still_current():
                return verdict
        return EUQuoteResult("UNDETERMINED", "reviewed_eu_source_unavailable")

    def validate_startup(self, now: datetime) -> None:
        try:
            _, policy = self._policy(now)
            for case in policy.cases:
                scope, release = self._release(case, policy)
                self._load(scope, release, policy, now)
        except (OSError, ValueError, LookupError, TypeError) as exc:
            raise EULibraryUnavailable("approved EU configuration could not start") from exc
