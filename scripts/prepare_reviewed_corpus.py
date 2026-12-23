"""Prepare or inspect an unpublished, independently pinned Belgian corpus candidate (offline)."""

from __future__ import annotations

import argparse
import importlib
import json
import re
from pathlib import Path

from application.litigation.corpus import CorpusError
from application.litigation.local_corpus_library import MAX_PACK_BYTES
from application.litigation.reviewed_corpus_pack import (
    ReviewedCandidate,
    build_reviewed_candidate,
    reopen_reviewed_candidate,
)
from scripts.ingest_belgian_legal_corpus import _load_spec_bundles


def _bounded(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise CorpusError("invalid bounded file")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise CorpusError("file size changed")
    return data


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    b = commands.add_parser("prepare")
    for x in ("spec", "plan", "objects", "out"):
        b.add_argument("--" + x, type=Path, required=True)
    b.add_argument("--expected-plan-sha256", required=True)
    check = commands.add_parser("verify")
    check.add_argument("--candidate", type=Path, required=True)
    check.add_argument("--trusted-manifest-sha256", required=True)
    args = p.parse_args()
    if args.command == "prepare":

        def reader(digest: str) -> bytes:
            if not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise CorpusError("invalid evidence object identity")
            return _bounded(args.objects / digest, MAX_PACK_BYTES)

        bundles, _, chosen = _load_spec_bundles(args.spec)
        if chosen:
            raise CorpusError("candidate versions must be declared in the independently reviewed plan")
        # #298 supplies the domain registry. No user-supplied URL or permission map.
        registry = importlib.import_module(
            "application.litigation.legal_source_registry"
        ).SourceRegistry.from_file()
        item = build_reviewed_candidate(
            bundles,
            plan_bytes=_bounded(args.plan, 1024 * 1024),
            expected_plan_sha256=args.expected_plan_sha256,
            read_evidence=reader,
            resolve_resource=registry.require,
        )
        # Exclusive destination; never overwrite a pack or activate it for a matter.
        args.out.mkdir(mode=0o700, parents=False, exist_ok=False)
        (args.out / "candidate.pack").write_bytes(item.pack_bytes)
        (args.out / "manifest.json").write_bytes(item.manifest_bytes)
        print(
            json.dumps(
                {
                    "state": "unpublished_candidate",
                    "manifest_sha256": item.manifest_sha256,
                    "published": False,
                }
            )
        )
    else:
        candidate = ReviewedCandidate(
            _bounded(args.candidate / "candidate.pack", MAX_PACK_BYTES),
            _bounded(args.candidate / "manifest.json", 16 * 1024 * 1024),
        )
        manifest = reopen_reviewed_candidate(candidate, trusted_manifest_sha256=args.trusted_manifest_sha256)
        print(json.dumps({"state": manifest["state"], "coverage": manifest["coverage"], "published": False}))


if __name__ == "__main__":
    main()
