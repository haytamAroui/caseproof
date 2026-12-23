"""Conservative legal observations from a pinned corpus, for a frozen dossier."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from application.litigation.edition_resolution import EditionResolutionView, resolve_edition
from application.litigation.legal_model_review import MAX_DRAFT_CONTEXT
from application.litigation.legal_references import LegalCorpusConfig, check_legal_references
from application.litigation.legal_semantic_advisory import (
    burden_modality_advisory,
    quoted_burden_modality_advisory,
    quoted_scope_advisory,
)
from application.litigation.statutory_occurrence import (
    MAX_CHARS,
    MAX_ROWS,
    document_article_routes,
    scan_without_source,
)

_ARTICLE_PREVIEW = 1800
# A version/date asserted in the draft is not equivalent to the corpus owner's
# chosen edition. This bounded cue does not resolve temporal applicability.
_VERSION = re.compile(
    r"\b(?:version[ \t\u00a0]+(?:de[ \t\u00a0]+)?\d{4}|versie[ \t\u00a0]+(?:van[ \t\u00a0]+)?\d{4}|"
    r"version\s+(?:en\s+vigueur|applicable|historique|ant[ée]rieure|modifi[ée]e|consolid[ée]e|au|du)|"
    r"r[ée]daction\s+(?:en\s+vigueur|applicable|au|du)|"
    r"tekst\s+(?:zoals|op)|versie\s+(?:van\s+kracht|geldend|op|vorige|geconsolideerde)|geldend\s+op)\b",
    re.IGNORECASE,
)


# Explicit time qualifiers attached to a citation or its attached quotation.
# A dated contract or a date inside quoted legislation is not a request for
# a historical edition. The date itself does not establish applicability.
_TEMPORAL_QUALIFIER = re.compile(
    r"[ \t,(\u00a0]*(?:(?:tel(?:le)?\s+qu['’]il(?:\s+(?:est|était))?|zoals)\s+)?"
    r"(?:"
    r"(?:(?:en\s+vigueur|applicable)\s+(?:au|le|du)|van\s+kracht\s+(?:op|van)|geldend\s+(?:op|vanaf))"
    r"\s+\d{1,4}(?=[\s./-]|er\b|$)"
    r"|(?:en\s+vigueur\s+)?à\s+la\s+date\s+des\s+faits\b"
    r"|(?:van\s+kracht\s+)?ten\s+tijde\s+van\s+de\s+feiten\b"
    r")",
    re.IGNORECASE,
)
_ATTACHED_QUOTE = re.compile(
    r'[ \t\u00a0:,(]*(?:«[^»]+»|“[^”]+”|„[^“”]+[“”]|"[^"]+")',
)


def _requests_dated_edition(text: str, *, start: int, end: int, has_bound_quote: bool) -> bool:
    if _TEMPORAL_QUALIFIER.match(text, start, end):
        return True
    quoted = _ATTACHED_QUOTE.match(text, start, end) if has_bound_quote else None
    return bool(quoted and _TEMPORAL_QUALIFIER.match(text, quoted.end(), end))


# Only date qualifiers directly attached to THIS citation (or its bound quote) can
# select dated text. Never use an invoice date, a date inside a quotation, or a
# nearby article's qualifier. Unknown/ambiguous human wording remains unresolved.
_DATED_SUFFIX = re.compile(
    r"[\s,(]*(?:version (?:au|du)|(?:version )?(?:en vigueur|applicable) (?:au|le|du)|versie (?:op|van)|"
    r"(?:versie )?(?:van kracht|geldend) op)\s+([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{2}/[0-9]{2}/[0-9]{4})[\s).;!?]*",
    re.IGNORECASE,
)


def _attached_legal_date(text: str, *, start: int, end: int, has_bound_quote: bool) -> str | None:
    tail = text[start:end]
    quoted = _ATTACHED_QUOTE.match(tail) if has_bound_quote else None
    match = _DATED_SUFFIX.fullmatch(tail[quoted.end():] if quoted else tail)
    if not match:
        return None
    raw = match.group(1)
    if "/" in raw:
        day, month, year = raw.split("/")
        return f"{year}-{month}-{day}"
    return raw


def build_dossier_legal_check(
    regions: Mapping[str, str],
    config: LegalCorpusConfig | None,
    *, edition_override: tuple[str, str] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "not_configured",
        "edition_evidence_schema": 1,
        "corpus_pack_sha256": None,
        "rows": [],
        "omitted_rows": 0,
        "scanned_regions": [],
        "skipped_regions": [],
        "claim_support": "not_assessed",
    }
    document_routes, scoped_starts = document_article_routes(regions)
    if document_routes.locations:
        result["document_article_routes"] = document_routes.model_dump(mode="json")
    if config is None:
        result["unassessed_article_inventory"] = scan_without_source(regions).model_dump(mode="json")
        return result
    if config.reviewed_manifest_sha256:
        result["reviewed_manifest_sha256"] = config.reviewed_manifest_sha256
        if config.reviewed_provisions is not None:
            result["reviewed_release_sha256"] = config.reviewed_provisions.release_sha256
    if config.synthetic_test_dataset:
        result["dataset_scope"] = "synthetic_fixture_not_authority"
    result["corpus_pack_sha256"] = config.pack_sha256
    if config.failures or not config.records or (
        config.edition_catalog is not None and config.edition_catalog.corpus_pack_sha256 != result["corpus_pack_sha256"]
    ):
        result["status"] = "corpus_unavailable"
        result["unassessed_article_inventory"] = scan_without_source(regions).model_dump(mode="json")
        return result
    result["status"] = "checked_scope"
    records = {record.key: record for record in config.records}
    remaining = MAX_CHARS
    for part, text in regions.items():
        # No clipped text is passed to the citation checker as a complete region.
        if len(text) > remaining:
            result["skipped_regions"].append(part)
            continue
        remaining -= len(text)
        result["scanned_regions"].append(part)
        for obs in check_legal_references(
            text,
            config.records,
            config.act_aliases,
            chosen_versions=(dict(config.chosen_versions) | {edition_override[0]: edition_override[1]}
                             if edition_override else config.chosen_versions),
            strict=True,
            v3=True,
            authority=True,
            require_consistent_edition=True,
            document_scoped_starts=scoped_starts[part],
        ):
            if len(result["rows"]) >= MAX_ROWS:
                result["omitted_rows"] += 1
                continue
            start = text.rfind("\n", 0, obs.start) + 1
            end = text.find("\n", obs.end)
            end = len(text) if end < 0 else end
            context_truncated = end - start > MAX_DRAFT_CONTEXT
            if context_truncated:
                lo, hi = max(start, obs.start - 160), min(end, obs.end + 240)
                context = text[lo:hi]
            else:
                context = text[start:end]
            explicit_version = obs.article is not None and (
                _VERSION.search(text, start, end) is not None
                or _requests_dated_edition(text, start=obs.end, end=end, has_bound_quote=obs.quote is not None)
            )
            record = records.get(obs.corpus_key) if obs.corpus_key else None
            resolution: EditionResolutionView | None = None
            date_blocked = explicit_version
            if explicit_version and config.edition_catalog and obs.article and obs.language:
                requested_day = _attached_legal_date(text, start=obs.end, end=end, has_bound_quote=obs.quote is not None)
                if _VERSION.search(text, start, obs.start):
                    requested_day = None  # Another date/version cue precedes this mention on the same line.
                resolution = resolve_edition(
                    config.edition_catalog, act=config.act_aliases.get(obs.act_code or "", ""),
                    article=obs.article, language=obs.language, requested_date=requested_day,
                    date_basis="draft_stated_date" if requested_day else "unspecified", selected_record=record,
                )
                date_blocked = resolution.state != "pinned_text"
            if date_blocked:
                record = None
            advisory = None
            if record and obs.quote is None and (
                obs.reason == "article_exists_in_corpus_no_quotation_checked_claim_not_verified"
            ):
                advisory = burden_modality_advisory(
                    text, start=obs.start, end=obs.end, article_text=record.derived_text,
                )
            elif (
                record and part == "word/document.xml" and obs.quote and not context_truncated
                and obs.reason == "quotation_found_verbatim_in_corpus_article"
            ):
                advisory = quoted_burden_modality_advisory(
                    text, start=obs.start, end=obs.end, article_text=record.derived_text, quote=obs.quote,
                )
                if advisory is None:
                    advisory = quoted_scope_advisory(
                        text, start=obs.start, end=obs.end, article_text=record.derived_text, quote=obs.quote,
                    )
            provenance = config.reviewed_provisions.by_record[record.key] if record and config.reviewed_provisions else None
            # A corpus release permits checking; it is not permission to serve/transfer a passage.
            # Frozen views retain only identifiers. Recheck display rights at the time of each read.
            if provenance:
                advisory = None
            result["rows"].append(
                {
                    "region": part,
                    "reference_id": obs.reference_id,
                    "start": obs.start,
                    "end": obs.end,
                    "citation": obs.raw_text,
                    "draft_context": context,
                    "draft_context_truncated": context_truncated,
                    "quote": obs.quote,
                    "status": "UNDETERMINED" if date_blocked else str(obs.status),
                    "reason": (
                        resolution.reason if resolution and date_blocked else
                        "requested_version_absent_from_chosen_corpus" if date_blocked else obs.reason
                    ),
                    **({"edition_resolution": resolution.model_dump(mode="json")} if resolution else {}),
                    "article": obs.article,
                    "corpus_version": record.version if record else None,
                    "source_uri": record.source_uri if record else None,
                    "source_sha256": record.derived_sha256 if record else None,
                    # Immutable metadata only. An official-looking URL or matching digest
                    # does not establish publication authority, permissions, or applicability.
                    "edition_source": {
                        "act": record.act, "article": record.article, "language": record.language,
                        "edition": record.version,
                        # Old bundled demonstrations declare their fixture status in the preserved source notice.
                        # Neither an ELI URL nor an acquisition kind promotes a capture to official verification.
                        "source_kind": "synthetic" if record.source_notes.startswith("OFFLINE VERIFICATION FIXTURE")
                        else record.source_artifact_kind,
                        "acquired_at": record.acquired_at, "consolidated": record.consolidated,
                        "original_sha256": record.original_sha256, "derived_sha256": record.derived_sha256,
                    } if record else None,
                    **({"reviewed_provenance": provenance.model_dump(mode="json")} if provenance else {}),
                    "article_excerpt": record.derived_text[:_ARTICLE_PREVIEW] if record and not provenance else None,
                    "article_excerpt_truncated": bool(record and len(record.derived_text) > _ARTICLE_PREVIEW),
                    "semantic_advisory": advisory,
                }
            )
    if result["skipped_regions"] or result["omitted_rows"]:
        result["status"] = "partial_scope"
    return result
