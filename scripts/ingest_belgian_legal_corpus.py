"""Offline CLI for ingesting, freezing, verifying, and diffing Belgian legal corpus packs."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from application.litigation.belgian_corpus_pipeline import (
    AmendmentRecord,
    BelgianSourceBundle,
    compare_corpus_editions,
    ingest_belgian_sources_to_pack,
)
from application.litigation.belgian_corpus_reference import build_belgian_reference_pack
from application.litigation.corpus import CorpusError
from application.litigation.local_corpus_library import decode_corpus_pack


def _load_spec_bundles(spec_path: Path) -> tuple[list[BelgianSourceBundle], dict[str, str], dict[str, str]]:
    if spec_path.stat().st_size > 1024 * 1024:
        raise CorpusError("bounded ingest specification required")
    payload: dict[str, Any] = json.loads(spec_path.read_text(encoding="utf-8"))
    base_dir = spec_path.parent
    bundles: list[BelgianSourceBundle] = []
    for raw in payload["bundles"]:
        if type(raw.get("consolidated", False)) is not bool:
            raise CorpusError("consolidated must be a JSON boolean")
        acquired = raw.get("acquired_at")
        try:
            if not isinstance(acquired, str):
                raise ValueError
            if "T" in acquired:
                value = acquired[:-1]+"+00:00" if acquired.endswith("Z") else acquired
                if not value.endswith("+00:00") or datetime.fromisoformat(value).isoformat() != value:
                    raise ValueError
            elif date.fromisoformat(acquired).isoformat()!=acquired:
                raise ValueError
        except ValueError as exc:
            raise CorpusError("acquired_at requires canonical ISO date or UTC timestamp") from exc
        orig_path = (base_dir / raw["original_file"]).resolve()
        if not orig_path.is_relative_to(base_dir.resolve()):
            raise CorpusError(f"bundle original_file escapes spec directory: {raw['original_file']}")
        if not orig_path.is_file() or orig_path.stat().st_size > 32 * 1024 * 1024:
            raise CorpusError("missing or oversized original")
        layer_text = ""
        if raw.get("original_text_layer_file"):
            layer_path = (base_dir / raw["original_text_layer_file"]).resolve()
            if not layer_path.is_relative_to(base_dir.resolve()):
                raise CorpusError("bundle original_text_layer_file escapes spec directory")
            if not layer_path.is_file() or layer_path.stat().st_size > 32 * 1024 * 1024:
                raise CorpusError("missing or oversized text layer")
            layer_text = layer_path.read_text(encoding="utf-8")
        amendments = tuple(
            AmendmentRecord(**item) for item in (raw.get("amendment_history") or ())
        )
        bundles.append(
            BelgianSourceBundle(
                act=raw["act"],
                book=raw["book"],
                language=raw["language"],
                version=raw["version"],
                source_uri=raw["source_uri"],
                eli_uri=raw.get("eli_uri", ""),
                acquired_at=raw["acquired_at"],
                consolidated=raw.get("consolidated", False),
                original_bytes=orig_path.read_bytes(),
                effective_from=raw.get("effective_from", ""),
                effective_to=raw.get("effective_to", ""),
                amendment_history=amendments,
                source_artifact_kind=raw.get("source_artifact_kind", "official_text_capture"),
                source_notes=raw.get("source_notes", ""),
                original_text_layer=layer_text,
                parser_aliases=raw.get("parser_aliases") or {},
                article_overrides=raw.get("article_overrides") or {},
            )
        )
    return bundles, dict(payload.get("act_aliases") or {}), dict(payload.get("chosen_versions") or {})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Ingest local official captures declared in JSON spec")
    p_ingest.add_argument("--spec", type=Path, required=True)
    p_ingest.add_argument("--output", type=Path, required=True)
    p_ingest.add_argument("--library", type=Path)
    p_ingest.add_argument("--receipt", type=Path)
    p_ingest.add_argument("--allow-partial", action="store_true")

    p_ref = sub.add_parser("build-reference", help="Build bilingual offline reference pack")
    p_ref.add_argument("--output", type=Path, required=True)
    p_ref.add_argument("--library", type=Path)
    p_ref.add_argument("--receipt", type=Path)
    p_ref.add_argument("--version", default="2026-01-01")
    p_ref.add_argument("--include-wer", action="store_true")

    p_verify = sub.add_parser("verify", help="Verify pack integrity offline")
    p_verify.add_argument("pack", type=Path)
    p_verify.add_argument("--expected-sha256")

    p_diff = sub.add_parser("diff", help="Diff two frozen corpus packs")
    p_diff.add_argument("older", type=Path)
    p_diff.add_argument("newer", type=Path)

    args = parser.parse_args()
    if args.command == "ingest":
        bundles, aliases, chosen = _load_spec_bundles(args.spec)
        res = ingest_belgian_sources_to_pack(
            bundles,
            act_aliases=aliases or None,
            chosen_versions=chosen or None,
            library_dir=args.library,
            allow_partial=args.allow_partial,
        )
        args.output.write_bytes(res.pack_bytes)
        if args.receipt is not None:
            args.receipt.write_text(json.dumps(res.freeze_receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        output: object = res.freeze_receipt
    elif args.command == "build-reference":
        res = build_belgian_reference_pack(
            version=args.version,
            include_practitioner_wer=args.include_wer,
            library_dir=args.library,
        )
        args.output.write_bytes(res.pack_bytes)
        if args.receipt is not None:
            args.receipt.write_text(json.dumps(res.freeze_receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        output = res.freeze_receipt
    elif args.command == "verify":
        config = decode_corpus_pack(args.pack.read_bytes())
        if args.expected_sha256 and config.pack_sha256 != args.expected_sha256:
            raise CorpusError(
                f"pack digest mismatch: expected {args.expected_sha256}, got {config.pack_sha256}"
            )
        output = {
            "verified": True,
            "network_used": False,
            "pack_sha256": config.pack_sha256,
            "articles": len(config.records),
            "acts": sorted({r.act for r in config.records}),
            "languages": sorted({r.language for r in config.records}),
            "chosen_versions": dict(sorted(config.chosen_versions.items())),
        }
    else:
        older = decode_corpus_pack(args.older.read_bytes())
        newer = decode_corpus_pack(args.newer.read_bytes())
        output = compare_corpus_editions(older, newer)

    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
