"""Offline catalog benchmark controls; the actual mirror run is an explicit CLI."""
from __future__ import annotations

import hashlib
import socket
from collections import Counter
from pathlib import Path

import pytest

from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    CatalogQuery,
    CatalogResult,
    build_catalog,
)
from scripts.run_legal_discovery_catalog_benchmark import alias_cases, file_digest, read_manifest, score


def test_catalog_gold_labels_pin_actual_metadata_only() -> None:
    data = read_manifest()
    assert data["practitioner_signoff_verified"] is False
    assert data["preflight_revision"]["provisional_metadata_only_sha256"] == (
        "a5e4727077dded643ab01df6fc324d7dc52640ac4083e6e008bae919cb9c3849"
    )
    assert Counter(c["query"]["language"] for c in data["cases"]) == {"fr": 26, "nl": 26}
    assert Counter(c["status"] for c in data["labels"]) == {"CANDIDATE": 34, "NOT_FOUND": 14, "AMBIGUOUS": 4}
    aliases = alias_cases(data)
    assert len(aliases) == 24
    assert Counter(row["query"]["language"] for row in aliases) == {"fr": 12, "nl": 12}
    assert all("numac" not in row["query"] and "title" not in row["query"] for row in aliases)
    assert {row["id"] for row in aliases} <= {row["id"] for row in data["labels"] if row["status"] == "CANDIDATE"}
    for label in data["labels"]:
        assert label["edition"] == "NOT_ESTABLISHED" and label["verified"] is False
        if label["status"] == "CANDIDATE":
            expected = label["identity"]
            assert expected["commit"] == data["lawcodex_commit"] and expected["source"] == "LawCodex/be"
            assert expected["path"].startswith(expected["language"] + "/")
            assert len(expected["blob_sha256"]) == 64 and len(expected["git_blob_oid"]) == 40
            assert len(label["article_marker_lines"]) == 1
            assert not {"text", "raw_text", "body", "verified"}.intersection(expected)
        else:
            assert label["reason"] and "identity" not in label


def test_wrong_candidate_and_false_approval_cannot_pass_scorer() -> None:
    data = read_manifest()
    c, label = data["cases"][0], data["labels"][0]
    result = CatalogResult("NOT_FOUND", "document_not_indexed", article="7bis")
    assert not score(c, label, result)["passed"]
    assert not score(c, label, result)["authority_upgrade"]
    wrong_document = CatalogDocument(
        source="synthetic:test", commit="0" * 40, blob_sha256="1" * 64,
        path="fr/fabricated.md", numac="2099999998", eli=None, language="fr",
        jurisdiction="be", document_type="code", signature_date="2020-01-01",
        title="Fictional test source", snapshot_date="2026-01-01",
    )
    wrong = CatalogResult("CANDIDATE", candidates=(wrong_document,), article="7bis")
    assert score(c, label, wrong)["wrong_candidate"]
    assert not score(c, label, wrong)["passed"]
    with pytest.raises(ValueError, match="verification"):
        CatalogResult("NOT_FOUND", "document_not_indexed", verified=True)  # type: ignore[arg-type]


def test_catalog_build_repeatability_and_corrupted_pin_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("legal-source catalog attempted external network access")

    monkeypatch.setattr(socket, "getaddrinfo", denied)
    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    paths = [tmp_path / "synthetic-a.sqlite", tmp_path / "synthetic-b.sqlite"]
    # Invented metadata-only rows, independent of the pinned-mirror labels.
    entries = [
        CatalogEntry(
            CatalogDocument(
                source="synthetic:test", commit="0" * 40,
                blob_sha256=hashlib.sha256(lang.encode()).hexdigest(),
                path=f"{lang}/synthetic.md", numac="2099999998", eli=None,
                language=lang, jurisdiction="be", document_type="code",
                signature_date="2020-01-01", title=f"Fictional test {lang}", snapshot_date="2026-01-01",
            ),
            ("D.1er", "1:1", "I.4/1", "1.1.0.0.1"),
        )
        for lang in ("fr", "nl")
    ]
    for p in paths:
        build_catalog(p, entries, synthetic=True)
    digest = file_digest(paths[0])
    assert digest == file_digest(paths[1])
    q = CatalogQuery("fr", "D.1", numac="2099999998", requested_date="2000-01-01")
    a = CatalogIndex(paths[0], expected_sha256=digest, allow_synthetic=True)
    b = CatalogIndex(paths[1], expected_sha256=digest, allow_synthetic=True)
    one, two = a.resolve(q), b.resolve(q)
    assert one == two and one.status == "CANDIDATE" and not one.verified
    assert one.edition == "NOT_ESTABLISHED"
    assert CatalogIndex(paths[0], expected_sha256=digest).resolve(q).reason == "index_unavailable"
    assert CatalogIndex(paths[0], expected_sha256="0" * 64, allow_synthetic=True).resolve(q).reason == "index_unavailable"
    # Change only a disposable synthetic catalog, not the actual mirror artifact.
    p = paths[1]
    p.chmod(0o644)
    bytes_ = p.read_bytes()
    p.write_bytes(bytes_[:-1] + bytes([bytes_[-1] ^ 1]))
    p.chmod(0o444)
    assert b.resolve(q).reason == "index_unavailable"
    assert CatalogIndex(p, expected_sha256=digest, allow_synthetic=True).resolve(q).reason == "index_unavailable"
    assert file_digest(paths[0]) == digest
