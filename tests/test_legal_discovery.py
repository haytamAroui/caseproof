"""Synthetic engineering controls; no mirror text or real source proof."""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from application.litigation.legal_discovery import (
    AMBIGUOUS_CIVIL_ACT,
    CIVIL_ACT,
    JUDICIAL_ACT,
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    OLD_CIVIL_ACT,
    SYNTHETIC_COMMIT,
    SYNTHETIC_SOURCE,
    DiscoveryIndex,
    DiscoveryQuery,
    DiscoveryRecord,
    DiscoveryResult,
    build_index,
)


def sample(
    language: str = "fr", article: str = "5.12", subdivision: str | None = "book-5",
    act: str = CIVIL_ACT, numac: str = "2022A32058",
) -> DiscoveryRecord:
    kind = "loi" if language == "fr" else "wet"
    return DiscoveryRecord(
        SYNTHETIC_SOURCE, SYNTHETIC_COMMIT, hashlib.sha256(b"synthetic fixture metadata").hexdigest(),
        act, subdivision, article, language, numac,
        f"https://www.ejustice.just.fgov.be/eli/{kind}/2022/04/28/{numac}/justel",
        "2026-01-01",
    )


class DiscoveryIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "law-index.sqlite"
        self.addCleanup(self.directory.cleanup)

    def test_exact_bilingual_and_date_never_establishes_edition(self) -> None:
        fr = sample()
        nl = sample("nl")
        build_index(self.path, (fr, nl), synthetic=True)
        index = DiscoveryIndex(self.path, allow_synthetic=True)
        for record in (fr, nl):
            for requested_date in ("1999-12-31", None, "2026-10-15"):
                result = index.resolve(
                    DiscoveryQuery(record.act, record.subdivision, record.article, record.language, requested_date),
                )
                self.assertEqual(result.status, "CANDIDATE")
                self.assertIsNone(result.reason)
                self.assertEqual(result.candidates, (record,))
                self.assertEqual(result.edition, "NOT_ESTABLISHED")
                self.assertIs(result.verified, False)
                fields = asdict(result.candidates[0])
                self.assertEqual(fields["source"], SYNTHETIC_SOURCE)
                self.assertFalse({"text", "raw_text", "approved", "verified", "rights_grant", "case_id"} & set(fields))

    def test_exact_identity_and_article_with_no_language_fallback(self) -> None:
        build_index(self.path, (sample(),), synthetic=True)
        index = DiscoveryIndex(self.path, allow_synthetic=True)
        for query, reason in [
            (DiscoveryQuery(CIVIL_ACT, "book-5", "5.12", "nl"), "language_not_indexed"),
            (DiscoveryQuery(CIVIL_ACT, "book-5", "5.1", "fr"), "article_not_indexed"),
            (DiscoveryQuery(CIVIL_ACT, "book-8", "5.12", "fr"), "article_not_indexed"),
            (DiscoveryQuery(CIVIL_ACT, "book-7", "5.12", "fr"), "unsupported_subdivision"),
            (DiscoveryQuery("belgium:eu-law", None, "5.12", "fr"), "unsupported_act"),
        ]:
            result = index.resolve(query)
            self.assertEqual((result.status, result.reason, result.candidates), ("NOT_FOUND", reason, ()))

    def test_ambiguous_code_or_multiple_identities_do_not_choose_a_candidate(self) -> None:
        row = sample()
        another = sample(numac="2022A32059")
        build_index(self.path, (row, another), synthetic=True)
        index = DiscoveryIndex(self.path, allow_synthetic=True)
        q = DiscoveryQuery(CIVIL_ACT, "book-5", "5.12", "fr")
        self.assertEqual(index.resolve(q), DiscoveryResult("AMBIGUOUS", "ambiguous_identity"))
        # A mirror cannot infer old/new merely from one matching file.
        q = DiscoveryQuery(AMBIGUOUS_CIVIL_ACT, None, "5.12", "fr")
        self.assertEqual(index.resolve(q), DiscoveryResult("AMBIGUOUS", "ambiguous_act"))

    def test_subdivision_is_not_guessed_and_identical_duplicates_deduplicate(self) -> None:
        one = sample(article="870", subdivision="part-4", act=JUDICIAL_ACT, numac="1967101055")
        two = sample(article="870", subdivision="part-5", act=JUDICIAL_ACT, numac="1967101056")
        old = sample(article="1134", subdivision=None, act=OLD_CIVIL_ACT, numac="1804032153")
        build_index(self.path, (one, one, two, old), synthetic=True)
        index = DiscoveryIndex(self.path, allow_synthetic=True)
        self.assertEqual(index.resolve(DiscoveryQuery(JUDICIAL_ACT, None, "870", "fr")).reason, "ambiguous_identity")
        self.assertEqual(index.resolve(DiscoveryQuery(JUDICIAL_ACT, "part-4", "870", "fr")).candidates, (one,))
        self.assertEqual(index.resolve(DiscoveryQuery(OLD_CIVIL_ACT, None, "1134", "fr")).candidates, (old,))

    def test_unsupported_synthetic_or_mixed_metadata_fails_closed(self) -> None:
        synthetic = sample()
        mirror = replace(
            synthetic, source=LAWCODEX_SOURCE, commit=LAWCODEX_COMMIT, snapshot_date=LAWCODEX_SNAPSHOT_DATE,
        )
        with self.assertRaises(ValueError):
            build_index(self.path, (synthetic,))
        with self.assertRaises(ValueError):
            build_index(self.path, (mirror, synthetic))
        self.assertFalse(self.path.exists())
        build_index(self.path, (synthetic,), synthetic=True)
        q = DiscoveryQuery(CIVIL_ACT, None, "5.12", "fr")
        self.assertEqual(DiscoveryIndex(self.path).resolve(q).reason, "index_unavailable")

    def test_non_synthetic_metadata_shape_requires_trusted_digest(self) -> None:
        # Simulated pinned metadata exercises the non-synthetic opening path.
        # This temporary fixture is not a real mirror ingestion or source proof.
        row = replace(
            sample(), source=LAWCODEX_SOURCE, commit=LAWCODEX_COMMIT, snapshot_date=LAWCODEX_SNAPSHOT_DATE,
        )
        build_index(self.path, (row,))
        query = DiscoveryQuery(CIVIL_ACT, None, "5.12", "fr")
        self.assertEqual(DiscoveryIndex(self.path).resolve(query).reason, "index_unavailable")
        self.assertEqual(DiscoveryIndex(self.path, allow_synthetic=True).resolve(query).reason, "index_unavailable")
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        index = DiscoveryIndex(self.path, expected_sha256=digest)
        self.assertEqual(index.resolve(query).candidates, (row,))
        self.assertIs(index.resolve(query).verified, False)
        self.path.chmod(0o644)
        self.assertEqual(index.resolve(query).reason, "index_unavailable")

    def test_immutable_artifact_with_optional_digest_and_no_sidecars(self) -> None:
        build_index(self.path, (sample(),), synthetic=True)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        stat = self.path.stat()
        q = DiscoveryQuery(CIVIL_ACT, None, "5.12", "fr")
        index = DiscoveryIndex(self.path, allow_synthetic=True, expected_sha256=digest)
        for _ in range(3):
            self.assertEqual(index.resolve(q).status, "CANDIDATE")
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), digest)
        self.assertEqual(self.path.stat().st_mtime_ns, stat.st_mtime_ns)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with self.assertRaises(FileExistsError):
            build_index(self.path, (), synthetic=True)
        wrong = DiscoveryIndex(self.path, allow_synthetic=True, expected_sha256="a" * 64)
        self.assertEqual(wrong.resolve(q).reason, "index_unavailable")
        journal = self.path.with_name(self.path.name + "-journal")
        journal.touch()
        self.assertEqual(index.resolve(q).reason, "index_unavailable")

    def test_unavailable_corrupt_and_wrong_schema(self) -> None:
        q = DiscoveryQuery(CIVIL_ACT, None, "5.12", "fr")
        index = DiscoveryIndex(self.path, allow_synthetic=True)
        self.assertEqual(index.resolve(q).reason, "index_unavailable")
        self.path.write_bytes(b"not a database")
        self.assertEqual(index.resolve(q).reason, "index_unavailable")
        self.path.unlink()
        with sqlite3.connect(self.path) as con:
            con.execute("CREATE TABLE unrelated (value TEXT)")
        self.assertEqual(index.resolve(q).reason, "index_unavailable")

    def test_row_budget_is_bounded_even_for_duplicates(self) -> None:
        with patch("application.litigation.legal_discovery.MAX_INDEX_ROWS", 2):
            with self.assertRaises(ValueError):
                build_index(self.path, (sample() for _ in range(3)), synthetic=True)
        self.assertFalse(self.path.exists())

    def test_records_reject_unpinned_sources_and_mismatched_metadata(self) -> None:
        record = sample()
        for changes in [
            {"source": "hypered/iterata-md"},
            {"source": "lexifina/belgium-law"},
            {"commit": "f" * 40},
            {"article": "8.5"},
            {"subdivision": "book-8"},
            {"language": "nl"},
            {"numac": "2022A32059"},
            {"eli": record.eli + "?q=anything"},
            {"eli": record.eli.replace("https:", "http:")},
            {"eli": record.eli.replace("www.ejustice.just.fgov.be", "example.com")},
            {"eli": record.eli.replace("/04/28/", "/02/30/")},
            {"last_amended": "2022-02-31"},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(record, **changes)

    def test_queries_and_results_cannot_claim_legal_authority(self) -> None:
        with self.assertRaises(ValueError):
            DiscoveryQuery(CIVIL_ACT, None, "5.12", "fr", "2024-02-31")
        with self.assertRaises(ValueError):
            DiscoveryQuery(CIVIL_ACT, None, "5.12' OR 1=1", "fr")
        with self.assertRaises(ValueError):
            DiscoveryResult("NOT_FOUND")
        with self.assertRaises(ValueError):
            DiscoveryResult("AMBIGUOUS", "ambiguous_identity", (sample(),))
        with self.assertRaises(ValueError):
            DiscoveryResult("CANDIDATE")
