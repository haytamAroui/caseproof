"""Offline semantic controls for the official Constitutional Court metadata adapter."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from infrastructure.legal_sources import constitutional_court_metadata as court


def record(number: int = 31, year: int = 2025, lang: str = "nl") -> dict[str, object]:
    suf = {"nl": "n", "fr": "f"}[lang]
    stem = f"{year}-{number:03}"
    return {
        "nr": f"{number}/{year}",
        "fileName": stem,
        "path": f"{year}/{stem}{suf}.pdf",
        "filePath": f"/public/{suf}/{year}/{stem}{suf}.pdf",
        "ecli": f"ECLI:BE:GHCC:{year}:ARR.{number:03}",
        "judgmentDateISO": f"{year}-02-20",
        "pdfLang": lang,
        # No free text, URLs, docket IDs or personal information should pass through.
        "summary": "SYNTHETIC IGNORED TEXT",
        "description": "SYNTHETIC IGNORED PRIVATE FIELD",
        "idsRole": [123456],
    }


def lookup(
    records: object, lang: str = "nl", number: int = 31, year: int = 2025
) -> court.CourtMetadataLookup:
    return court.lookup_judgment_metadata(
        json.dumps(records).encode(), language=lang, year=year, number=number
    )


class ConstitutionalCourtMetadataTests(unittest.TestCase):
    def assert_research_only(self, output: court.CourtMetadataLookup) -> None:
        projection = output.to_dict()
        self.assertIs(projection["verified"], False)
        self.assertEqual(projection["edition"], "NOT_ESTABLISHED")
        self.assertNotIn("IGNORED", json.dumps(projection))
        self.assertNotIn("123456", json.dumps(projection))

    def test_exact_publisher_metadata_identity_and_controlled_locator(self) -> None:
        result = lookup([record(30), record(), record(32)])
        self.assert_research_only(result)
        self.assertEqual(result.status, "CANDIDATE")
        self.assertEqual(
            result.to_dict()["judgment"],
            {
                "court": "BE:GHCC",
                "ecli": "ECLI:BE:GHCC:2025:ARR.031",
                "language": "nl",
                "decision_date": "2025-02-20",
                "permalink": "https://nl.const-court.be/ARR/31/2025",
                "metadata_source": "https://nl.const-court.be/api/v2/juris/judgments?lang=nl&flat=1&year=2025",
            },
        )

    def test_old_sequential_schema_uses_civil_date_not_utc_timestamp(self) -> None:
        row = dict(
            record(7, 1985, "fr"),
            nr="7",
            judgmentDateISO="1985-12-20",
            judmentDate="1985-12-19T23:00:00.000Z",
        )
        found = lookup([row], lang="fr", number=7, year=1985)
        self.assertIsNotNone(found.judgment)
        assert found.judgment is not None
        self.assertEqual(found.judgment.decision_date, "1985-12-20")
        self.assertEqual(found.judgment.ecli, "ECLI:BE:GHCC:1985:ARR.007")
        self.assert_research_only(found)

    def test_valid_list_only_supports_scoped_absence(self) -> None:
        result = lookup([record(32)])
        self.assertEqual((result.status, result.reason_code), ("NOT_FOUND", "NOT_IN_SUPPLIED_ANNUAL_LIST"))
        self.assertIsNone(result.judgment)
        self.assert_research_only(result)

    def test_duplicate_identity_is_not_picked_by_order(self) -> None:
        for second in (record(), dict(record(), judgmentDateISO="2025-03-01")):
            with self.subTest(second=second["judgmentDateISO"]):
                result = lookup([record(), second])
                self.assertEqual(result.status, "AMBIGUOUS")
                self.assertIsNone(result.judgment)

    def test_wrong_publication_type_court_year_language_or_conflicting_number(self) -> None:
        for row in (
            dict(record(), nr="32/2025"),
            dict(record(), nr="31/2024"),
            dict(record(), ecli="ECLI:BE:CASS:2025:ARR.031"),
            dict(record(), ecli="ECLI:BE:GHCC:2025:CONC.031"),
            dict(record(), ecli="ECLI:BE:GHCC:2024:ARR.031"),
            dict(record(), ecli="ECLI:BE:GHCC:2025:ARR.００１"),
            dict(record(), pdfLang="fr"),
            dict(record(), pdfLang=None),
            {},
            {"ecli": None},
            "unexpected row",
        ):
            with self.subTest(row=row):
                result = lookup([record(), row])
                self.assertEqual(result.status, "NOT_EXAMINED")
                self.assertIsNone(result.judgment)

    def test_locator_and_date_never_follow_untrusted_row(self) -> None:
        for key, value in (
            ("fileName", "2024-031"),
            ("filePath", "https://unrelated.example.test/"),
            ("filePath", "/public/f/2025/2025-031f.pdf"),
            ("path", "2025/2025-031n.pdf?x=1"),
            ("judgmentDateISO", "2024-02-20"),
            ("judgmentDateISO", "2025-02-29"),
            ("judgmentDateISO", "2025-12-25T00:00:00Z"),
            ("judgmentDateISO", None),
            ("judgmentDateISO", "20250220"),
        ):
            with self.subTest(key=key, value=value):
                row = record()
                row[key] = value
                result = lookup([row])
                self.assertEqual(result.status, "NOT_EXAMINED")
                self.assertIsNone(result.judgment)

    def test_malformed_and_empty_snapshots_do_not_establish_absence(self) -> None:
        for payload in (
            b"",
            b"[]",
            b"{}",
            b"null",
            b"true",
            b"\xff",
            b'{"a":1,"a":2}',
            b"[NaN]",
            b"[" * 1500 + b"]" * 1500,
        ):
            with self.subTest(payload=payload[:20]):
                result = court.lookup_judgment_metadata(payload, language="nl", year=2025, number=31)
                self.assertEqual(result.status, "NOT_EXAMINED")
                self.assert_research_only(result)

    def test_duplicate_json_keys_inside_row_fail_closed(self) -> None:
        data = json.dumps([record()]).replace('"pdfLang": "nl"', '"pdfLang": "fr","pdfLang":"nl"')
        result = court.lookup_judgment_metadata(data.encode(), language="nl", year=2025, number=31)
        self.assertEqual(result.reason_code, "INVALID_SNAPSHOT_JSON")

    def test_size_limits(self) -> None:
        with patch.object(court, "MAX_PAYLOAD_BYTES", 10):
            self.assertEqual(lookup([record()]).reason_code, "INVALID_SNAPSHOT_SIZE")
        with patch.object(court, "MAX_JUDGMENTS", 1):
            self.assertEqual(lookup([record(), record(32)]).reason_code, "INVALID_ANNUAL_LIST")

    def test_unsupported_query_scope_does_not_manufacture_url(self) -> None:
        for lang, year in (
            ("de", 2025),
            ("FR", 2025),
            ("fr.example", 2025),
            ("nl", 1984),
            ("nl", 10000),
            ("nl", True),
        ):
            with self.subTest(lang=lang, year=year):
                with self.assertRaises(ValueError):
                    court.judgment_list_url(lang, year)
                self.assertEqual(lookup([record()], lang=lang, year=year).status, "NOT_EXAMINED")
        for number in (-1, 0, 1000, True):
            with self.subTest(number=number):
                self.assertEqual(lookup([record()], number=number).status, "NOT_EXAMINED")
