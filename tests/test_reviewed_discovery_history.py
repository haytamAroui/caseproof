"""Offline port contract only. All digest-bound test data below is invented."""
from __future__ import annotations

import hashlib
import json
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SNAPSHOT_DATE, LAWCODEX_SOURCE
from application.litigation.legal_discovery_catalog import CatalogDocument, CatalogResult
from application.litigation.legal_discovery_history import (
    HistoricalDisplayDenied,
    HistoricalIdentity,
    HistoricalResearchResult,
    HistoricalTimingNotice,
    HistoryDisplayPolicy,
    ReviewedHistoricalBinding,
)
from infrastructure.legal_sources.discovery_lexifina import LEXIFINA_PIN
from infrastructure.legal_sources.reviewed_discovery_history import (
    FIXTURE_SCOPE,
    MAPPING_SCHEMA,
    HistoricalResearchConfigurationError,
    ReviewedHistoricalResearch,
)

_SHA = "1" * 64
_ACT = "code-de-la-nationalite"
_ART = "art-005"
_PATH = _ACT + "/" + _ART + ".md"


def _event(n: str, day: str, kind: str = "text") -> dict[str, Any]:
    return dict(commit=n * 40, path=_PATH, git_blob_sha=n * 40, raw_sha256=n * 64, kind=kind,
                mirror_in_force=day, reported_publication=day, amending_act_label="test act")


def _save(path: Path, value: Any) -> str:
    raw = json.dumps(value, sort_keys=True).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


class HistoricalPort(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.doc = CatalogDocument(
            LAWCODEX_SOURCE, LAWCODEX_COMMIT, _SHA,
            "fr/codes/code-de-la-nationalite-belge/1984900065-test.md", "1984900065", None, "fr", "be",
            "loi", "1984-06-28", "test fixture", LAWCODEX_SNAPSHOT_DATE, act="belgium:code-nationalite",
        )
        self.primary = CatalogResult("CANDIDATE", candidates=(self.doc,), article="5")
        self.rec: dict[str, Any] = dict(source_act=_ACT, source_article=_ART, language="fr", numac=None,
                                        current_path=_PATH, current_kind="text", events=[
                                            _event("1", "1990-01-01"), _event("2", "2000-01-01"),
                                        ], unresolved=[], timing=[])
        self.history: dict[str, Any] = dict(
            schema="caseproof-lexifina-native-history-research-v1", source="lexifina/belgium-law",
            pinned_commit=LEXIFINA_PIN, synthetic=False, research_only=True, edition="NOT_ESTABLISHED",
            observation_day="2025-01-01", paths_sha256=_SHA, reproduction_sha256=_SHA, license_sha256=_SHA,
            acts=[dict(source_act=_ACT, root=_ACT, language="fr", reported_first="1989-01-01",
                       reported_last="2025-01-01")], records=[self.rec], summary={},
        )
        self.entry: dict[str, Any] = dict(
            identity=dict(act="belgium:code-nationalite", numac="1984900065", subdivision=None,
                          language="fr", article="5"),
            catalog_blob_sha256=_SHA, source_act=_ACT, source_article=_ART,
            review_id="test-only", evidence_sha256=_SHA,
        )
        self.manifest: dict[str, Any] = dict(schema=MAPPING_SCHEMA, scope=FIXTURE_SCOPE, catalog_sha256=_SHA,
                                             catalog_commit=LAWCODEX_COMMIT, history_commit=LEXIFINA_PIN,
                                             entries=[self.entry])

    def build(self, **override: Any) -> ReviewedHistoricalResearch:
        hp = self.directory / "history.json"
        mp = self.directory / "mapping.json"
        digest = _save(hp, self.history)
        self.manifest["history_sha256"] = digest
        mp_digest = _save(mp, self.manifest)
        options = dict(mapping_path=mp, expected_mapping_sha256=mp_digest, catalog_sha256=_SHA,
                       history_path=hp, expected_history_sha256=digest, allow_local_acceptance_fixture=True)
        return ReviewedHistoricalResearch(**{**options, **override})

    def test_exact_identity_with_review_uses_existing_selector_and_distinguishes_baseline(self) -> None:
        port = self.build()
        seen = []

        def display(binding: ReviewedHistoricalBinding, result: HistoricalResearchResult) -> bool:
            seen.append(binding.review_id)
            self.assertEqual(binding.source_article, result.source_article)
            return True

        for day, role, commit in (("1999-12-31", "first_recorded_baseline_or_initial_act", "1"),
                                  ("2000-01-01", "recorded_later_change", "2"),
                                  ("2000-01-02", "recorded_later_change", "2")):
            result = port.lookup(self.primary, day, may_display=display)
            self.assertEqual(result.status, "HISTORICAL_LEAD")
            self.assertIsNotNone(result.lead)
            assert result.lead is not None
            self.assertEqual((result.lead.date_role, result.lead.commit), (role, commit * 40))
            self.assertEqual(result.edition, "NOT_ESTABLISHED")
            self.assertIs(result.verified, False)
            self.assertIs(result.research_only, True)
            self.assertIsNone(result.numac)
            self.assertNotIn("article_text", asdict(result))
        self.assertEqual(seen, ["test-only"] * 3)

    def test_date_boundaries_and_documented_retroactivity(self) -> None:
        self.rec["timing"].append(dict(effective="1999-12-28", publication="2000-01-01", amending_act_label="test"))
        p = self.build()
        for day, why in ((None, "historical_date_required"), ("1988-12-31", "outside_reported_mirror_span"),
                         ("1990-01-00", "historical_date_required"), ("1989-12-31", "before_first_recorded_version"),
                         ("1999-12-31", "documented_retroactive_window"), ("2026-01-01", "outside_reported_mirror_span")):
            with self.subTest(day=day):
                r = p.lookup(self.primary, day, may_display=lambda *_: True)
                self.assertEqual((r.status, r.reason), ("NO_LEAD", why))
                if why == "documented_retroactive_window":
                    self.assertEqual(r.timing[0].publication, "2000-01-01")
                self.assertIsNone(r.lead)

    def test_missing_stale_linguistic_unresolved_or_unsupported_citation_abstains(self) -> None:
        p = self.build()
        def deny(*_: object) -> bool:
            self.fail("unmapped results must not disclose native data")
        for primary, why in (
            (CatalogResult("AMBIGUOUS", "ambiguous_act"), "primary_unresolved"),
            (replace(self.primary, article="5bis"), "historical_binding_missing"),
            (replace(self.primary, candidates=(replace(self.doc, blob_sha256="b" * 64),)), "historical_binding_stale"),
            (replace(self.primary, candidates=(replace(self.doc, language="nl", path=(
                "nl/wetboeken/wetboek-van-de-belgische-nationaliteit/1984900065-test.md")),)), "historical_binding_missing"),
        ):
            r = p.lookup(primary, "2000-01-02", may_display=deny)
            self.assertEqual((r.status, r.reason), ("NO_LEAD", why))
            self.assertIsNone(r.source_act)
            self.assertIsNone(r.mapping)

    def test_local_fixture_denied_by_default_and_hash_mismatches_rejected(self) -> None:
        for overrides in ({"allow_local_acceptance_fixture": False}, {"expected_mapping_sha256": "0"*64},
                          {"expected_history_sha256": "0"*64}, {"catalog_sha256": "0"*64}):
            with self.subTest(options=tuple(overrides)), self.assertRaises(HistoricalResearchConfigurationError):
                self.build(**overrides)

    def test_no_display_without_per_binding_true_even_for_abstaining_native_lookup(self) -> None:
        p = self.build()
        def raises(*_: object) -> bool:
            raise OSError("private diagnostic")
        for pred in (lambda *_: False, cast(HistoryDisplayPolicy, lambda *_: 1), raises):
            for day in ("1990-01-01", "1980-01-01"):
                with self.assertRaisesRegex(HistoricalDisplayDenied, "^historical_research_display_denied$"):
                    p.lookup(self.primary, day, may_display=pred)

    def test_duplicate_mapping_wrong_number_or_cross_article_path_rejected(self) -> None:
        self.manifest["entries"].append(dict(self.entry, review_id="different"))
        with self.assertRaises(HistoricalResearchConfigurationError):
            self.build()
        self.manifest["entries"].pop()
        self.entry["source_article"] = "art-500"
        with self.assertRaises(HistoricalResearchConfigurationError):
            self.build()
        self.entry["source_article"] = _ART
        self.rec["events"][0]["path"] = "sibling-law/art-005.md"
        with self.assertRaises(HistoricalResearchConfigurationError):
            self.build()

    def test_source_rows_never_expose_authority_or_choose_placeholder_repeal_or_deleted(self) -> None:
        for kind in ("placeholder", "repeal_marker", "deleted"):
            e = _event("2", "2000-01-01", kind)
            if kind == "deleted":
                e.update(git_blob_sha=None, raw_sha256=None)
                self.rec.update(current_path=None, current_kind=None)
            else:
                self.rec.update(current_kind=kind)
            self.rec["events"][1] = e
            p = self.build()
            r = p.lookup(self.primary, "2000-01-02", may_display=lambda *_: True)
            self.assertEqual((r.status, r.reason, r.lead), ("NO_LEAD", "mirror_"+kind, None))
        self.rec["unresolved"] = ["documented_history_gap"]
        r = self.build().lookup(self.primary, "1999-01-01", may_display=lambda *_: True)
        self.assertEqual((r.status, r.reason, r.details), ("NO_LEAD", "history_unresolved", ("documented_history_gap",)))

    def test_forged_native_pin_future_event_wrong_article_or_unbounded_diagnostics_rejected(self) -> None:
        r = self.build().lookup(self.primary, "1999-12-31", may_display=lambda *_: True)
        assert r.lead is not None
        for changes in ({"pinned_commit": "0"*40}, {"lead": replace(r.lead, mirror_in_force="2000-01-01")},
                        {"lead": replace(r.lead, path=_ACT + "/art-006.md")},
                        {"details": ("documented_history_gap",) * 1000}, {"details": ("documented_history_gap",)}):
            with self.subTest(fields=tuple(changes)), self.assertRaises(ValueError):
                replace(r, **changes)

    def test_oversize_or_empty_required_history_diagnostics_refused(self) -> None:
        self.rec["unresolved"] = ["documented_history_gap"]
        r = self.build().lookup(self.primary, "1999-12-31", may_display=lambda *_: True)
        with self.assertRaises(ValueError):
            replace(r, details=())
        self.rec["unresolved"] = []
        timing = dict(effective="1999-12-28", publication="2000-01-01", amending_act_label="test")
        self.rec["timing"] = [timing] * 65
        with self.assertRaises(HistoricalResearchConfigurationError):
            self.build()
        self.rec["timing"] = [timing]
        r = self.build().lookup(self.primary, "1999-12-31", may_display=lambda *_: True)
        self.assertEqual(r.reason, "documented_retroactive_window")
        with self.assertRaises(ValueError):
            replace(r, timing=(HistoricalTimingNotice(**timing),) * 65)

    def test_no_forged_authority_fields_in_domain_result(self) -> None:
        for fields in ({"verified": True}, {"edition": "CURRENT"}, {"research_only": False}, {"numac":"1984900065"},
                       {"source": "lexifina/belgium-law"}, {"status":"HISTORICAL_LEAD"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(HistoricalResearchResult.not_configured(), **fields)
        for article in ("5bis", "5.0", "005", "5/0"):
            with self.assertRaises(ValueError):
                HistoricalIdentity("belgium:code-nationalite", "1984900065", None, "fr", article)


if __name__ == "__main__":
    unittest.main()
