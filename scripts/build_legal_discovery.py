"""Build a standalone metadata-only discovery index from an authorized local Git tree.

No clone, fetch, deployment, publisher access or model call. No existing source
rights or reviewed-corpus state is modified. An operator must supply an independent
rights/operation authorization; the receipt is not a legal-source release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    DiscoveryRecord,
    build_index,
)
from application.litigation.legal_discovery_lawcodex import (
    DIRECTORIES,
    MAX_BLOB_BYTES,
    FileIdentity,
    LawCodexError,
    expected_identities,
    file_identity,
    parse_lawcodex_file,
)

MAX_AUTH_BYTES = 16_384
MAX_TREE_ENTRIES = 128
MAX_SELECTED_BYTES = 64 * 1024 * 1024
MAX_INDEX_RECORDS = 60_000
MIN_FREE_OUTPUT_BYTES = 128 * 1024 * 1024
OPERATIONS = frozenset({"read_pinned_local_blobs", "retain_discovery_metadata"})
_OBJECT_ID = re.compile(r"[0-9a-f]{40}\Z")


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise LawCodexError("duplicate_authorization_field")
        value[key] = item
    return value


def check_operator_authorization(path: Path, *, today: date | None = None) -> None:
    """Check narrowly scoped operator attestation, not a publisher license.

    This cannot issue authority or source rights. The operator is responsible
    for the referenced review. A receipt must not be generated from source data.
    """
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_AUTH_BYTES:
        raise LawCodexError("missing_or_oversized_authorization")
    try:
        # Bound actual bytes too, independently of the stat.
        with path.open("rb") as file:
            data = file.read(MAX_AUTH_BYTES + 1)
        if len(data) > MAX_AUTH_BYTES:
            raise LawCodexError("missing_or_oversized_authorization")
        receipt = json.loads(data, object_pairs_hook=_unique_pairs)
        if not isinstance(receipt, dict) or set(receipt) != {
            "source", "commit", "snapshot_date", "allowed_operations",
            "authorization_ref", "reviewed_on", "expires_on",
        }:
            raise LawCodexError("invalid_authorization_fields")
        ops = receipt["allowed_operations"]
        if (
            receipt["source"] != LAWCODEX_SOURCE
            or receipt["commit"] != LAWCODEX_COMMIT
            or receipt["snapshot_date"] != LAWCODEX_SNAPSHOT_DATE
            or not isinstance(ops, list)
            or any(not isinstance(op, str) for op in ops)
            or len(ops) != len(OPERATIONS)
            or set(ops) != OPERATIONS
            or not isinstance(receipt["authorization_ref"], str)
            or not receipt["authorization_ref"].strip()
            or len(receipt["authorization_ref"]) > 256
        ):
            raise LawCodexError("authorization_scope_mismatch")
        start = date.fromisoformat(receipt["reviewed_on"])
        end = date.fromisoformat(receipt["expires_on"])
        if start.isoformat() != receipt["reviewed_on"] or end.isoformat() != receipt["expires_on"]:
            raise LawCodexError("invalid_authorization_dates")
        if not start <= (today or date.today()) <= end:
            raise LawCodexError("authorization_not_current")
    except (OSError, UnicodeError, TypeError, RecursionError, KeyError) as exc:
        raise LawCodexError("malformed_authorization") from exc
    except ValueError as exc:
        if isinstance(exc, LawCodexError):
            raise
        raise LawCodexError("malformed_authorization") from exc


@dataclass(frozen=True)
class GitBlob:
    path: str
    object_id: str
    size: int


def _git(repo: Path, *args: str) -> bytes:
    # Ignore ambient repository/object/transport overrides. No optional locks,
    # object replacement, lazy fetching, filters, submodules or transports.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    })
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "-c", "protocol.allow=never", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=True,
            env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LawCodexError("pinned_git_object_unavailable") from exc
    return result.stdout


def _list_blobs(repo: Path, commit: str) -> tuple[GitBlob, ...]:
    # The only production caller uses the fixed upstream commit. A separate
    # low-level function allows unit tests to prove local synthetic Git reads.
    if not repo.is_dir() or not _OBJECT_ID.fullmatch(commit):
        raise LawCodexError("invalid_local_checkout")
    if _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip() != commit.encode():
        raise LawCodexError("pinned_git_commit_mismatch")
    tree = _git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", commit, "--", *DIRECTORIES)
    rows = tree.split(b"\0")
    if len(rows) - 1 > MAX_TREE_ENTRIES:
        raise LawCodexError("bounded_tree_limit")
    found: dict[FileIdentity, GitBlob] = {}
    total = 0
    for row in rows:
        if not row:
            continue
        try:
            head, raw_path = row.split(b"\t", 1)
            mode, kind, object_id, raw_size = head.decode("ascii").split()
            path = raw_path.decode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise LawCodexError("invalid_tree_record") from exc
        identity = file_identity(path)
        if identity is None:
            continue
        if mode not in ("100644", "100755") or kind != "blob" or not _OBJECT_ID.fullmatch(object_id):
            raise LawCodexError("nonregular_selected_tree_entry")
        try:
            size = int(raw_size)
        except ValueError as exc:
            raise LawCodexError("invalid_blob_size") from exc
        if size <= 0 or size > MAX_BLOB_BYTES:
            raise LawCodexError("source_blob_too_large")
        total += size
        if total > MAX_SELECTED_BYTES:
            raise LawCodexError("selected_source_bytes_limit")
        if identity in found:
            raise LawCodexError("duplicate_selected_document")
        found[identity] = GitBlob(path, object_id, size)
    return tuple(sorted(found.values(), key=lambda blob: blob.path))


def _read_blob(repo: Path, blob: GitBlob) -> bytes:
    content = _git(repo, "cat-file", "blob", blob.object_id)
    if len(content) != blob.size or len(content) > MAX_BLOB_BYTES:
        raise LawCodexError("source_blob_length_mismatch")
    # Verify independently against the tree's SHA-1 object identity before
    # producing a SHA-256 metadata digest. No working tree file is read.
    actual = hashlib.sha1(f"blob {len(content)}\0".encode() + content, usedforsecurity=False).hexdigest()
    if actual != blob.object_id:
        raise LawCodexError("source_blob_hash_mismatch")
    return content


def build_from_local_checkout(
    repo: Path,
    output: Path,
    authorization: Path,
    *,
    dry_run: bool = False,
) -> dict[str, object]:
    check_operator_authorization(authorization)
    repo = repo.resolve()
    if output.is_symlink():
        raise LawCodexError("fresh_separate_output_required")
    output = output.resolve()
    if output.is_relative_to(repo) or output.exists() or not output.parent.is_dir():
        raise LawCodexError("fresh_separate_output_required")
    if shutil.disk_usage(output.parent).free < MIN_FREE_OUTPUT_BYTES:
        raise LawCodexError("insufficient_output_disk")
    blobs = _list_blobs(repo, LAWCODEX_COMMIT)
    if not blobs:
        raise LawCodexError("no_selected_mirror_documents")
    records: list[DiscoveryRecord] = []
    observed: set[FileIdentity] = set()
    counts: Counter[tuple[str, str]] = Counter()
    unsupported = duplicate = empty = out_of_book = 0
    for blob in blobs:
        result = parse_lawcodex_file(blob.path, _read_blob(repo, blob), synthetic=False)
        observed.add(result.identity)
        counts[(result.identity.act, result.identity.language)] += 1
        unsupported += result.unsupported_labels
        duplicate += result.duplicate_labels
        empty += result.empty_or_repealed_labels
        out_of_book += result.out_of_book_labels
        records.extend(result.records)
        if len(records) > MAX_INDEX_RECORDS:
            raise LawCodexError("index_record_count_limit")
    if not records:
        raise LawCodexError("no_structural_article_candidates")
    missing = expected_identities() - observed
    artifact_sha256 = None
    if not dry_run:
        build_index(output, records)
        with output.open("rb") as stream:
            artifact_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "source": LAWCODEX_SOURCE,
        "commit": LAWCODEX_COMMIT,
        "snapshot_date": LAWCODEX_SNAPSHOT_DATE,
        "network_used": False,
        "dry_run": dry_run,
        "index_written": not dry_run,
        "index_sha256": artifact_sha256,
        "selected_bytes": sum(blob.size for blob in blobs),
        "file_counts": [
            {"act": act, "language": language, "count": n}
            for (act, language), n in sorted(counts.items())
        ],
        "missing_documents": [
            {
                "numac": item.numac,
                "language": item.language,
                "act": item.act,
                "subdivision": item.subdivision,
            }
            for item in sorted(missing, key=lambda x: (x.numac, x.language))
        ],
        "article_records": len(records),
        "unsupported_structural_labels": unsupported,
        "ambiguous_duplicate_labels_excluded": duplicate,
        "empty_or_repealed_labels_excluded": empty,
        "out_of_book_labels_excluded": out_of_book,
        "judicial_annex_out_of_scope": True,
        "historical_editions_established": False,
        "source_authority_established": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lawcodex-checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--operator-authorization", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        result = build_from_local_checkout(
            args.lawcodex_checkout, args.output, args.operator_authorization, dry_run=args.dry_run,
        )
    except LawCodexError as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError):
        raise SystemExit("discovery_index_build_failed") from None
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
