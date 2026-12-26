"""Public identifier metadata only: no acquisition rights, legal text or live service in tests."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from infrastructure.legal_sources.cellar_discovery import (
    MAX_NOTICE_BYTES,
    cellar_notice_query,
    inspect_cellar_notice,
)

_FIX = Path(__file__).parent / "fixtures" / "cellar"
_FR = (_FIX / "brussels_ia_fr.live.json").read_bytes()
_NL = (_FIX / "brussels_ia_2015_nl.live.json").read_bytes()


def fr(p: bytes) -> dict[str, object]:
    return inspect_cellar_notice(p, celex="32012R1215", language="fr")


class CellarDiscoveryTest(unittest.TestCase):
    def test_publisher_metadata_does_not_confirm_article_or_edition(self) -> None:
        for payload, celex, lang, suffix, day, sha in (
            (
                _FR,
                "32012R1215",
                "fr",
                ".0011",
                None,
                "7f19d96d164611ad92880a588197a05b145de1a80a3f429564c99bde035c5fc5",
            ),
            (
                _NL,
                "02012R1215-20150226",
                "nl",
                ".0024",
                "2015-02-26",
                "2674b92f222845912dd3663240be67e68c9c2a285467fd076410b339fc0abafc",
            ),
        ):
            with self.subTest(celex=celex), patch("socket.socket", side_effect=AssertionError):
                self.assertEqual(hashlib.sha256(payload).hexdigest(), sha)
                answer = inspect_cellar_notice(payload, celex=celex, language=lang)
                self.assertEqual(answer["status"], "RESEARCH_ONLY")
                self.assertEqual(answer["edition"], "NOT_ESTABLISHED")
                self.assertIs(answer["verified"], False)
                self.assertIs(answer["article_verified"], False)
                self.assertEqual(answer["identifier_consolidation_date"], day)
                self.assertIsNone(answer["effective_date"])
                self.assertTrue(str(answer["expression_uri"]).endswith(suffix))
                self.assertNotIn("article_text", answer)

    def test_reject_substituted_result(self) -> None:
        for key, prop, replacement in (
            ("celex", "value", "32016R0679"),
            ("celex", "xml:lang", "fr"),
            ("celex", "datatype", "https://example.test/false"),
            ("language", "value", "http://publications.europa.eu/resource/authority/language/NLD"),
            ("language", "type", "literal"),
            ("work", "value", "http://example.test/path"),
            (
                "expression",
                "value",
                "http://publications.europa.eu/resource/cellar/00000000-0000-0000-0000-000000000000.0002",
            ),
            (
                "expression",
                "value",
                "http://publications.europa.eu/resource/cellar/387e4da5-e292-496d-a9bc-c3ebface5413.0011/not-a-language",
            ),
        ):
            with self.subTest(key=key, prop=prop), self.assertRaises(ValueError):
                doc = json.loads(_FR)
                doc["results"]["bindings"][0][key][prop] = replacement
                fr(json.dumps(doc).encode())

    def test_no_rows_and_competing_expressions_are_distinct(self) -> None:
        doc = json.loads(_FR)
        rows = doc["results"]["bindings"]
        duplicate = json.loads(json.dumps(rows[0]))
        rows.append(duplicate)
        self.assertEqual(fr(json.dumps(doc).encode())["status"], "RESEARCH_ONLY")
        rows[-1]["expression"]["value"] = rows[-1]["expression"]["value"][:-4] + "0012"
        ambiguous = fr(json.dumps(doc).encode())
        self.assertEqual(ambiguous["status"], "AMBIGUOUS")
        self.assertNotIn("work_uri", ambiguous)
        rows.clear()
        absent = fr(json.dumps(doc).encode())
        self.assertEqual(absent["status"], "NOT_FOUND")
        self.assertNotIn("work_uri", absent)
        self.assertEqual(absent["reason"], "no_binding_for_requested_expression")

    def test_never_accept_consolidation_as_original_or_wrong_language(self) -> None:
        for celex, lang, p in (
            ("32012R1215", "fr", _NL),
            ("02012R1215-20150226", "nl", _FR),
            ("32012R1215", "nl", _FR),
        ):
            with self.subTest(celex=celex, lang=lang), self.assertRaises(ValueError):
                inspect_cellar_notice(p, celex=celex, language=lang)

    def test_fixed_query_uses_only_exact_identifier_and_language(self) -> None:
        q = cellar_notice_query(celex="32012R1215", language="fr")
        self.assertIn("<http://publications.europa.eu/resource/celex/32012R1215>", q)
        self.assertIn("<http://publications.europa.eu/resource/authority/language/FRA>", q)
        self.assertTrue(q.endswith("LIMIT 3"))
        for celex, lang in (
            ("", "fr"),
            ("32012R1215", "en"),
            ("32012R1215", "FR"),
            ("32012R1215> } UNION {", "fr"),
            ("32012R1215-20150226", "nl"),
            ("02012R1215", "nl"),
            ("02012R1215-20250229", "fr"),
            ("62008CJ0243", "fr"),
            ("32012R1215R(01)", "nl"),
            ("٣٢٠١٢R١٢١٥", "nl"),
        ):
            with self.subTest(celex=celex, lang=lang), self.assertRaises(ValueError):
                cellar_notice_query(celex=celex, language=lang)

    def test_invalid_shapes_fail_closed(self) -> None:
        for raw in (
            b"",
            b"x" * (MAX_NOTICE_BYTES + 1),
            b"\xff",
            b"[]",
            b'{"a":NaN}',
            b'{"head":{},"head":{},"results":{}}',
            b'{"head":{"vars":["work","work","expression","celex","language"]},"results":{"bindings":[]}}',
        ):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                fr(raw)
        for group, key, value in (
            ("head", "link", ["https://example.test"]),
            ("results", "ordered", "yes"),
            ("results", "bindings", [{}, {}, {}, {}]),
        ):
            with self.subTest(group=group, key=key), self.assertRaises(ValueError):
                doc = json.loads(_FR)
                doc[group][key] = value
                fr(json.dumps(doc).encode())

    def test_no_model_receipt_or_unrecognised_fields_accepted(self) -> None:
        doc = json.loads(_FR)
        doc["results"]["bindings"][0]["verified"] = {"type": "literal", "value": "true"}
        with self.assertRaises(ValueError):
            fr(json.dumps(doc).encode())
