"""Build the full pinned LawCodex metadata catalog from already-local Git objects.

No clone or fetch happens here, no checkout is read, and no publisher endpoint,
model, database or reviewed corpus is touched. Authorization is internal and
operation-specific; it is not legal source authority.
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
from collections.abc import Generator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
)
from application.litigation.legal_discovery_catalog import CatalogEntry, build_catalog
from application.litigation.legal_discovery_lawcodex import LawCodexError
from application.litigation.legal_discovery_lawcodex_full import (
    MAX_SOURCE_BYTES,
    FullImportResult,
    FullLawCodexError,
    _header,
    parse_full_lawcodex_file,
)
from scripts.build_legal_discovery import (
    _git,
    check_operator_authorization,
)

EXPECTED_LANGUAGE_COUNTS = {"fr": 17_320, "nl": 17_319}
MAX_TREE_ENTRIES = 40_000
MAX_RAW_BYTES = 2 * 1024 * 1024 * 1024
MIN_FREE_OUTPUT_BYTES = 2 * 1024 * 1024 * 1024
_OBJECT_ID = re.compile(r"[0-9a-f]{40}\Z")
_MAX_REJECTION_SAMPLES = 200
_PUBLIC_META_TYPES = frozenset({
    "act", "code", "constitution", "cooperation-agreement", "decree",
    "decree-law", "ordinance", "royal-decree",
})
_PUBLIC_META_REGIONS = frozenset({
    "flandre", "wallonie", "bruxelles", "communaute-francaise", "communaute-germanophone",
})


@dataclass(frozen=True)
class FullTreeBlob:
    path: str
    object_id: str
    size: int


@dataclass
class BuildDiagnostics:
    scanned: int = 0
    accepted: int = 0
    with_articles: int = 0
    markers: int = 0
    distinct_doc_articles: int = 0
    structural_labels: Counter[str] = field(default_factory=Counter)
    unsupported_formats: Counter[str] = field(default_factory=Counter)
    observed_types: Counter[str] = field(default_factory=Counter)
    observed_types_by_language: Counter[str] = field(default_factory=Counter)
    observed_jurisdictions: Counter[str] = field(default_factory=Counter)
    observed_regions: Counter[str] = field(default_factory=Counter)
    observed_status: Counter[str] = field(default_factory=Counter)
    header_missing: Counter[str] = field(default_factory=Counter)
    accepted_language: Counter[str] = field(default_factory=Counter)
    accepted_types: Counter[str] = field(default_factory=Counter)
    accepted_regions: Counter[str] = field(default_factory=Counter)
    accepted_status: Counter[str] = field(default_factory=Counter)
    accepted_markers_language: Counter[str] = field(default_factory=Counter)
    accepted_markers_type: Counter[str] = field(default_factory=Counter)
    accepted_markers_region: Counter[str] = field(default_factory=Counter)
    accepted_missing: Counter[str] = field(default_factory=Counter)
    rejection_reasons: Counter[str] = field(default_factory=Counter)
    rejection_samples: list[dict[str, str]] = field(default_factory=list)
    manifest_sha256: str | None = None

    def observe_header(self, blob: bytes, language: str) -> None:
        # Count observed source metadata independently of eventual acceptance.
        # Unknown values are grouped, never logged verbatim.
        try:
            fields, _ = _header(blob)
        except FullLawCodexError:
            self.header_missing["unparsed_header"] += 1
            return
        kind = fields.get("type")
        doc_type = kind if kind in _PUBLIC_META_TYPES else "unknown_type"
        jur = "be" if fields.get("jurisdiction") == "be" else "unknown_jurisdiction"
        region = fields.get("region")
        region_key = region if region in _PUBLIC_META_REGIONS else ("unspecified" if not region else "unknown_region")
        status = fields.get("status")
        status_key = status if status in {"in_force", "repealed"} else "unknown_status"
        assert doc_type is not None and region_key is not None and status_key is not None
        self.observed_types[doc_type] += 1
        self.observed_types_by_language[f"{language}/{doc_type}"] += 1
        self.observed_regions[region_key] += 1
        self.observed_status[status_key] += 1
        self.observed_jurisdictions[jur] += 1
        for key in ("eli", "published", "last_amended", "region"):
            if not fields.get(key):
                self.header_missing[key] += 1

    def accept(self, result: FullImportResult) -> None:
        doc = result.entry.document
        articles = result.entry.articles
        self.accepted += 1
        self.with_articles += bool(articles)
        self.markers += len(articles)
        self.distinct_doc_articles += len(set(articles))
        self.structural_labels.update({
            "structural_labels": result.structural_labels,
            "unsupported_labels": result.unsupported_labels,
            "regional_variant_labels": result.regional_variant_labels,
            "empty_or_repealed_labels": result.empty_or_repealed_labels,
            "duplicate_active_labels": result.duplicate_active_labels,
            "out_of_book_labels": result.out_of_book_labels,
        })
        self.unsupported_formats.update(dict(result.unsupported_format_counts))
        region = doc.region or "unspecified"
        self.accepted_language[doc.language] += 1
        self.accepted_types[doc.document_type] += 1
        self.accepted_status[doc.mirror_status] += 1
        self.accepted_regions[region] += 1
        self.accepted_markers_language[doc.language] += len(articles)
        self.accepted_markers_type[doc.document_type] += len(articles)
        self.accepted_markers_region[region] += len(articles)
        self.accepted_missing.update(result.missing_fields)

    def reject(self, blob: FullTreeBlob, reason: str) -> None:
        self.rejection_reasons[reason] += 1
        if len(self.rejection_samples) < _MAX_REJECTION_SAMPLES:
            self.rejection_samples.append({"path": blob.path, "reason": reason})


def _full_tree(repo: Path, commit: str, *, enforce_complete: bool = True) -> tuple[FullTreeBlob, ...]:
    if not repo.is_dir() or not _OBJECT_ID.fullmatch(commit):
        raise FullLawCodexError("invalid_local_checkout")
    if _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip() != commit.encode():
        raise FullLawCodexError("pinned_commit_mismatch")
    tree = _git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", commit, "--", "fr", "nl")
    rows = tree.split(b"\0")
    if len(rows) - 1 > MAX_TREE_ENTRIES:
        raise FullLawCodexError("tree_entry_limit")
    blobs: list[FullTreeBlob] = []
    language_counts: Counter[str] = Counter()
    seen: set[str] = set()
    raw_bytes = 0
    for row in rows:
        if not row:
            continue
        try:
            head, raw_path = row.split(b"\t", 1)
            mode, kind, object_id, raw_size = head.decode("ascii").split()
            path = raw_path.decode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise FullLawCodexError("malformed_tree_entry") from exc
        language = path.split("/", 1)[0]
        if language not in EXPECTED_LANGUAGE_COUNTS or not path.endswith(".md"):
            continue
        if (
            mode != "100644" or kind != "blob" or not _OBJECT_ID.fullmatch(object_id)
            or path in seen
        ):
            raise FullLawCodexError("nonregular_or_duplicate_source_blob")
        try:
            length = int(raw_size)
        except ValueError as exc:
            raise FullLawCodexError("missing_local_blob_size") from exc
        if not 0 < length <= MAX_SOURCE_BYTES:
            raise FullLawCodexError("source_blob_size_limit")
        raw_bytes += length
        if raw_bytes > MAX_RAW_BYTES:
            raise FullLawCodexError("source_byte_budget")
        seen.add(path)
        language_counts[language] += 1
        blobs.append(FullTreeBlob(path, object_id, length))
    if enforce_complete and language_counts != EXPECTED_LANGUAGE_COUNTS:
        raise FullLawCodexError("pinned_snapshot_file_count_mismatch")
    return tuple(sorted(blobs, key=lambda x: x.path))


def _read_blobs(repo: Path, blobs: tuple[FullTreeBlob, ...]) -> Generator[tuple[FullTreeBlob, bytes], None, None]:
    # One cat-file subprocess, no 34,639 process launches; the source lives
    # only in local Git objects and one bounded transient blob at a time.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({
        "GIT_ALLOW_PROTOCOL": "", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    })
    try:
        process = subprocess.Popen(
            ["git", "-C", str(repo), "-c", "protocol.allow=never", "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env,
        )
    except OSError as exc:
        raise FullLawCodexError("local_git_reader_unavailable") from exc
    assert process.stdin is not None and process.stdout is not None
    try:
        for blob in blobs:
            process.stdin.write(blob.object_id.encode() + b"\n")
            process.stdin.flush()
            header = process.stdout.readline(128)
            expected = f"{blob.object_id} blob {blob.size}\n".encode()
            if header != expected:
                raise FullLawCodexError("pinned_git_blob_unavailable")
            data = process.stdout.read(blob.size)
            if len(data) != blob.size or process.stdout.read(1) != b"\n":
                raise FullLawCodexError("pinned_git_blob_length_mismatch")
            sha = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()
            if sha != blob.object_id:
                raise FullLawCodexError("pinned_git_blob_hash_mismatch")
            yield blob, data
        process.stdin.close()
        if process.wait(timeout=30) != 0:
            raise FullLawCodexError("local_git_reader_failed")
    except (OSError, subprocess.SubprocessError) as exc:
        raise FullLawCodexError("local_git_reader_failed") from exc
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdin.close()
        process.stdout.close()


def _entries(
    repo: Path,
    blobs: tuple[FullTreeBlob, ...],
    diagnostics: BuildDiagnostics,
) -> Generator[CatalogEntry, None, None]:
    manifest = hashlib.sha256()
    with closing(_read_blobs(repo, blobs)) as reader:
        for blob, data in reader:
            diagnostics.scanned += 1
            manifest.update(json.dumps(
                [blob.path, blob.object_id, blob.size, hashlib.sha256(data).hexdigest()],
                ensure_ascii=True, separators=(",", ":"),
            ).encode() + b"\n")
            diagnostics.observe_header(data, blob.path.split("/", 1)[0])
            try:
                result = parse_full_lawcodex_file(blob.path, data, synthetic=False)
            except FullLawCodexError as exc:
                diagnostics.reject(blob, str(exc))
                continue
            diagnostics.accept(result)
            yield result.entry
    if diagnostics.scanned != len(blobs) or diagnostics.accepted + sum(diagnostics.rejection_reasons.values()) != len(blobs):
        raise FullLawCodexError("incomplete_snapshot_accounting")
    if diagnostics.accepted == 0:
        raise FullLawCodexError("no_accepted_document_metadata")
    diagnostics.manifest_sha256 = manifest.hexdigest()


def build_full_snapshot(
    repo: Path, output: Path, authorization: Path, *, dry_run: bool = False,
) -> dict[str, object]:
    check_operator_authorization(authorization)
    repo = repo.resolve()
    if output.is_symlink():
        raise FullLawCodexError("fresh_separate_output_required")
    output = output.resolve()
    if output.exists() or output.is_relative_to(repo) or not output.parent.is_dir():
        raise FullLawCodexError("fresh_separate_output_required")
    if shutil.disk_usage(output.parent).free < MIN_FREE_OUTPUT_BYTES:
        raise FullLawCodexError("insufficient_output_disk")
    blobs = _full_tree(repo, LAWCODEX_COMMIT)
    diagnostics = BuildDiagnostics()
    index_sha256 = None
    with closing(_entries(repo, blobs, diagnostics)) as entries:
        if dry_run:
            for _ in entries:
                pass
        else:
            build_catalog(output, entries)
            with output.open("rb") as stream:
                index_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "source": LAWCODEX_SOURCE,
        "commit": LAWCODEX_COMMIT,
        "snapshot_date": LAWCODEX_SNAPSHOT_DATE,
        "network_used_during_build": False,
        "dry_run": dry_run,
        "index_written": not dry_run,
        "index_sha256": index_sha256,
        "index_bytes": output.stat().st_size if not dry_run else None,
        "source_manifest_sha256": diagnostics.manifest_sha256,
        "source_bytes": sum(blob.size for blob in blobs),
        "snapshot_files_by_language": EXPECTED_LANGUAGE_COUNTS,
        "scanned_files": diagnostics.scanned,
        "accepted_documents": diagnostics.accepted,
        "rejected_documents": sum(diagnostics.rejection_reasons.values()),
        "rejection_reasons": dict(diagnostics.rejection_reasons),
        "rejection_samples": diagnostics.rejection_samples,
        "rejection_samples_truncated": sum(diagnostics.rejection_reasons.values()) > len(diagnostics.rejection_samples),
        "observed_document_types": dict(diagnostics.observed_types),
        "observed_document_types_by_language": dict(diagnostics.observed_types_by_language),
        "observed_jurisdictions": dict(diagnostics.observed_jurisdictions),
        "observed_regions": dict(diagnostics.observed_regions),
        "observed_mirror_status": dict(diagnostics.observed_status),
        "observed_missing_fields": dict(diagnostics.header_missing),
        "accepted_documents_by_language": dict(diagnostics.accepted_language),
        "accepted_document_types": dict(diagnostics.accepted_types),
        "accepted_regions": dict(diagnostics.accepted_regions),
        "accepted_mirror_status": dict(diagnostics.accepted_status),
        "accepted_missing_fields": dict(diagnostics.accepted_missing),
        "documents_with_article_markers": diagnostics.with_articles,
        "documents_without_article_markers": diagnostics.accepted - diagnostics.with_articles,
        "accepted_structural_article_markers": diagnostics.markers,
        "distinct_document_article_keys": diagnostics.distinct_doc_articles,
        "article_markers_by_language": dict(diagnostics.accepted_markers_language),
        "article_markers_by_document_type": dict(diagnostics.accepted_markers_type),
        "article_markers_by_region": dict(diagnostics.accepted_markers_region),
        "structural_parse_diagnostics": dict(diagnostics.structural_labels),
        "unsupported_marker_format_counts": dict(diagnostics.unsupported_formats),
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
        result = build_full_snapshot(
            args.lawcodex_checkout, args.output, args.operator_authorization,
            dry_run=args.dry_run,
        )
    except (FullLawCodexError, LawCodexError) as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError):
        raise SystemExit("full_catalog_build_failed") from None
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
