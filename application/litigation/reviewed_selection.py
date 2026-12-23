"""Join independently reviewed candidate bytes, legal time, and source-specific publication evidence.

Not a release service. No network, activation, matter-map write, sign-off or legal applicability decision.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from typing import Any

from application.litigation.corpus import CorpusError
from application.litigation.edition_resolution import ReviewedEditionCatalog
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.local_corpus_library import decode_corpus_pack
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    validate_publication_evidence,
)
from application.litigation.reviewed_corpus_pack import (
    RegistryResource,
    ReviewedCandidate,
    canonical,
    check_pack_declarations,
    digest,
    read_candidate_manifest,
)


@dataclass(frozen=True, slots=True)
class PublicationBinding:
    """Trusted resolver's local materials; the receipt identity is recomputed, not self-asserted."""

    link: PublicationEvidence
    artifact: PublicationArtifact
    approval: ProvenanceApproval
    rights: EditionRightsRegistry
    read_object: Callable[[str], bytes]
    read_page_layer: Callable[[str, int], bytes] | None = None
    resolve_parent: Callable[[str], PublicationEvidence | None] | None = None

    def receipt_bytes(self) -> bytes:
        link = asdict(self.link)
        link["expected_issue"]["publication_date"] = self.link.expected_issue.publication_date.isoformat()
        artifact = asdict(self.artifact)
        artifact["issue"]["publication_date"] = self.artifact.issue.publication_date.isoformat()
        return canonical(
            {
                "schema": "caseproof-reviewed-publication-binding-v1",
                "link": link,
                "artifact": artifact,
                "approval_receipt": self.approval.receipt_reference,
                "reviewer": self.approval.reviewer_id,
                "checks": sorted(self.approval.checks),
            }
        )


def bind_reviewed_candidate(
    candidate: ReviewedCandidate,
    *,
    manifest_pin: str,
    catalog: ReviewedEditionCatalog,
    resolve_resource: Callable[[str], RegistryResource],
    publication_for: Callable[[str], PublicationBinding],
    scope: str,
    now: datetime,
) -> LegalCorpusConfig:
    """Validate metadata for potential use. The caller must separately authorize any release.

    Unreviewed historical alternatives may be displayed as unknown by the standalone resolver,
    but a signed candidate selection cannot invent a version, publication reference, or time span.
    """
    if not scope.strip() or now.utcoffset() is None:
        raise CorpusError("reviewed selection requires explicit scope and timezone")
    manifest = read_candidate_manifest(candidate, trusted_manifest_sha256=manifest_pin)
    if datetime.fromisoformat(catalog.reviewed_as_of) > now:
        raise CorpusError("catalogue review is dated in the future")
    if manifest["logical_pack_sha256"] != catalog.corpus_pack_sha256:
        raise CorpusError("reviewed selections disagree about corpus")
    sources = {}
    for meta in manifest["provisions"]:
        source = resolve_resource(meta["resource_id"])
        if (
            source.representation != "consolidated_text"
            or (source.act, source.language, source.subdivision)
            != (meta["act"], meta["language"], meta["subdivision"])
            or not all(source.permitted(op, on=now.date()) for op in ("store", "extract", "display"))
        ):
            raise CorpusError("reviewed provision, source identity or current use rights disagree")
        sources[meta["resource_id"]] = source
    if manifest["serialized_pack_sha256"] != digest(candidate.pack_bytes):
        raise CorpusError("candidate transport mismatch")
    config = decode_corpus_pack(candidate.pack_bytes)
    check_pack_declarations(manifest, config)
    if catalog.corpus_pack_sha256 != config.pack_sha256 or config.failures:
        raise CorpusError("reviewed selections disagree about corpus")
    records = {(r.act, r.language, r.article, r.version): r for r in config.records}
    rows: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    seen: set[tuple[str, str, str, str]] = set()
    for r in manifest["provisions"]:
        key = (r["act"], r["language"], r["article"], r["pack_version"])
        record = records.get(key)
        source = sources[r["resource_id"]]
        if (
            record is None
            or key in seen
            or (record.original_sha256, record.derived_sha256, record.source_uri)
            != (r["original_sha256"], r["article_sha256"], source.url)
        ):
            raise CorpusError("decoded record differs from reviewed source")
        seen.add(key)
        rows[(r["act"], r["subdivision"], r["language"], r["article"], r["edition_id"])] = r
    if seen != set(records):
        raise CorpusError("reviewed selection does not cover the decoded records")
    for group in catalog.histories.values():
        for history in group:
            for interval in history.intervals:
                row = rows.get(
                    (history.act, history.subdivision, history.language, history.article, interval.edition_id)
                )
                if (
                    row is None
                    or (row["pack_version"], row["original_sha256"], row["article_sha256"])
                    != (interval.pack_version, interval.source_sha256, interval.article_sha256)
                    or interval.source_evidence_sha256 not in row["publication_digests"]
                ):
                    raise CorpusError("historical record not bound to reviewed provision and publication")
                bound = publication_for(interval.source_evidence_sha256)
                if (
                    digest(bound.receipt_bytes()) != interval.source_evidence_sha256
                    or (bound.link.resource_id, bound.link.article, bound.link.expected_issue.language)
                    != (row["resource_id"], history.article, history.language)
                    or validate_publication_evidence(
                        bound.link,
                        artifact=bound.artifact,
                        read_object=bound.read_object,
                        rights=bound.rights,
                        scope=scope,
                        now=now,
                        approval=bound.approval,
                        operation=Operation.DISPLAY,
                        read_page_layer=bound.read_page_layer,
                        resolve_parent=bound.resolve_parent,
                    )
                    != "reviewed_publication"
                ):
                    raise CorpusError("historical publication not independently reviewed")
    return replace(config, edition_catalog=catalog, reviewed_manifest_sha256=manifest_pin)
