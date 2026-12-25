"""One read-only legal reference research entry point for the pinned local indexes.

Input only public legal identifiers, never client text or matter names. The
LawCodex structural article result, supplementary document leads, native
Lexifina historical leads and official-registry handoff are separate outputs.
A secondary lead does not upgrade a missing/ambiguous primary article, establish
an applicable edition, grant rights or replace CaseProof's reviewed corpus.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from application.litigation.legal_discovery_catalog import CatalogIndex, CatalogQuery
from application.litigation.legal_discovery_handoff import prepare_registry_handoff
from application.litigation.legal_source_registry import SourceRegistry
from infrastructure.legal_sources.discovery_lexifina_instruments import lookup_instrument_metadata
from scripts.inventory_legal_discovery_mirrors import lookup_manifest
from scripts.query_legal_discovery_history import query_artifact


@dataclass(frozen=True, slots=True)
class ArtifactPin:
    path: Path
    sha256: str


def research_reference(
    query: CatalogQuery, *, lawcodex: ArtifactPin, registry: SourceRegistry,
    mirrors: ArtifactPin | None = None, instruments: ArtifactPin | None = None,
    history: ArtifactPin | None = None, source_act: str | None = None,
    source_article: str | None = None,
) -> dict[str, object]:
    primary = CatalogIndex(lawcodex.path, expected_sha256=lawcodex.sha256).resolve(query)
    handoff = prepare_registry_handoff(primary, registry)
    output: dict[str, object] = {
        "scope": "internal_legal_source_research_only", "query": asdict(query),
        "primary_article_discovery": asdict(primary), "official_registry_handoff": asdict(handoff),
        "supplementary_mirror_documents": {"status": "NOT_CONFIGURED"},
        "supplementary_lexifina_documents": {"status": "NOT_CONFIGURED"},
        "native_historical_lead": {"status": "NOT_CONFIGURED"},
        "source_verified": False, "edition_established": False, "rights_granted": False,
        "historical_source_identity_binding": "NOT_ESTABLISHED",
    }
    # Never infer a different NUMAC or automatically translate a citation.
    # For title/group-only queries, use the primary identity only if positively
    # resolved by exact catalog identity; historical source-native keys remain
    # an independent explicit input.
    numac = query.numac or (primary.candidates[0].numac if primary.status == "CANDIDATE" else None)
    if mirrors is not None:
        if numac is None:
            output["supplementary_mirror_documents"] = {"status": "EXACT_NUMAC_REQUIRED"}
        else:
            try:
                output["supplementary_mirror_documents"] = lookup_manifest(
                    mirrors.path, mirrors.sha256, numac=numac, language=query.language,
                )
            except (OSError, ValueError):
                output["supplementary_mirror_documents"] = {"status": "UNAVAILABLE", "reason": "pinned_artifact_unavailable"}
    if instruments is not None:
        if numac is None:
            output["supplementary_lexifina_documents"] = {"status": "EXACT_NUMAC_REQUIRED"}
        else:
            try:
                output["supplementary_lexifina_documents"] = lookup_instrument_metadata(
                    instruments.path, expected_sha256=instruments.sha256, numac=numac, language=query.language,
                )
            except (OSError, ValueError):
                output["supplementary_lexifina_documents"] = {"status": "UNAVAILABLE", "reason": "pinned_artifact_unavailable"}
    if history is not None:
        if not source_act or not source_article or not query.requested_date:
            output["native_historical_lead"] = {"status": "EXACT_NATIVE_KEYS_AND_DATE_REQUIRED"}
        else:
            try:
                output["native_historical_lead"] = query_artifact(
                    history.path, expected_sha256=history.sha256, source_act=source_act,
                    source_article=source_article, language=query.language, requested_date=query.requested_date,
                )
            except (OSError, ValueError):
                output["native_historical_lead"] = {"status": "UNAVAILABLE", "reason": "pinned_artifact_unavailable"}
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lawcodex", type=Path, required=True)
    parser.add_argument("--lawcodex-sha256", required=True)
    for component in ("mirrors", "instruments", "history"):
        parser.add_argument(f"--{component}", type=Path)
        parser.add_argument(f"--{component}-sha256")
    parser.add_argument("--numac")
    parser.add_argument("--title")
    parser.add_argument("--act")
    parser.add_argument("--subdivision")
    parser.add_argument("--article", required=True)
    parser.add_argument("--language", choices=("fr", "nl"), required=True)
    parser.add_argument("--date")
    parser.add_argument("--source-act")
    parser.add_argument("--source-article")
    args = parser.parse_args()

    def optional_pin(component: str) -> ArtifactPin | None:
        path = getattr(args, component)
        sha = getattr(args, f"{component}_sha256")
        if (path is None) != (sha is None):
            parser.error(f"--{component} and --{component}-sha256 must be supplied together")
        return ArtifactPin(path, sha) if path is not None and sha is not None else None

    try:
        report = research_reference(CatalogQuery(language=args.language, article=args.article, numac=args.numac,
            title=args.title, act=args.act, subdivision=args.subdivision, requested_date=args.date),
            lawcodex=ArtifactPin(args.lawcodex, args.lawcodex_sha256), registry=SourceRegistry.from_file(),
            mirrors=optional_pin("mirrors"), instruments=optional_pin("instruments"), history=optional_pin("history"),
            source_act=args.source_act, source_article=args.source_article)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Reference research failed: {type(exc).__name__}") from None


if __name__ == "__main__":
    main()
