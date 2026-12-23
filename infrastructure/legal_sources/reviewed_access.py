"""Read-only operator store. Nothing is fetched; no URL or path is accepted from a case."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from application.litigation.corpus import ArticleRecord, CorpusError
from application.litigation.corpus_release import Candidate, ReleaseLedger
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.legal_source_registry import SourceRegistry
from application.litigation.local_corpus_library import MAX_PACK_BYTES, decode_corpus_pack
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
    Representation,
    validate_publication_evidence,
)
from application.litigation.reviewed_corpus_pack import ReviewedCandidate, reopen_reviewed_candidate
from application.litigation.statutory_provenance import ID, Digest, StatutoryProvenance, bind_provisions


class Unavailable(ValueError):
    """Fixed public message, including for unreadable policy, revoked grant or mismatch."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Approval(_Strict):
    reviewer_id: ID
    receipt_reference: ID
    checks: frozenset[ID]


class ReleasePin(_Strict):
    manifest_sha256: Digest
    serialized_pack_sha256: Digest
    review_basis: ID


class Policy(_Strict):
    schema_version: Literal[1]
    enabled_reviewers: frozenset[ID]
    releases: dict[Digest, ReleasePin]
    approvals: dict[Digest, Approval]  # externally recorded review of exactly this link
    rights: tuple[PublicationRights, ...] = Field(max_length=10000)


class EvidenceLink(_Strict):
    schema_version: Literal[1]
    publication_resource_id: ID
    artifact: PublicationArtifact
    link: PublicationEvidence


@dataclass(frozen=True)
class Original:
    raw: bytes
    sha256: str
    page: int
    printed_page: str


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in items:
        if k in obj:
            raise Unavailable("duplicate metadata field")
        obj[k] = v
    return obj


class ReviewedLawLibrary:
    def __init__(self, root: Path, pins: Mapping[str, str], *, clock: Callable[[], datetime] | None = None):
        if not root.is_absolute() or root != root.resolve(strict=True) or not root.is_dir():
            raise Unavailable("invalid protected law store")
        self.root, self.pins = root, dict(pins)
        self.clock = clock or (lambda: datetime.now(UTC))

    def _path(self, relative: str) -> Path:
        p = self.root / relative
        if p.resolve(strict=True) != p or not p.is_file():
            raise Unavailable("protected evidence unavailable")
        return p

    def _read(self, relative: str, max_bytes: int) -> bytes:
        with self._path(relative).open("rb") as stream:
            raw = stream.read(max_bytes + 1)
        if not raw or len(raw) > max_bytes:
            raise Unavailable("protected evidence unavailable")
        return raw

    def _object(self, d: str, max_bytes: int = MAX_PACK_BYTES) -> bytes:
        if re.fullmatch(r"[a-f0-9]{64}", d) is None:
            raise Unavailable("invalid protected object")
        raw = self._read("objects/" + d, max_bytes)
        if hashlib.sha256(raw).hexdigest() != d:
            raise Unavailable("protected object changed")
        return raw

    def _policy(self) -> Policy:
        raw = self._read("law-policy.json", 4 * 1024 * 1024)
        json.loads(raw, object_pairs_hook=_unique)
        return Policy.model_validate_json(raw)

    def _released(self, release: str, policy: Policy, now: datetime) -> None:
        pin = policy.releases[release]

        def verify(c: Candidate, basis: str, at: datetime) -> bool:
            return (
                basis == pin.review_basis
                and c.digest == release
                and c.manifest_sha256 == pin.manifest_sha256
                and c.pack_sha256 == pin.serialized_pack_sha256
                and at == now
            )

        ledger = ReleaseLedger(
            self._path("releases.sqlite3"),
            read_only=True,
            authorize=lambda actor, op: op == "review" and actor in policy.enabled_reviewers,
            verify_reviewed_candidate=verify,
        )
        ledger.require_published(release, now=now)

    def _open(self, release: str, policy: Policy, now: datetime) -> LegalCorpusConfig:
        pin = policy.releases[release]
        self._released(release, policy, now)
        raw = self._object(pin.serialized_pack_sha256)
        candidate = ReviewedCandidate(raw, self._object(pin.manifest_sha256, 16 * 1024 * 1024))
        manifest = reopen_reviewed_candidate(candidate, trusted_manifest_sha256=pin.manifest_sha256)
        config = decode_corpus_pack(raw)

        registry = SourceRegistry.from_file(self._path("source-registry.json"))
        for provision in manifest["provisions"]:
            registered = registry.require(provision["resource_id"])
            if (registered.act, registered.subdivision, registered.language, registered.representation) != (
                provision["act"],
                provision["subdivision"],
                provision["language"],
                "consolidated_text",
            ) or not all(registered.permitted(op, on=now.date()) for op in ("store", "extract")):
                raise Unavailable("source no longer admitted for checking")

        return replace(
            config,
            reviewed_provisions=bind_provisions(
                config.records, manifest, release_sha256=release, manifest_sha256=pin.manifest_sha256
            ),
        )

    def _still_allowed(
        self,
        release: str,
        case: str,
        policy: Policy,
        registry: SourceRegistry,
        resource: str,
        digest: str,
        operations: tuple[Operation, ...],
    ) -> None:
        now = self.clock()
        latest = self._policy()
        reg = SourceRegistry.from_file(self._path("source-registry.json"))
        if latest != policy or reg != registry:
            raise Unavailable("source permissions changed during inspection")
        self._released(release, latest, now)
        rights = EditionRightsRegistry(latest.rights)
        for operation in operations:
            if not reg.require(resource).permitted(operation.value, on=now.date()):
                raise Unavailable("operation expired")
            rights.require(digest, case, operation, now=now)

    def select(self, case: str) -> LegalCorpusConfig:
        try:
            return self._open(self.pins[case], self._policy(), self.clock())
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            raise CorpusError("reviewed statutory release currently unavailable") from exc

    def _record(
        self, case: str, frozen: dict[str, Any], policy: Policy, now: datetime
    ) -> tuple[StatutoryProvenance, ArticleRecord]:
        if case not in self.pins:
            raise Unavailable("not configured")
        prov = StatutoryProvenance.model_validate_json(json.dumps(frozen["reviewed_provenance"]))
        edition = frozen["edition_source"]
        config = self._open(prov.release_sha256, policy, now)
        if config.pack_sha256 != frozen["corpus_pack_sha256"]:
            raise Unavailable("unbound original")
        refs = config.reviewed_provisions
        assert refs is not None
        records = [
            r
            for r in config.records
            if refs.by_record[r.key] == prov
            and (r.act, r.language, r.article, r.version, r.original_sha256, r.derived_sha256)
            == (
                edition["act"],
                edition["language"],
                edition["article"],
                edition["edition"],
                edition["original_sha256"],
                edition["derived_sha256"],
            )
        ]
        if len(records) != 1:
            raise Unavailable("unbound article")
        return prov, records[0]

    def consolidation(self, *, case: str, frozen: dict[str, Any]) -> dict[str, Any]:
        try:
            policy, now = self._policy(), self.clock()
            prov, rec = self._record(case, frozen, policy, now)
            registry = SourceRegistry.from_file(self._path("source-registry.json"))
            source = registry.require(prov.resource_id)
            if (source.act, source.subdivision, source.language, source.representation) != (
                rec.act,
                prov.subdivision,
                rec.language,
                "consolidated_text",
            ) or not source.permitted("display", on=now.date()):
                raise Unavailable("not available")
            EditionRightsRegistry(policy.rights).require(
                rec.original_sha256, case, Operation.DISPLAY, now=now
            )
            if hashlib.sha256(rec.derived_text.encode()).hexdigest() != rec.derived_sha256:
                raise Unavailable("changed article")
            self._still_allowed(
                prov.release_sha256,
                case,
                policy,
                registry,
                prov.resource_id,
                rec.original_sha256,
                (Operation.DISPLAY,),
            )
            limit = 32_000
            return {
                "schema": "caseproof-reviewed-consolidation-v1",
                "reference_id": frozen["reference_id"],
                "snapshot_hash": frozen["snapshot_hash"],
                "language": rec.language,
                "edition_id": prov.edition_id,
                "article_sha256": rec.derived_sha256,
                "text": rec.derived_text[:limit],
                "truncated": len(rec.derived_text) > limit,
                "basis": "consolidation_only",
                "applicability": "human_review_required",
            }
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            raise Unavailable("source not available for this review") from exc

    def original(self, *, case: str, frozen: dict[str, Any], receipt: str) -> Original:
        """Current authority + granular rights on the exact frozen row; never substitute latest."""
        try:
            policy, now = self._policy(), self.clock()
            prov, _ = self._record(case, frozen, policy, now)
            edition = frozen["edition_source"]
            if receipt not in prov.publication_digests:
                raise Unavailable("unbound original")
            proof_raw = self._object(receipt, 256 * 1024)
            json.loads(proof_raw, object_pairs_hook=_unique)
            doc = EvidenceLink.model_validate_json(proof_raw)
            link, artifact = doc.link, doc.artifact
            registry = SourceRegistry.from_file(self._path("source-registry.json"))
            source = registry.require(prov.resource_id)
            pub = registry.require(doc.publication_resource_id)
            if (
                source.resource_id != link.resource_id
                or link.article != edition["article"]
                or (source.act, source.subdivision, source.language)
                != (edition["act"], prov.subdivision, edition["language"])
                or (pub.act, pub.subdivision, pub.language)
                != (source.act, source.subdivision, source.language)
                or pub.representation != "enacting_law_record"
                or pub.document_id != artifact.issue.publisher_record_id
                or artifact.issue.language != source.language
                or artifact.representation != Representation.ORIGINAL_ISSUE
                or not all(
                    pub.permitted(op.value, on=now.date())
                    for op in (Operation.DISPLAY, Operation.EXPORT_ORIGINAL)
                )
            ):
                raise Unavailable("unapproved publication")
            reviewed = policy.approvals[receipt]
            approval = ProvenanceApproval(
                reviewed.reviewer_id, link, reviewed.receipt_reference, reviewed.checks
            )
            # Do not let a retained policy approval supply permissions for another issue or case.
            rights = EditionRightsRegistry(policy.rights)
            rights.require(artifact.sha256, case, Operation.DISPLAY, now=now)
            if reviewed.reviewer_id not in policy.enabled_reviewers:
                raise Unavailable("reviewer no longer approved")
            raw: dict[str, bytes] = {}

            def read_original(d: str) -> bytes:
                raw[d] = self._object(d)
                return raw[d]

            def read_layer(d: str, page: int) -> bytes:
                if d != artifact.sha256 or page != link.physical_pdf_page or not link.layer_sha256:
                    raise Unavailable("mismatched page")
                return self._object(link.layer_sha256)

            # Unreviewed parental identities, amendments lacking verified parent and OCR-only pages stay unavailable.
            tier = validate_publication_evidence(
                link,
                artifact=artifact,
                read_object=read_original,
                rights=rights,
                scope=case,
                now=now,
                approval=approval,
                read_page_layer=read_layer,
                operation=Operation.EXPORT_ORIGINAL,
            )
            body = raw[artifact.sha256]
            if tier != "reviewed_publication" or not body.startswith(b"%PDF-"):
                raise Unavailable("not a reviewed original")
            ops = (Operation.DISPLAY, Operation.EXPORT_ORIGINAL) + (
                (Operation.EXTRACT,) if link.layer_sha256 else ()
            )
            self._still_allowed(
                prov.release_sha256, case, policy, registry, doc.publication_resource_id, artifact.sha256, ops
            )
            return Original(body, artifact.sha256, link.physical_pdf_page, link.printed_page)
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            raise Unavailable("original not available for this review") from exc


def from_environ(environ: Mapping[str, str]) -> ReviewedLawLibrary | None:
    root = environ.get("CASEPROOF_REVIEWED_LAW_ROOT")
    raw = environ.get("CASEPROOF_REVIEWED_LAW_MATTER_PINS")
    if not root and not raw:
        return None
    if not root or not raw:
        raise Unavailable("reviewed law store and matter pins must be configured together")
    json.loads(raw, object_pairs_hook=_unique)
    pins = TypeAdapter(dict[ID, Digest]).validate_json(raw)
    if not pins:
        raise Unavailable("reviewed law store requires explicit matter release pins")
    return ReviewedLawLibrary(Path(root), pins)
