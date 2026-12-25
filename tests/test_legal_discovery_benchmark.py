"""Offline frozen-label discovery acceptance; no lawyer or source-authority claim."""
from __future__ import annotations

import json
import socket
from collections import Counter
from pathlib import Path

import pytest

from scripts.run_legal_discovery_benchmark import read_manifest, run_benchmark


def test_discovery_manifest_frozen_balanced_and_not_authority(tmp_path: Path) -> None:
    data = read_manifest()
    assert data["practitioner_signoff_verified"] is False
    assert data["origin"] == "development_synthetic"
    assert len(data["cases"]) == len(data["labels"]) == 50
    assert Counter(row["query"]["language"] for row in data["cases"]) == {"fr": 25, "nl": 25}
    assert Counter(row["status"] for row in data["labels"]) == {
        "CANDIDATE": 28, "NOT_FOUND": 18, "AMBIGUOUS": 4,
    }
    assert {row["source"] for row in data["snapshot_records"]} == {"synthetic:test"}
    assert {row["edition"] for row in data["labels"]} == {"NOT_ESTABLISHED"}
    mutated = tmp_path / "changed.json"
    data["labels"][0]["status"] = "NOT_FOUND"
    mutated.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        read_manifest(mutated)


def test_all_50_discovery_cases_and_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("offline legal-source discovery tried to use the network")

    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    report = run_benchmark()
    assert report["model_calls"] == 0
    assert not report["release_approved"]
    assert not report["practitioner_signoff_verified"]
    assert not report["actual_repository_data_used"]
    assert report["overall"]["total"] == report["overall"]["passed"] == 50, [
        row for row in report["results"] if not row["passed"]
    ]
    for language in ("fr", "nl"):
        result = report["by_language"][language]
        assert result["total"] == result["passed"] == 25
        assert result["candidate_recall"] == {"numerator": 14, "denominator": 14}
        assert result["justified_abstentions"] == 11
        assert result["wrong_candidates"] == result["edition_upgrades"] == result["unnecessary_abstentions"] == 0
