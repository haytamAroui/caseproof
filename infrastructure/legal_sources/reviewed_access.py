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

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from application.litigation.corpus import ArticleRecord, CorpusError
from application.litigation.corpus_release import Candidate, ReleaseLedger
from application.litigation.edition_resolution import MAX_CATALOG_BYTES, decode_reviewed_editions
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
from application.litigation.reviewed_corpus_pack import ReviewedCandidate, read_candidate_manifest
from application.litigation.reviewed_selection import PublicationBinding, bind_reviewed_candidate
from application.litigation.statutory_provenance import ID, Digest, StatutoryProvenance, bind_provisions


class Unavailable(ValueError):
    """Fixed public message, including for unreadable policy, revoked grant or mismatch."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Approval(_Strict):
    publication_resource_id: ID
    reviewer_id: ID
    receipt_reference: ID
    checks: frozenset[ID]


class ReleasePin(_Strict):
    dataset_scope: Literal["reviewed_legislation", "synthetic_rehearsal"]
    catalog_sha256: Digest | None
    manifest_sha256: Digest
    serialized_pack_sha256: Digest
    review_basis: ID


class Policy(_Strict):
    registry_sha256: Digest
    schema_version: Literal[1]
    enabled_reviewers: frozenset[ID]
    releases: dict[Digest, ReleasePin]
    approvals: dict[Digest, Approval]  # externally recorded review of exactly this link
    rights: tuple[PublicationRights, ...] = Field(max_length=10000)


class CanonicalLink(_Strict):
    kind: Literal["caseproof-reviewed-publication-binding-v1"] = Field(alias="schema")
    link: PublicationEvidence
    artifact: PublicationArtifact
    approval_receipt: ID
    reviewer: ID
    checks: tuple[ID, ...]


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
    def __init__(
        self,
        root: Path,
        pins: Mapping[str, str],
        *,
        policy_key: Ed25519PublicKey,
        active_policy: Path,
        allow_synthetic: bool,
        clock: Callable[[], datetime] | None = None,
    ):
        if not root.is_absolute() or root != root.resolve(strict=True) or not root.is_dir():
            raise Unavailable("invalid protected law store")
        if not active_policy.is_absolute() or active_policy.is_relative_to(root):
            raise Unavailable("current policy pin must be outside the review bundle")
        self.root, self.pins = root, dict(pins)
        self._active_policy, self._policy_key, self._allow_synthetic = (
            active_policy,
            policy_key,
            allow_synthetic,
        )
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

    def protected_policy_bytes(self) -> bytes:
        raw = self._read("law-policy.json", 4 * 1024 * 1024)
        locator = self._active_policy
        if locator.resolve(strict=True) != locator or not locator.is_file():
            raise Unavailable("independent active policy unavailable")
        with locator.open("rb") as f:
            active = f.read(70)
        if (
            not re.fullmatch(rb"[0-9a-f]{64}(?:\r?\n)?", active)
            or active.strip() != hashlib.sha256(raw).hexdigest().encode()
        ):
            raise Unavailable("policy is not the active operator-approved version")
        try:
            self._policy_key.verify(self._read("law-policy.ed25519", 64), raw)
        except InvalidSignature:
            raise Unavailable("invalid operator policy signature") from None
        json.loads(raw, object_pairs_hook=_unique)
        return raw

    def _policy(self) -> Policy:
        return Policy.model_validate_json(self.protected_policy_bytes())

    def protected_object(self, digest: str, *, limit: int) -> bytes:
        return self._object(digest, limit)

    def published_candidate(self, release: str, *, verify: Callable[[Candidate, str, datetime], bool],
                            reviewers: frozenset[str], now: datetime) -> Candidate:
        ledger = ReleaseLedger(
            self._path("releases.sqlite3"), read_only=True,
            authorize=lambda actor, op: op == "review" and actor in reviewers,
            verify_reviewed_candidate=verify,
        )
        return ledger.require_published(release, now=now)

    def _registry(self, policy: Policy) -> SourceRegistry:
        raw = self._read("source-registry.json", 4 * 1024 * 1024)
        if hashlib.sha256(raw).hexdigest() != policy.registry_sha256:
            raise Unavailable("unapproved source registry revision")
        return SourceRegistry.from_json(raw.decode("utf-8"))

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

    def _open(self, case: str, release: str, policy: Policy, now: datetime) -> LegalCorpusConfig:
        pin = policy.releases[release]
        if pin.dataset_scope == "synthetic_rehearsal" and not self._allow_synthetic:
            raise Unavailable("synthetic acceptance disabled")
        self._released(release, policy, now)
        meta = self._object(pin.manifest_sha256, 16 * 1024 * 1024)
        # Inspect only independently pinned metadata until the operation is authorized.
        manifest = read_candidate_manifest(
            ReviewedCandidate(b"", meta), trusted_manifest_sha256=pin.manifest_sha256
        )
        registry = self._registry(policy)
        rights = EditionRightsRegistry(policy.rights)

        def require_source_rights(at: datetime) -> None:
            for p in manifest["provisions"]:
                reg = registry.require(p["resource_id"])
                if (reg.act, reg.subdivision, reg.language, reg.representation) != (
                    p["act"],
                    p["subdivision"],
                    p["language"],
                    "consolidated_text",
                ):
                    raise Unavailable("mismatched reviewed source identity")
                for op in (Operation.STORE, Operation.EXTRACT):
                    if not reg.permitted(op.value, on=at.date()):
                        raise Unavailable("source no longer admitted for checking")
                    rights.require(p["original_sha256"], case, op, now=at)

        require_source_rights(now)
        raw = self._object(pin.serialized_pack_sha256)
        candidate = ReviewedCandidate(raw, meta)
        config = decode_corpus_pack(raw)
        if (
            manifest["serialized_pack_sha256"] != pin.serialized_pack_sha256
            or manifest["logical_pack_sha256"] != config.pack_sha256
        ):
            raise Unavailable("unbound reviewed transport")
        enriched = bind_provisions(
            config.records, manifest, release_sha256=release, manifest_sha256=pin.manifest_sha256
        )
        if any(
            r.source_uri != registry.require(enriched.by_record[r.key].resource_id).url
            for r in config.records
        ):
            raise Unavailable("unbound registered source origin")
        dated_publications: dict[str, PublicationBinding] = {}

        def dated_receipt(h: str) -> PublicationBinding:
            if h not in dated_publications:
                dated_publications[h] = self._binding(h, case, policy, registry, now)[0]
            return dated_publications[h]

        if pin.catalog_sha256:
            cat = decode_reviewed_editions(
                self._object(pin.catalog_sha256, MAX_CATALOG_BYTES),
                expected_sha256=pin.catalog_sha256,
                corpus_pack_sha256=config.pack_sha256,
            )
            config = bind_reviewed_candidate(
                candidate,
                manifest_pin=pin.manifest_sha256,
                catalog=cat,
                resolve_resource=registry.require,
                publication_for=dated_receipt,
                scope=case,
                now=now,
            )
        at = self.clock()
        if self._policy() != policy or self._registry(policy) != registry:
            raise Unavailable("source policy changed while loading")
        self._released(release, policy, at)
        require_source_rights(at)
        for h, binding in dated_publications.items():
            published = registry.require(policy.approvals[h].publication_resource_id)
            for op in (
                (Operation.DISPLAY, Operation.EXTRACT) if binding.link.layer_sha256 else (Operation.DISPLAY,)
            ):
                if not published.permitted(op.value, on=at.date()):
                    raise Unavailable("historical publication permission expired")
                binding.rights.require(binding.artifact.sha256, case, op, now=at)
        return replace(
            config,
            reviewed_provisions=enriched,
            reviewed_manifest_sha256=pin.manifest_sha256,
            synthetic_test_dataset=pin.dataset_scope == "synthetic_rehearsal",
        )

    def _binding(
        self, receipt: str, case: str, policy: Policy, registry: SourceRegistry, now: datetime
    ) -> tuple[PublicationBinding, str]:
        approved = policy.approvals[receipt]
        raw = self._object(receipt, 256 * 1024)
        json.loads(raw, object_pairs_hook=_unique)
        if approved.reviewer_id not in policy.enabled_reviewers:
            raise Unavailable("provenance reviewer no longer authorised")
        legacy = False
        if json.loads(raw).get("schema_version") == 1:
            legacy = True
            old = EvidenceLink.model_validate_json(raw)
            link, artifact = old.link, old.artifact
            if old.publication_resource_id != approved.publication_resource_id:
                raise Unavailable("incorrect publication resource")
        else:
            doc = CanonicalLink.model_validate_json(raw)
            link, artifact = doc.link, doc.artifact
        source, pub = registry.require(link.resource_id), registry.require(approved.publication_resource_id)
        if (pub.act, pub.subdivision, pub.language) != (source.act, source.subdivision, source.language) or (
            source.representation != "consolidated_text"
            or pub.representation != "enacting_law_record"
            or pub.document_id != artifact.issue.publisher_record_id
            or artifact.issue.language != source.language
            or artifact.representation != Representation.ORIGINAL_ISSUE
            or not pub.permitted(Operation.DISPLAY.value, on=now.date())
        ):
            raise Unavailable("publication origin or permissions mismatch")
        if link.layer_sha256 and not pub.permitted(Operation.EXTRACT.value, on=now.date()):
            raise Unavailable("publication layer extraction not permitted")
        approval = ProvenanceApproval(approved.reviewer_id, link, approved.receipt_reference, approved.checks)
        rights = EditionRightsRegistry(policy.rights)
        rights.require(artifact.sha256, case, Operation.DISPLAY, now=now)

        def read_original(h: str) -> bytes:
            if h != artifact.sha256:
                raise Unavailable("unbound publication object")
            body = self._object(h)
            if not body.startswith(b"%PDF-"):
                raise Unavailable("unavailable original PDF")
            return body

        def read_layer(h: str, page: int) -> bytes:
            if h != artifact.sha256 or page != link.physical_pdf_page or not link.layer_sha256:
                raise Unavailable("unbound publication layer")
            return self._object(link.layer_sha256)

        b = PublicationBinding(link, artifact, approval, rights, read_original, read_layer)
        if not legacy and b.receipt_bytes() != raw:
            raise Unavailable("publication receipt disagrees with independent approval")
        return b, approved.publication_resource_id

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
        reg = self._registry(latest)
        if latest != policy or reg != registry:
            raise Unavailable("source permissions changed during inspection")
        self._released(release, latest, now)
        rights = EditionRightsRegistry(latest.rights)
        for operation in operations:
            if not reg.require(resource).permitted(operation.value, on=now.date()):
                raise Unavailable("operation expired")
            rights.require(digest, case, operation, now=now)

    def require_citation_export(
        self, case: str, *, manifest_sha256: str, frozen_release_sha256: str | None = None,
        frozen_catalog_sha256: str | None = None, logical_pack_sha256: str | None = None,
        historical: bool = False,
    ) -> None:
        """Check today's rights on the exact signed selection; only new exports require it to be current.

        Historical identifiers can only come from verified, matter-scoped server receipts, not from a
        browser argument. Older receipts lacking the release ID can use their matching current pin only.
        """
        try:
            current = self.pins[case]  # Removing a matter from the governed source policy denies access.
            release = frozen_release_sha256 or current
            policy = self._policy()
            pin = policy.releases[release]
            if not historical and (release != current or (
                frozen_catalog_sha256 is not None and frozen_catalog_sha256 != pin.catalog_sha256
            )):
                raise Unavailable("corpus selection changed; recheck before release")
            if pin.manifest_sha256 != manifest_sha256 or (
                pin.dataset_scope == "synthetic_rehearsal" and not self._allow_synthetic
            ):
                raise Unavailable("not the current eligible matter release")
            reg = self._registry(policy)
            self._released(release, policy, self.clock())
            blob = self._object(manifest_sha256, 16 * 1024 * 1024)
            m = read_candidate_manifest(ReviewedCandidate(b"", blob), trusted_manifest_sha256=manifest_sha256)
            if m["serialized_pack_sha256"] != pin.serialized_pack_sha256 or (
                logical_pack_sha256 is not None and m["logical_pack_sha256"] != logical_pack_sha256
            ):
                raise Unavailable("release and manifest transport disagree")
            at = self.clock()
            # Stronger than checking just the rows quoted in the Word: require all loaded materials.
            rights = EditionRightsRegistry(policy.rights)
            for row in m["provisions"]:
                source = reg.require(row["resource_id"])
                if (source.act, source.subdivision, source.language, source.representation) != (
                    row["act"],
                    row["subdivision"],
                    row["language"],
                    "consolidated_text",
                ) or not source.permitted("export_citation", on=at.date()):
                    raise Unavailable("citation export not permitted")
                rights.require(row["original_sha256"], case, Operation.EXPORT_CITATION, now=at)
            if self._policy() != policy or self._registry(policy) != reg:
                raise Unavailable("source policy changed during authorization")
            self._released(release, policy, at)
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            raise Unavailable("citation export unavailable") from exc

    def select(self, case: str) -> LegalCorpusConfig:
        try:
            return self._open(case, self.pins[case], self._policy(), self.clock())
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            raise CorpusError("reviewed statutory release currently unavailable") from exc

    def _record(
        self, case: str, frozen: dict[str, Any], policy: Policy, now: datetime
    ) -> tuple[StatutoryProvenance, ArticleRecord]:
        if case not in self.pins:
            raise Unavailable("not configured")
        prov = StatutoryProvenance.model_validate_json(json.dumps(frozen["reviewed_provenance"]))
        edition = frozen["edition_source"]
        config = self._open(case, prov.release_sha256, policy, now)
        if config.pack_sha256 != frozen["corpus_pack_sha256"] or (
            frozen.get("reviewed_manifest_sha256") is not None
            and frozen["reviewed_manifest_sha256"] != prov.manifest_sha256
        ):
            raise Unavailable("unbound original")
        if date_evidence := frozen.get("edition_resolution"):
            if (
                not config.edition_catalog
                or date_evidence.get("catalog_sha256") != config.edition_catalog.sha256
            ):
                raise Unavailable("unbound frozen catalogue")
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
            registry = self._registry(policy)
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
            registry = self._registry(policy)
            binding, pub_id = self._binding(receipt, case, policy, registry, now)
            link, artifact = binding.link, binding.artifact
            pub = registry.require(pub_id)
            if (
                link.resource_id != prov.resource_id
                or link.article != edition["article"]
                or link.expected_issue.language != edition["language"]
                or not pub.permitted("export_original", on=now.date())
            ):
                raise Unavailable("unapproved publication")
            raw: dict[str, bytes] = {}

            def read_original(d: str) -> bytes:
                raw[d] = binding.read_object(d)
                return raw[d]

            # Unreviewed parental identities, amendments lacking verified parent and OCR-only pages stay unavailable.
            tier = validate_publication_evidence(
                link,
                artifact=artifact,
                read_object=read_original,
                rights=binding.rights,
                scope=case,
                now=now,
                approval=binding.approval,
                read_page_layer=binding.read_page_layer,
                operation=Operation.EXPORT_ORIGINAL,
            )
            body = raw[artifact.sha256]
            if tier != "reviewed_publication" or not body.startswith(b"%PDF-"):
                raise Unavailable("not a reviewed original")
            ops = (Operation.DISPLAY, Operation.EXPORT_ORIGINAL) + (
                (Operation.EXTRACT,) if link.layer_sha256 else ()
            )
            self._still_allowed(prov.release_sha256, case, policy, registry, pub_id, artifact.sha256, ops)
            return Original(body, artifact.sha256, link.physical_pdf_page, link.printed_page)
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            raise Unavailable("original not available for this review") from exc


def from_environ(environ: Mapping[str, str]) -> ReviewedLawLibrary | None:
    root = environ.get("CASEPROOF_REVIEWED_LAW_ROOT")
    raw = environ.get("CASEPROOF_REVIEWED_LAW_MATTER_PINS")
    key = environ.get("CASEPROOF_REVIEWED_LAW_POLICY_PUBLIC_KEY")
    active = environ.get("CASEPROOF_REVIEWED_LAW_POLICY_PIN_FILE")
    rehearsal = environ.get("CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE", "")
    if not any((root, raw, key, active, rehearsal)):
        return None
    if not root or not raw or not key or not re.fullmatch(r"[a-f0-9]{64}", key) or not active:
        raise Unavailable("reviewed law store and matter pins must be configured together")
    json.loads(raw, object_pairs_hook=_unique)
    pins = TypeAdapter(dict[ID, Digest]).validate_json(raw)
    if not pins:
        raise Unavailable("reviewed law store requires explicit matter release pins")
    if rehearsal not in ("", "YES"):
        raise Unavailable("invalid synthetic acceptance mode")
    if rehearsal == "YES":
        # Explicit DEV only. Never mix marked test releases into staging/pilot.
        if environ.get("CASEPROOF_SUPABASE_PROFILE", "development") not in ("development", "disposable-test"):
            raise Unavailable("synthetic acceptance is restricted to DEV or disposable-test")
    return ReviewedLawLibrary(
        Path(root),
        pins,
        policy_key=Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)),
        active_policy=Path(active),
        allow_synthetic=rehearsal == "YES",
    )
