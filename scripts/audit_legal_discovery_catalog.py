"""Independent read-only reconciliation of a full LawCodex discovery artifact.

Input is a trusted operator-local catalog and its pinned build report, not a
client upload. Report only public metadata aggregates; no individual titles,
article bodies, dossier data, authority, or verification outcomes are emitted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SNAPSHOT_DATE, LAWCODEX_SOURCE

_EXPECTED = {"fr": 17_320, "nl": 17_319}
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _counts(db: sqlite3.Connection, sql: str) -> dict[str, int]:
    return {str(key): int(count) for key, count in db.execute(sql)}


def audit_catalog(path: Path, expected_digest: str, report: Mapping[str, Any]) -> dict[str, object]:
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o222:
        raise ValueError("catalog must be a read-only regular file")
    if not _DIGEST.fullmatch(expected_digest) or _hash(path) != expected_digest:
        raise ValueError("artifact digest mismatch")
    if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("mutable catalog sidecars")
    if (report.get("commit") != LAWCODEX_COMMIT or report.get("source") != LAWCODEX_SOURCE
            or report.get("snapshot_date") != LAWCODEX_SNAPSHOT_DATE or report.get("index_sha256") != expected_digest
            or report.get("snapshot_files_by_language") != _EXPECTED
            or report.get("source_authority_established") is not False
            or report.get("historical_editions_established") is not False):
        raise ValueError("build report pin or authority mismatch")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA query_only = ON")
        docs_by_lang = _counts(db, "SELECT language,count(*) FROM catalog_documents GROUP BY language")
        by_type = _counts(db, "SELECT document_type,count(*) FROM catalog_documents GROUP BY document_type")
        marker_by_lang = _counts(db, "SELECT d.language,sum(a.occurrences) FROM catalog_articles a JOIN catalog_documents d ON d.id=a.document_id GROUP BY d.language")
        marker_by_type = _counts(db, "SELECT d.document_type,sum(a.occurrences) FROM catalog_articles a JOIN catalog_documents d ON d.id=a.document_id GROUP BY d.document_type")
        marker_by_type = {kind: marker_by_type.get(kind, 0) for kind in by_type}
        count_docs = sum(docs_by_lang.values())
        unique_keys, total_markers, repeated = db.execute("SELECT count(*),coalesce(sum(occurrences),0),coalesce(sum(occurrences>1),0) FROM catalog_articles").fetchone()
        docs_with_markers = db.execute("SELECT count(DISTINCT document_id) FROM catalog_articles").fetchone()[0]
        wrong_provenance = db.execute("SELECT count(*) FROM catalog_documents WHERE source<>? OR commit_sha<>? OR snapshot_date<>?", (LAWCODEX_SOURCE, LAWCODEX_COMMIT, LAWCODEX_SNAPSHOT_DATE)).fetchone()[0]
        repealed_with_markers = db.execute("SELECT count(*) FROM catalog_articles a JOIN catalog_documents d ON d.id=a.document_id WHERE d.mirror_status='repealed'").fetchone()[0]
        cols = {row[1] for row in db.execute("PRAGMA table_info(catalog_documents)")}
        article_cols = {row[1] for row in db.execute("PRAGMA table_info(catalog_articles)")}
        expected_cols = {"id", "source", "commit_sha", "blob_sha256", "path", "numac", "eli", "language", "jurisdiction", "document_type", "signature_date", "title", "snapshot_date", "published_date", "last_amended", "act", "subdivision", "region", "mirror_status", "title_key"}
        meta = db.execute("SELECT synthetic,document_count,article_count FROM catalog_meta").fetchall()
        integrity = db.execute("PRAGMA quick_check").fetchall()
        fk = db.execute("PRAGMA foreign_key_check").fetchmany(1)
        numac_pairs = db.execute("SELECT count(*) FROM (SELECT numac FROM catalog_documents GROUP BY numac HAVING count(DISTINCT language)=2)").fetchone()[0]
        numac_count = db.execute("SELECT count(DISTINCT numac) FROM catalog_documents").fetchone()[0]
        map_counts = _counts(db, "SELECT act,count(*) FROM catalog_documents WHERE act IS NOT NULL GROUP BY act")
    scanned = sum(_EXPECTED.values())
    rejected = report.get("rejected_documents")
    if (type(rejected) is not int or rejected < 0 or count_docs + rejected != scanned
            or report.get("scanned_files") != scanned or report.get("accepted_documents") != count_docs
            or report.get("accepted_documents_by_language") != docs_by_lang
            or report.get("accepted_document_types") != by_type
            or report.get("accepted_structural_article_markers") != total_markers
            or report.get("distinct_document_article_keys") != unique_keys
            or report.get("documents_with_article_markers") != docs_with_markers
            or report.get("article_markers_by_language") != marker_by_lang
            or report.get("article_markers_by_document_type") != marker_by_type
            or meta != [(0, count_docs, total_markers)] or wrong_provenance or repealed_with_markers
            or cols != expected_cols or article_cols != {"document_id", "article", "occurrences"}
            or integrity != [("ok",)] or fk or _hash(path) != expected_digest):
        raise ValueError("catalog and full snapshot report do not reconcile")
    return {
        "status": "RECONCILED", "source_commit": LAWCODEX_COMMIT, "sha256": expected_digest,
        "file_bytes": path.stat().st_size, "scanned_files": scanned, "metadata_documents": count_docs,
        "rejected_documents": rejected, "documents_by_language": docs_by_lang, "document_types": by_type,
        "distinct_numac_identities": numac_count, "numac_present_in_both_languages": numac_pairs,
        "article_markers": total_markers, "distinct_document_article_keys": unique_keys,
        "repeated_article_keys": repeated, "documents_with_article_markers": docs_with_markers,
        "documents_without_article_markers": count_docs - docs_with_markers,
        "article_markers_by_language": marker_by_lang, "curated_code_groupings": map_counts,
        "wrong_provenance": wrong_provenance, "repealed_documents_with_markers": repealed_with_markers,
        "integrity": "ok", "source_authority_established": False, "edition_established": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--build-report", type=Path, required=True)
    args = parser.parse_args()
    try:
        with args.build_report.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("build report too large")
        report = json.loads(raw)
        if not isinstance(report, dict):
            raise ValueError("invalid build report")
        print(json.dumps(audit_catalog(args.catalog, args.sha256, report), sort_keys=True, indent=2))
    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
        raise SystemExit(f"Catalog reconciliation failed: {type(exc).__name__}") from None


if __name__ == "__main__":
    main()
