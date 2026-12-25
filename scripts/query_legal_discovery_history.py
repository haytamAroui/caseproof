"""Read a checksum-pinned local historical research artifact by exact source-native keys."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from infrastructure.legal_sources.discovery_lexifina import (
    LEXIFINA_PIN,
    Act,
    Event,
    HistoryImportError,
    NativeHistoryIndex,
    Provision,
    Timing,
)

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


def query_artifact(
    path: Path, *, expected_sha256: str, source_act: str, source_article: str,
    language: str, requested_date: str | None,
) -> dict[str, object]:
    with path.open("rb") as file:
        raw = file.read(MAX_ARTIFACT_BYTES + 1)
    if len(raw) > MAX_ARTIFACT_BYTES or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise HistoryImportError("research_artifact_hash_mismatch")
    # This digest is a caller-pinned integrity check over a research index,
    # never a signature, a verified source or a grant to display law text.
    try:
        document = json.loads(raw)
        if (
            document["schema"] != "caseproof-lexifina-native-history-research-v1"
            or document["research_only"] is not True
            or document["edition"] != "NOT_ESTABLISHED"
            or document["source"] != "lexifina/belgium-law"
            or document["synthetic"] is not False
            or document["pinned_commit"] != LEXIFINA_PIN
        ):
            raise HistoryImportError("unexpected_research_artifact_identity")
        matching_acts = [act for act in document["acts"] if act["source_act"] == source_act]
        matching_records = [
            record for record in document["records"]
            if (record["source_act"], record["source_article"]) == (source_act, source_article)
        ]
        if len(matching_acts) > 1 or len(matching_records) > 1:
            raise HistoryImportError("ambiguous_research_artifact_key")
        acts = {source_act: Act(**matching_acts[0])} if matching_acts else {}
        records: dict[tuple[str, str], Provision] = {}
        if matching_records:
            value = matching_records[0]
            value["events"] = [Event(**event) for event in value["events"]]
            value["unresolved"] = set(value["unresolved"])
            value["timing"] = [Timing(**timing) for timing in value["timing"]]
            records[(source_act, source_article)] = Provision(**value)
        view = NativeHistoryIndex(
            LEXIFINA_PIN, document["source"], False, document["observation_day"],
            document["paths_sha256"], document["reproduction_sha256"], document["license_sha256"],
            acts, records, {},
        )
        return view.lookup(source_act, source_article, language, requested_date)
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HistoryImportError("malformed_research_artifact") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--source-act", required=True)
    parser.add_argument("--source-article", required=True)
    parser.add_argument("--language", choices=["fr", "nl"], required=True)
    parser.add_argument("--date")
    args = parser.parse_args()
    result = query_artifact(
        args.index, expected_sha256=args.sha256, source_act=args.source_act,
        source_article=args.source_article, language=args.language, requested_date=args.date,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
