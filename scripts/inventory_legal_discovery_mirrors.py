"""Inventory metadata of an already fetched, pinned mirror Git tree.

No clone/fetch, checkout, blob read, web request, or legal-source activation.
Tree rows alone attest a path identity and Git blob ID, not text, language,
locator, authenticity, completeness of law, or rights. Only the separate
cross-check parser can inspect a specifically authorized source file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, cast

from application.litigation.legal_discovery_crosscheck import MIRROR_PINS, Mirror

MAX_TREE_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 600_000
MAX_MANIFEST_BYTES = 192 * 1024 * 1024
_APPLICATION_ID = 0x43504D4C  # CPML, CaseProof mirror leads (not statutory corpus)
_VERSION = 1
_SHA256 = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_OID = re.compile(r"[0-9a-f]{40}\Z", re.ASCII)
_NUMAC = r"[0-9]{4}[0-9A-Z][0-9]{5}"
_HYPERED = re.compile(rf"texts/([0-9]{{4}})/([0-9A-Z]{{2}})/({_NUMAC})\.md\Z", re.ASCII)
_LEGALIZE = re.compile(rf"be/({_NUMAC})\.md\Z", re.ASCII)
_OPENJUSTICE = re.compile(
    rf"([0-9]{{4}})/(?:loi|constitution)-[0-9]{{2}}-[0-9]{{2}}-[0-9]{{4}}-fra-[a-z0-9-]+-({_NUMAC})\.md\Z",
    re.ASCII,
)
_META_SQL = """CREATE TABLE mirror_meta (
    source TEXT PRIMARY KEY, commit_sha TEXT NOT NULL, row_count INTEGER NOT NULL
) STRICT, WITHOUT ROWID"""
_LEADS_SQL = """CREATE TABLE mirror_leads (
    source TEXT NOT NULL, commit_sha TEXT NOT NULL, numac TEXT NOT NULL,
    language TEXT NOT NULL, path TEXT NOT NULL, git_blob_sha TEXT NOT NULL,
    PRIMARY KEY (numac, language, source, path)
) STRICT, WITHOUT ROWID"""
_SCHEMA = {("table", "mirror_meta", _META_SQL), ("table", "mirror_leads", _LEADS_SQL)}


@dataclass(frozen=True, slots=True)
class TreeRow:
    source: Mirror
    commit: str
    numac: str
    language: Literal["fr"]
    path: str
    git_blob_sha: str
    locator: Literal["NOT_INSPECTED"] = "NOT_INSPECTED"
    article_markers: Literal["NOT_INSPECTED"] = "NOT_INSPECTED"
    edition: Literal["NOT_ESTABLISHED"] = "NOT_ESTABLISHED"


class InventoryError(ValueError):
    """Fixed safe diagnostic; never include repository body or filesystem path."""


def _numac(source: Mirror, path: str) -> str | None:
    if source == "hypered/iterata-md":
        nested = _HYPERED.fullmatch(path)
        if nested is None or nested[3][:6] != nested[1] + nested[2]:
            return None
        return nested[3]
    if source == "legalize-dev/legalize-be":
        simple = _LEGALIZE.fullmatch(path)
        return simple[1] if simple else None
    old = _OPENJUSTICE.fullmatch(path)
    if old is None or old[2][:4] != old[1]:
        return None
    return old[2]


def parse_tree(source: Mirror, commit: str, raw: bytes) -> tuple[dict[str, object], tuple[TreeRow, ...]]:
    """Parse complete `git ls-tree -r -z` metadata, not content."""
    if MIRROR_PINS.get(source) != commit:
        raise InventoryError("unexpected_mirror_pin")
    if not raw or len(raw) > MAX_TREE_BYTES or not raw.endswith(b"\0"):
        raise InventoryError("incomplete_or_oversize_tree")
    rows: list[TreeRow] = []
    paths: set[bytes] = set()
    counters: Counter[str] = Counter()
    for entry in raw.split(b"\0")[:-1]:
        counters["tree_entries"] += 1
        if counters["tree_entries"] > MAX_ENTRIES:
            raise InventoryError("tree_entry_limit")
        header, separator, path_bytes = entry.partition(b"\t")
        fields = header.split(b" ")
        if not separator or len(fields) != 3 or not path_bytes or path_bytes in paths:
            raise InventoryError("invalid_tree_entry")
        paths.add(path_bytes)
        mode, kind, oid_bytes = fields
        try:
            oid = oid_bytes.decode("ascii")
            path = path_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            counters["unparseable_tree_entries"] += 1
            continue
        if not _OID.fullmatch(oid):
            raise InventoryError("invalid_tree_object_id")
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            counters["non_regular_entries"] += 1
            continue
        counters["regular_blobs"] += 1
        if not path.endswith(".md"):
            counters["other_regular_blobs"] += 1
            continue
        counters["markdown_blobs"] += 1
        if len(path) > 300 or not path.isascii():
            counters["unparsed_markdown_paths"] += 1
            continue
        numac = _numac(source, path)
        if numac is None:
            counters["unparsed_markdown_paths"] += 1
            continue
        rows.append(TreeRow(source, commit, numac, "fr", path, oid))
    # Byte-for-byte deterministic output independent of original directory order.
    rows.sort(key=lambda r: (r.numac, r.language, r.path, r.git_blob_sha))
    identities = Counter((r.numac, r.language) for r in rows)
    summary: dict[str, object] = {
        "source": source,
        "commit": commit,
        "coverage": "COMPLETE_GIT_TREE_METADATA_ONLY",
        **{name: counters[name] for name in (
            "tree_entries", "regular_blobs", "other_regular_blobs", "markdown_blobs",
            "non_regular_entries", "unparseable_tree_entries", "unparsed_markdown_paths",
        )},
        "fr_paths": len(rows),
        "nl_paths": 0,
        "language_basis": "DECLARED_FRENCH_MIRROR_PATH_ONLY",
        "unique_numac_language_keys": len(identities),
        "duplicate_numac_language_keys": [
            {"numac": key[0], "language": key[1], "paths": count}
            for key, count in sorted(identities.items()) if count > 1
        ],
        "locator_availability": "NOT_INSPECTED",
        "article_availability": "NOT_INSPECTED",
        "rights": "NO_RIGHTS_GRANTED_BY_INVENTORY",
        "edition": "NOT_ESTABLISHED",
    }
    return summary, tuple(rows)


def inventory(source: Mirror, repo: Path, commit: str) -> tuple[dict[str, object], tuple[TreeRow, ...]]:
    if MIRROR_PINS.get(source) != commit:
        raise InventoryError("unexpected_mirror_pin")
    # Prevent a partial clone from lazily fetching missing trees/blobs. Never
    # run repository hooks, commands embedded in source files or external URLs.
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}
    command = ["git", "-c", "protocol.allow=never", "-c", f"core.hooksPath={os.devnull}",
               "-C", str(repo), "ls-tree", "-r", "--full-tree", "-z", commit]
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        assert process.stdout is not None
        try:
            raw = process.stdout.read(MAX_TREE_BYTES + 1)
            if len(raw) > MAX_TREE_BYTES:
                process.kill()
                raise InventoryError("incomplete_or_oversize_tree")
            if process.wait(timeout=60) != 0:
                raise InventoryError("pinned_tree_unavailable_locally")
        finally:
            process.stdout.close()
            if process.poll() is None:
                process.kill()
                process.wait()
    except (OSError, subprocess.SubprocessError) as exc:
        raise InventoryError("pinned_tree_unavailable_locally") from exc
    return parse_tree(source, commit, raw)


def _validate_row(row: TreeRow) -> None:
    if (
        MIRROR_PINS.get(row.source) != row.commit or row.language != "fr"
        or not _OID.fullmatch(row.git_blob_sha) or _numac(row.source, row.path) != row.numac
        or len(row.path) > 300 or row.locator != "NOT_INSPECTED"
        or row.article_markers != "NOT_INSPECTED" or row.edition != "NOT_ESTABLISHED"
    ):
        raise InventoryError("invalid_tree_metadata_row")


def build_manifest(path: Path, scans: Mapping[Mirror, tuple[dict[str, object], tuple[TreeRow, ...]]]) -> str:
    """Persist only complete pinned tree metadata, private and independently digest-pinned."""
    if set(scans) != set(MIRROR_PINS):
        raise InventoryError("incomplete_mirror_tree_set")
    for source, (summary, rows) in scans.items():
        if (
            summary.get("coverage") != "COMPLETE_GIT_TREE_METADATA_ONLY"
            or summary.get("source") != source or summary.get("commit") != MIRROR_PINS[source]
            or summary.get("fr_paths") != len(rows) or not 1 <= len(rows) <= MAX_ENTRIES
        ):
            raise InventoryError("incomplete_mirror_tree_scan")
        for row in rows:
            _validate_row(row)
            if row.source != source:
                raise InventoryError("mirror_row_source_mismatch")
    if path.exists() or path.is_symlink():
        raise InventoryError("manifest_already_exists")
    fd, filename = tempfile.mkstemp(prefix=".mirror-leads-", suffix=".sqlite", dir=path.parent)
    os.close(fd)
    temporary = Path(filename)
    try:
        with closing(sqlite3.connect(temporary)) as db:
            db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            db.execute(f"PRAGMA user_version = {_VERSION}")
            db.execute("PRAGMA journal_mode = DELETE")
            db.execute(_META_SQL)
            db.execute(_LEADS_SQL)
            for source, (_, rows) in sorted(scans.items()):
                db.execute("INSERT INTO mirror_meta VALUES (?, ?, ?)", (source, MIRROR_PINS[source], len(rows)))
                db.executemany("INSERT INTO mirror_leads VALUES (?, ?, ?, ?, ?, ?)", (
                    (row.source, row.commit, row.numac, row.language, row.path, row.git_blob_sha)
                    for row in sorted(rows, key=lambda r: (r.numac, r.language, r.path))
                ))
            db.commit()
            db.execute("VACUUM")
        if temporary.stat().st_size > MAX_MANIFEST_BYTES:
            raise InventoryError("manifest_size_limit")
        with temporary.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        os.chmod(temporary, 0o400)
        os.link(temporary, path)  # Atomic, no overwrite of a competing manifest.
        return digest
    except (OSError, sqlite3.Error) as exc:
        raise InventoryError("manifest_build_failed") from exc
    finally:
        temporary.unlink(missing_ok=True)


def lookup_manifest(path: Path, expected_sha256: str, *, numac: str, language: str) -> dict[str, object]:
    """Exact document leads, never article leads or verified legal sources.

    The manifest must be in a protected operator directory not writable by the
    dossier-serving process; the digest pin must come from the operator. This
    function is for local CLI research only, not a public API route.
    """
    if not re.fullmatch(_NUMAC, numac) or language not in {"fr", "nl"}:
        raise InventoryError("invalid_numac_or_language")
    if not _SHA256.fullmatch(expected_sha256) or path.is_symlink() or not path.is_file():
        raise InventoryError("manifest_pin_or_file_invalid")
    info = path.stat()
    if info.st_mode & 0o222 or not 0 < info.st_size <= MAX_MANIFEST_BYTES:
        raise InventoryError("manifest_not_immutable")
    resolved = path.resolve(strict=True)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = resolved.with_name(resolved.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise InventoryError("mutable_manifest_sidecar")
    with resolved.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise InventoryError("manifest_digest_mismatch")
    try:
        with closing(sqlite3.connect(resolved.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA query_only = ON")
            schema = set(db.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
            if (
                schema != _SCHEMA or db.execute("PRAGMA application_id").fetchone() != (_APPLICATION_ID,)
                or db.execute("PRAGMA user_version").fetchone() != (_VERSION,)
            ):
                raise InventoryError("unexpected_manifest_schema")
            meta = db.execute("SELECT source, commit_sha, row_count FROM mirror_meta").fetchall()
            if {r[0]: r[1] for r in meta} != dict(MIRROR_PINS) or any(not 1 <= r[2] <= MAX_ENTRIES for r in meta):
                raise InventoryError("manifest_source_pin_mismatch")
            found = db.execute(
                "SELECT source, commit_sha, numac, language, path, git_blob_sha FROM mirror_leads "
                "WHERE numac = ? AND language = ? ORDER BY source, path", (numac, language),
            ).fetchall()
            rows = tuple(TreeRow(*r) for r in found)
            for row in rows:
                _validate_row(row)
    except (sqlite3.Error, TypeError) as exc:
        raise InventoryError("manifest_unavailable") from exc
    return {
        "status": "DOCUMENT_LEADS" if rows else "NO_DOCUMENT_LEAD",
        "reason": "pinned_tree_paths_only" if rows else (
            "french_only_mirrors" if language == "nl" else "numac_not_in_metadata_manifest"
        ),
        "numac": numac,
        "language": language,
        "manifest_sha256": expected_sha256,
        "article": "NOT_INSPECTED",
        "edition": "NOT_ESTABLISHED",
        "verified": False,
        "rights": "NO_RIGHTS_GRANTED_BY_INVENTORY",
        "leads": [asdict(row) for row in rows],
    }


def overlap_report(scans: Mapping[Mirror, tuple[dict[str, object], tuple[TreeRow, ...]]],
                   lawcodex_keys: Iterable[tuple[str, str]]) -> dict[str, object]:
    """Set overlap of exact document ID and declared language, not law content."""
    sets = {source: {(row.numac, row.language) for row in rows} for source, (_, rows) in scans.items()}
    keys: dict[str, set[tuple[str, str]]] = {name: set(values) for name, values in sets.items()}
    keys["LawCodex/be"] = set(lawcodex_keys)
    return {"counts": {name: len(values) for name, values in sorted(keys.items())}, "pairwise_exact_keys": [
        {"left": left, "right": right, "overlap": len(keys[left] & keys[right]),
         "left_only": len(keys[left] - keys[right]), "right_only": len(keys[right] - keys[left])}
        for i, left in enumerate(sorted(keys)) for right in sorted(keys)[i + 1:]
    ], "all_mirrors_unique_keys": len(set().union(*sets.values())),
        "mirror_keys_missing_from_lawcodex": len(set().union(*sets.values()) - keys["LawCodex/be"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("scan")
    scan.add_argument("--source", choices=sorted(MIRROR_PINS), required=True)
    scan.add_argument("--repo", type=Path, required=True, help="Local bare/working mirror, no network fetch")
    scan.add_argument("--commit", required=True)
    scan.add_argument("--include-rows", action="store_true", help="Print metadata rows as JSON; no file bodies")
    build = sub.add_parser("build")
    build.add_argument("--manifest", type=Path, required=True)
    build.add_argument("--repo", action="append", required=True, metavar="MIRROR=LOCAL_PATH")
    lookup = sub.add_parser("lookup")
    lookup.add_argument("--manifest", type=Path, required=True)
    lookup.add_argument("--sha256", required=True)
    lookup.add_argument("--numac", required=True)
    lookup.add_argument("--language", choices=("fr", "nl"), required=True)
    args = parser.parse_args()
    try:
        if args.action == "lookup":
            summary = lookup_manifest(args.manifest, args.sha256, numac=args.numac, language=args.language)
        elif args.action == "build":
            scans: dict[Mirror, tuple[dict[str, object], tuple[TreeRow, ...]]] = {}
            for spec in args.repo:
                name, separator, repo = spec.partition("=")
                source = cast(Mirror, name)
                if not separator or source not in MIRROR_PINS or source in scans:
                    raise InventoryError("invalid_or_duplicate_mirror_specification")
                scans[source] = inventory(source, Path(repo), MIRROR_PINS[source])
            digest = build_manifest(args.manifest, scans)
            summary = {"manifest_sha256": digest, "sources": [s for s, _ in scans.values()]}
        else:
            summary, rows = inventory(cast(Mirror, args.source), args.repo, args.commit)
            if args.include_rows:
                summary["rows"] = [asdict(row) for row in rows]
    except InventoryError as exc:
        parser.exit(2, f"mirror_inventory_error:{exc}\n")
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
