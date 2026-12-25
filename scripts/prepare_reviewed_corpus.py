"""Prepare or inspect an unpublished, independently pinned Belgian corpus candidate (offline)."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from application.litigation.corpus import CorpusError
from application.litigation.legal_source_registry import DEFAULT_REGISTRY, RegistryError, SourceRegistry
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


def _pinned_registry(path: Path | None, expected_sha256: str | None) -> tuple[SourceRegistry, str]:
    if (path is None) != (expected_sha256 is None):
        raise CorpusError("operator registry and independent registry pin must be supplied together")
    if expected_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise CorpusError("invalid registry pin")
    selected = (path if path is not None else DEFAULT_REGISTRY).absolute()
    if selected != selected.resolve():
        raise CorpusError("registry path must not use symlinks or path aliases")
    raw = _bounded(selected, 512_000)
    actual = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and actual != expected_sha256:
        raise CorpusError("registry pin mismatch")
    try:
        # Verify and parse the same bounded bytes; never reopen a separately supplied path.
        registry = SourceRegistry.from_json(raw.decode("utf-8"))
    except (UnicodeError, RegistryError) as exc:
        raise CorpusError("invalid operator registry") from exc
    if expected_sha256 is None and any(source.allowed_operations for source in registry.sources.values()):
        raise CorpusError("operator registry with grants requires an independent pin")
    return registry, actual


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    b = commands.add_parser("prepare")
    for x in ("spec", "plan", "objects", "out"):
        b.add_argument("--" + x, type=Path, required=True)
    b.add_argument("--expected-plan-sha256", required=True)
    b.add_argument("--registry", type=Path, help="Current trusted operator registry, not a dossier file.")
    b.add_argument("--expected-registry-sha256", help="Digest from independent operator approval.")
    check = commands.add_parser("verify")
    check.add_argument("--candidate", type=Path, required=True)
    check.add_argument("--trusted-manifest-sha256", required=True)
    args = p.parse_args()
    if args.command == "prepare":
        registry, registry_sha256 = _pinned_registry(args.registry, args.expected_registry_sha256)

        def reader(digest: str) -> bytes:
            if not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise CorpusError("invalid evidence object identity")
            return _bounded(args.objects / digest, MAX_PACK_BYTES)

        bundles, _, chosen = _load_spec_bundles(args.spec)
        if chosen:
            raise CorpusError("candidate versions must be declared in the independently reviewed plan")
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
                    "registry_sha256": registry_sha256,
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
