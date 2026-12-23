"""Private evaluation is not allowed to treat a self-described source or frozen grant as authority."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Protocol

from application.litigation.corpus import HTML_KIND, PDF_KIND
from application.litigation.edition_resolution import EditionResolutionView, resolve_edition
from application.litigation.frontend_contract import StatutoryEditionSourceView
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.statutory_provenance import StatutoryProvenance


class CurrentReviewedSources(Protocol):
    """Production wiring is the signed operator store. Never construct from observation JSON."""

    def select(self, case: str) -> LegalCorpusConfig: ...
    def require_citation_export(
        self,
        case: str,
        *,
        manifest_sha256: str,
        frozen_release_sha256: str,
        frozen_catalog_sha256: str,
        logical_pack_sha256: str,
        historical: bool,
    ) -> None: ...


def private_target(
    target: dict[str, Any],
    language: str,
) -> tuple[StatutoryEditionSourceView, StatutoryProvenance, EditionResolutionView]:
    try:
        s = StatutoryEditionSourceView.model_validate(target["edition_source"])
        p = StatutoryProvenance.model_validate_json(json.dumps(target["reviewed_provenance"]))
        d = EditionResolutionView.model_validate_json(json.dumps(target["edition_resolution"]))
        if (
            s.source_kind not in {"publisher_file", "official_text_capture", HTML_KIND, PDF_KIND}
            or not s.act
            or not s.acquired_at
            or (s.article, s.edition, s.derived_sha256, s.language)
            != (target["article"], target["edition"], target["derived_sha256"], language)
            or (d.act, d.language, d.article, d.selected_version, d.selected_edition_id, d.subdivision)
            != (s.act, s.language, s.article, s.edition, p.edition_id, p.subdivision)
            or d.state != "pinned_text"
            or d.reason != "dated_text_pinned"
            or d.date_basis == "unspecified"
            or not d.requested_date
            or d.requested_date != date.fromisoformat(d.requested_date).isoformat()
            or d.source_evidence_sha256 not in p.publication_digests
        ):
            raise ValueError("unscoped source")
        return s, p, d
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            "private decisive target requires reviewed identity, provenance, rights and dated publication"
        ) from exc


def has_current_source(
    *,
    library: CurrentReviewedSources | None,
    matter: str | None,
    observed_matter: str | None,
    target: dict[str, Any],
    row: dict[str, Any],
    check: dict[str, Any],
    language: str,
) -> bool:
    """Compare BOTH independent pins and the operator's current scoped rights. No legal inference."""
    if library is None or not matter or observed_matter != matter or check.get("dataset_scope") is not None:
        return False
    try:
        s, p, d = private_target(target, language)
        if (
            (row.get("article"), row.get("corpus_version"), row.get("source_sha256"))
            != (s.article, s.edition, s.derived_sha256)
            or row.get("edition_source") != s.model_dump(mode="json")
            or row.get("reviewed_provenance") != p.model_dump(mode="json")
            or row.get("edition_resolution") != d.model_dump(mode="json")
            or check.get("reviewed_manifest_sha256") != p.manifest_sha256
            or check.get("reviewed_release_sha256") != p.release_sha256
        ):
            return False
        config = library.select(matter)  # Reopens exact release + checks active approval, expiry and scope.
        reviewed = config.reviewed_provisions
        cat = config.edition_catalog
        if (
            config.failures
            or config.synthetic_test_dataset
            or reviewed is None
            or cat is None
            or config.pack_sha256 != check.get("corpus_pack_sha256")
            or config.reviewed_manifest_sha256 != p.manifest_sha256
            or (reviewed.release_sha256, reviewed.manifest_sha256) != (p.release_sha256, p.manifest_sha256)
            or (cat.sha256, cat.corpus_pack_sha256) != (d.catalog_sha256, config.pack_sha256)
        ):
            return False
        matches = [
            r
            for r in config.records
            if reviewed.by_record.get(r.key) == p
            and (
                r.act,
                r.article,
                r.language,
                r.version,
                r.source_artifact_kind,
                r.acquired_at,
                r.original_sha256,
                r.derived_sha256,
                r.consolidated,
            )
            == (
                s.act,
                s.article,
                s.language,
                s.edition,
                s.source_kind,
                s.acquired_at,
                s.original_sha256,
                s.derived_sha256,
                s.consolidated,
            )
        ]
        if (
            len(matches) != 1
            or resolve_edition(
                cat,
                act=s.act,
                article=s.article,
                language=s.language,
                requested_date=d.requested_date,
                date_basis=d.date_basis,
                selected_record=matches[0],
            )
            != d
        ):
            return False
        # The right to check is distinct from permission to publish citation metadata.
        library.require_citation_export(
            matter,
            manifest_sha256=p.manifest_sha256,
            frozen_release_sha256=p.release_sha256,
            frozen_catalog_sha256=d.catalog_sha256,
            logical_pack_sha256=config.pack_sha256,
            historical=False,
        )
        return True
    except (ValueError, KeyError, OSError):
        # Denials, unreadable installs and stale policy all mean NO private decisive credit.
        return False
