from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    SYNTHETIC_COMMIT,
    SYNTHETIC_SOURCE,
)
from application.litigation.legal_discovery_catalog import CatalogDocument, CatalogEntry, build_catalog
from scripts.audit_legal_discovery_catalog import audit_catalog


def test_audit_rejects_writable_or_wrong_digest(tmp_path: Path) -> None:
    file = tmp_path / "not-catalog.sqlite"
    file.write_bytes(b"not a catalog")
    with pytest.raises(ValueError, match="read-only"):
        audit_catalog(file, "0" * 64, {})
    file.chmod(0o444)
    with pytest.raises(ValueError, match="digest mismatch"):
        audit_catalog(file, "0" * 64, {})


def test_audit_rejects_mismatched_report(tmp_path: Path) -> None:
    file = tmp_path / "invalid.sqlite"
    file.write_bytes(b"not a catalog")
    file.chmod(0o444)
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="report pin"):
        audit_catalog(file, digest, {})


def test_synthetic_catalog_cannot_claim_full_real_reconciliation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import audit_legal_discovery_catalog as module

    monkeypatch.setattr(module, "_EXPECTED", {"fr": 1})
    file = tmp_path / "catalog.sqlite"
    doc = CatalogDocument(source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="1" * 64,
        path="fr/lois/2024/2024000000-synthetic.md", numac="2024000000", eli=None,
        language="fr", jurisdiction="be", document_type="act", signature_date="2024-01-01",
        title="Synthetic test only", snapshot_date=LAWCODEX_SNAPSHOT_DATE)
    build_catalog(file, [CatalogEntry(doc, ("1",))], synthetic=True)
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    report = {"source": LAWCODEX_SOURCE, "commit": LAWCODEX_COMMIT, "snapshot_date": LAWCODEX_SNAPSHOT_DATE,
        "index_sha256": digest, "snapshot_files_by_language": {"fr": 1}, "scanned_files": 1,
        "accepted_documents": 1, "rejected_documents": 0, "accepted_documents_by_language": {"fr": 1},
        "accepted_document_types": {"act": 1}, "accepted_structural_article_markers": 1,
        "distinct_document_article_keys": 1, "documents_with_article_markers": 1,
        "article_markers_by_language": {"fr": 1}, "article_markers_by_document_type": {"act": 1},
        "source_authority_established": False, "historical_editions_established": False}
    with pytest.raises(ValueError, match="do not reconcile"):
        audit_catalog(file, digest, report)
