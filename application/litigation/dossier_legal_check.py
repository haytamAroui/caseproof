"""Conservative legal observations from a pinned corpus, for a frozen dossier."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from application.litigation.legal_model_review import MAX_DRAFT_CONTEXT
from application.litigation.legal_references import LegalCorpusConfig, check_legal_references
from application.litigation.legal_semantic_advisory import (
    burden_modality_advisory,
    quoted_burden_modality_advisory,
    quoted_scope_advisory,
)

_MAX_ROWS = 200
_MAX_CHARS = 300_000
_ARTICLE_PREVIEW = 1800
# A version/date asserted in the draft is not equivalent to the corpus owner's
# chosen edition. This bounded cue does not resolve temporal applicability.
_VERSION = re.compile(
    r"\b(?:version(?:\s+(?:en\s+vigueur|applicable|historique|au|du|de))?|"
    r"r[ée]daction\s+(?:en\s+vigueur|applicable|au|du)|"
    r"tekst\s+(?:zoals|op)|versie|geldend\s+op)\b",
    re.IGNORECASE,
)


def build_dossier_legal_check(
    regions: Mapping[str, str],
    config: LegalCorpusConfig | None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "not_configured",
        "corpus_pack_sha256": None,
        "rows": [],
        "omitted_rows": 0,
        "scanned_regions": [],
        "skipped_regions": [],
        "claim_support": "not_assessed",
    }
    if config is None:
        return result
    result["corpus_pack_sha256"] = config.pack_sha256
    if config.failures or not config.records:
        result["status"] = "corpus_unavailable"
        return result
    result["status"] = "checked_scope"
    records = {record.key: record for record in config.records}
    remaining = _MAX_CHARS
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
            chosen_versions=config.chosen_versions,
            strict=True,
            v3=True,
            authority=True,
            require_consistent_edition=True,
        ):
            if len(result["rows"]) >= _MAX_ROWS:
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
            explicit_version = obs.article is not None and _VERSION.search(text, start, end) is not None
            record = records.get(obs.corpus_key) if obs.corpus_key and not explicit_version else None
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
                    "status": "UNDETERMINED" if explicit_version else str(obs.status),
                    "reason": "draft_version_not_resolved" if explicit_version else obs.reason,
                    "article": obs.article,
                    "corpus_version": record.version if record else None,
                    "source_uri": record.source_uri if record else None,
                    "source_sha256": record.derived_sha256 if record else None,
                    "article_excerpt": record.derived_text[:_ARTICLE_PREVIEW] if record else None,
                    "article_excerpt_truncated": bool(record and len(record.derived_text) > _ARTICLE_PREVIEW),
                    "semantic_advisory": advisory,
                }
            )
    if result["skipped_regions"] or result["omitted_rows"]:
        result["status"] = "partial_scope"
    return result
