"""Research composition must not turn a corpus match into permission."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import patch

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SOURCE
from application.litigation.legal_discovery_catalog import CatalogDocument
from application.litigation.legal_discovery_history import (
    HistoricalIdentity,
    HistoricalMappingReceipt,
    HistoricalResearchResult,
    ReviewedHistoricalBinding,
)
from apps.api.legal_discovery_research_config import DiscoveryDisplayPolicy, legal_discovery_research_ports
from infrastructure.legal_sources.discovery_lexifina import LEXIFINA_PIN

_CATALOG = "a" * 64
_HISTORY = "b" * 64
_MAPPING = "c" * 64
_BLOB = "d" * 64
_EVIDENCE = "e" * 64


def _record() -> CatalogDocument:
    # Metadata-only test constructor; not a legal-source approval/release.
    return CatalogDocument(
        source=LAWCODEX_SOURCE, commit=LAWCODEX_COMMIT, blob_sha256=_BLOB,
        path="fr/constitution/1994021048-la-constitution-coordonnee.md", numac="1994021048",
        eli="https://www.ejustice.just.fgov.be/eli/constitution/1994/02/17/1994021048/justel",
        language="fr", jurisdiction="be", document_type="constitution", signature_date="1994-02-17",
        title="Synthetic metadata display policy test", snapshot_date="2026-10-15", act="belgium:constitution",
    )


def _policy_value() -> dict:
    return {"schema": "caseproof-discovery-display-policy-v1", "scope": "reviewed_metadata_display_only",
            "catalog_sha256": _CATALOG, "history_sha256": _HISTORY, "mapping_sha256": _MAPPING,
            "expires_on": "2027-01-01",
            "records": [{"numac": "1994021048", "language": "fr", "blob_sha256": _BLOB, "review_id": "test-record"}],
            "history_mappings": [{"review_id": "test-identity", "evidence_sha256": _EVIDENCE}]}


class ResearchCompositionTests(unittest.TestCase):
    def write(self, folder: str, data: dict) -> tuple[Path, str]:
        path = Path(folder) / "policy.json"
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        return path, hashlib.sha256(raw).hexdigest()

    def test_default_and_incomplete_config_are_not_a_grant(self) -> None:
        self.assertEqual(legal_discovery_research_ports({}), {})
        for env in (
            {"CASEPROOF_LEGAL_DISCOVERY_CATALOG_PATH": "/tmp/foo"},
            {"CASEPROOF_LEGAL_DISCOVERY_CATALOG_PTAH": "/tmp/foo"},
            {"CASEPROOF_LEGAL_DISCOVERY_HISTORY_SHA256": _HISTORY},
            {"CASEPROOF_LEGAL_DISCOVERY_CATALOG_PATH": "/tmp/foo", "CASEPROOF_LEGAL_DISCOVERY_CATALOG_SHA256": _CATALOG,
             "CASEPROOF_LEGAL_DISCOVERY_DISPLAY_POLICY_PATH": "/tmp/policy", "CASEPROOF_LEGAL_DISCOVERY_DISPLAY_POLICY_SHA256": _BLOB,
             "CASEPROOF_LEGAL_DISCOVERY_HISTORY_SHA256": _HISTORY},
        ):
            with self.assertRaises(ValueError):
                legal_discovery_research_ports(env)

    @patch("apps.api.legal_discovery_research_config._today", return_value=date(2026, 12, 25))
    def test_exact_record_history_scope_and_expiry(self, clock) -> None:
        with tempfile.TemporaryDirectory() as folder:
            p, pin = self.write(folder, _policy_value())
            policy = DiscoveryDisplayPolicy(p, pin, catalog_sha=_CATALOG, history_sha=_HISTORY, mapping_sha=_MAPPING)
            document = _record()
            self.assertTrue(policy.may_display_catalog(document))
            self.assertFalse(policy.may_display_catalog(replace(document, blob_sha256="f" * 64)))
            binding = ReviewedHistoricalBinding(
                HistoricalIdentity("belgium:constitution", "1994021048", None, "fr", "60"),
                _BLOB, "constitution", "art-060", "test-identity", _EVIDENCE,
            )
            result = HistoricalResearchResult(
                "NO_LEAD", "outside_reported_mirror_span", "1980-01-01",
                HistoricalMappingReceipt("test-identity", _EVIDENCE), "lexifina/belgium-law",
                LEXIFINA_PIN, "constitution", "art-060", "fr",
            )
            self.assertTrue(policy.may_display_history(binding, result))
            self.assertFalse(policy.may_display_history(replace(binding, evidence_sha256="f" * 64), result))
            clock.return_value = date(2027, 1, 2)
            self.assertFalse(policy.may_display_catalog(document))
            self.assertFalse(policy.may_display_history(binding, result))

    @patch("apps.api.legal_discovery_research_config._today", return_value=date(2026, 12, 25))
    def test_revocation_or_policy_replacement_requires_explicit_reload(self, _clock) -> None:
        with tempfile.TemporaryDirectory() as folder:
            p, pin = self.write(folder, _policy_value())
            policy = DiscoveryDisplayPolicy(p, pin, catalog_sha=_CATALOG, history_sha=_HISTORY, mapping_sha=_MAPPING)
            self.assertTrue(policy.may_display_catalog(_record()))
            p.unlink()
            self.assertFalse(policy.may_display_catalog(_record()))
            self.write(folder, _policy_value())
            self.assertFalse(policy.may_display_catalog(_record()))

    @patch("apps.api.legal_discovery_research_config._today", return_value=date(2026, 12, 25))
    def test_wrong_digest_wrong_artifact_and_duplicate_review_denied(self, _clock) -> None:
        with tempfile.TemporaryDirectory() as folder:
            p, pin = self.write(folder, _policy_value())
            with self.assertRaises(ValueError):
                DiscoveryDisplayPolicy(p, "f" * 64, catalog_sha=_CATALOG, history_sha=_HISTORY, mapping_sha=_MAPPING)
            with self.assertRaises(ValueError):
                DiscoveryDisplayPolicy(p, pin, catalog_sha="f" * 64, history_sha=_HISTORY, mapping_sha=_MAPPING)
            v = _policy_value()
            v["records"].append(v["records"][0])
            p, pin = self.write(folder, v)
            with self.assertRaises(ValueError):
                DiscoveryDisplayPolicy(p, pin, catalog_sha=_CATALOG, history_sha=_HISTORY, mapping_sha=_MAPPING)


if __name__ == "__main__":
    unittest.main()
