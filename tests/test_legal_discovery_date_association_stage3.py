"""Pure frozen-date and independent holdout checks; no catalog or external calls."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from apps.api.legal_discovery_dates import CitationSpan, Language, capture_requested_dates

_FIXTURE = Path(__file__).parent / "fixtures" / "legal_discovery_date_association.json"


class TestDiscoveryDateAssociationStage3(unittest.TestCase):
    def test_exact_frozen_and_holdout_dates(self) -> None:
        fixture = json.loads(_FIXTURE.read_bytes())
        self.assertEqual(hashlib.sha256(_FIXTURE.read_bytes()).hexdigest(),
                         "b7a67497eaf2ced5a0aac1d6961dbc4f7fc60137868eef2c7b3102e41d094282")
        self.assertEqual(len(fixture["rows"]), 81)
        self.assertEqual(sum(r["source"] == "existing_frozen_historical" for r in fixture["rows"]), 32)
        for row in fixture["rows"]:
            text = row["text"]
            citations = row.get("citations", [row])
            # Execution receives only original text, language and citation span.
            anchors = [CitationSpan(*entry["citation_span"], row["language"]) for entry in citations]
            results = capture_requested_dates(text, anchors)
            self.assertEqual(results, capture_requested_dates(text, anchors))
            self.assertEqual(len(results), len(citations))
            for i, (entry, anchor, result) in enumerate(zip(citations, anchors, results, strict=True)):
                with self.subTest(case=row["id"], citation=i):
                    expected = entry["expected_date"]
                    self.assertEqual(text[anchor.start:anchor.end], entry["citation_text"])
                    self.assertEqual(result.state, expected["status"])
                    self.assertEqual(result.reason, expected["reason"])
                    self.assertEqual(result.requested_date, expected["requested_date"])
                    self.assertEqual([[span.start, span.end] for span in result.spans], expected["date_spans"])
                    raw_expected = expected["raw_candidates"] if "raw_candidates" in expected else [expected["raw"]]
                    self.assertEqual([text[span.start:span.end] for span in result.spans], raw_expected)
                    for span in result.spans:
                        self.assertTrue(span.end > span.start)
                        self.assertNotEqual(text[span.start:span.end], "")
                        self.assertTrue(span.end <= anchor.start or span.start >= anchor.end)
                    if result.state == "ATTACHED":
                        self.assertTrue(result.rule)
                        self.assertTrue(all(span.iso_date == result.requested_date for span in result.spans))
                    else:
                        self.assertIsNone(result.requested_date)

    def test_bad_offset_and_bounded_region(self) -> None:
        with self.assertRaises(ValueError):
            capture_requested_dates("citation", [CitationSpan(-1, 4, "fr")])
        with self.assertRaises(ValueError):
            capture_requested_dates("citation", [CitationSpan(0, 100, "fr")])
        result, = capture_requested_dates("x" * 300_001, [CitationSpan(5, 6, "nl")])
        self.assertEqual(result.requested_date, None)
        self.assertEqual(result.reason, "date_scope_outside_bound")

    def test_overlap_not_guessed(self) -> None:
        text = "art. 8.5 Code civil applicable au 2 août 2024"
        results = capture_requested_dates(text, [CitationSpan(0, 8, "fr"), CitationSpan(0, 19, "fr")])
        self.assertEqual({r.reason for r in results}, {"ambiguous_date_association"})

    def test_unknown_language_and_quote_protection(self) -> None:
        text = "art. 848 C. jud. applicable au 14 février 2006"
        result, = capture_requested_dates(text, [CitationSpan(0, 16, None)])
        self.assertIsNone(result.requested_date)
        self.assertEqual(result.reason, "date_language_not_established")
        text = "« art. 848 C. jud. applicable au 14 février 2006 »"
        result, = capture_requested_dates(text, [CitationSpan(2, 18, "fr")])
        self.assertIsNone(result.requested_date)

    def test_legacy_explicit_date_variants_without_cross_paragraph_capture(self) -> None:
        examples: tuple[tuple[str, Language, str | None], ...] = (
            ("art. 8.5 Code civil, version au 20/05/2024.", "fr", "2024-05-20"),
            ("art. 8.5 Code civil, version applicable au 2024-05-20.", "fr", "2024-05-20"),
            ("art. 8.5 Burgerlijk Wetboek, versie van 20/05/2024.", "nl", "2024-05-20"),
            ("art. 8.5 Burgerlijk Wetboek\ngeldend op 20/05/2024.", "nl", None),
            ("art. 8.5 Burgerlijk Wetboek op 20/05/2024.", "nl", None),
        )
        for sentence, lang, expected in examples:
            with self.subTest(sentence=sentence):
                end = len("art. 8.5 Code civil") if lang == "fr" else len("art. 8.5 Burgerlijk Wetboek")
                capture, = capture_requested_dates(sentence, [CitationSpan(0, end, lang)])
                self.assertEqual(capture.requested_date, expected)

    def test_explicit_ranges_alternatives_and_shared_scope_never_choose_one_day(self) -> None:
        examples: tuple[tuple[str, tuple[str, ...], Language], ...] = (
            ("art. 8.5 Code civil applicable du 30 juin 2007 au 2 juillet 2007", ("art. 8.5 Code civil",), "fr"),
            ("version applicable au 30 juin 2007 ou au 2 juillet 2007 (art. 8.5 Code civil)",
             ("art. 8.5 Code civil",), "fr"),
            ("art. 8.5 Code civil applicable au 30 juin 2007, version applicable au 2 juillet 2007",
             ("art. 8.5 Code civil",), "fr"),
            ("version applicable au 30 juin 2007 (art. 8.5 Code civil et art. 6.1 Code civil).",
             ("art. 8.5 Code civil", "art. 6.1 Code civil"), "fr"),
            ("art. 8.5 Code civil, art. 6.1 Code civil et art. 2.1 Code civil applicable au 30 juin 2007",
             ("art. 8.5 Code civil", "art. 6.1 Code civil", "art. 2.1 Code civil"), "fr"),
            ("art. 8.5 Burgerlijk Wetboek gold van 30 juni 2007 tot en met 2 juli 2007",
             ("art. 8.5 Burgerlijk Wetboek",), "nl"),
            ("art. 8.5 Burgerlijk Wetboek geldend vanaf 1 juli 2026",
             ("art. 8.5 Burgerlijk Wetboek",), "nl"),
        )
        for text, citations, language in examples:
            with self.subTest(text=text):
                anchors = [CitationSpan(text.index(citation), text.index(citation) + len(citation), language)
                           for citation in citations]
                captures = capture_requested_dates(text, anchors)
                self.assertTrue(all(result.state == "UNRESOLVED" for result in captures))
                self.assertTrue(all(result.requested_date is None for result in captures))

    def test_unrelated_current_date_and_incomplete_pre_date(self) -> None:
        text = "rédaction applicable au (art. 8.5 Code civil)"
        citation = "art. 8.5 Code civil"
        begin = text.index(citation)
        capture, = capture_requested_dates(text, [CitationSpan(begin, begin + len(citation), "fr")])
        self.assertEqual(capture.reason, "missing_explicit_date")
        for text in (
            "art. 8.5 Code civil applicable au 29 février 2023",
            "art. 8.5 Code civil applicable au 2024-02-29x",
            "art. 8.5 Code civil applicable au 1/2/24",
            "art. 8.5 Code civil applicable au 2 januari 2024",
        ):
            with self.subTest(text=text):
                capture, = capture_requested_dates(text, [CitationSpan(0, len(citation), "fr")])
                self.assertEqual(capture.reason, "invalid_date")
                self.assertIsNone(capture.requested_date)

    def test_date_span_uses_original_unicode_offsets_and_strict_locale(self) -> None:
        # A decomposed month and narrow no-break spaces are recognized, but the
        # evidence still points to the exact raw characters of the Word region.
        original_date = "29\u202ffe\u0301vrier\u202f2024"
        text = f"art. 8.5 Code civil applicable au {original_date}"
        capture, = capture_requested_dates(text, [CitationSpan(0, len("art. 8.5 Code civil"), "fr")])
        self.assertEqual(capture.requested_date, "2024-02-29")
        span, = capture.spans
        self.assertEqual(text[span.start:span.end], original_date)


    def test_shared_pre_post_token_cannot_choose_between_citations(self) -> None:
        for first, middle, second, lang in (
            ("art. 8.5 Code civil", ", version applicable au 20 août 2024 (", "art. 6.1 Code civil", "fr"),
            ("art. 8.5 BW", ", versie op 20 augustus 2024 (", "art. 6.1 BW", "nl"),
        ):
            with self.subTest(lang=lang):
                text = first + middle + second + ")"
                anchors = [CitationSpan(0, len(first), lang),
                           CitationSpan(len(first + middle), len(first + middle + second), lang)]
                captures = capture_requested_dates(text, anchors)
                self.assertEqual({capture.state for capture in captures}, {"UNRESOLVED"})
                self.assertEqual({capture.reason for capture in captures}, {"ambiguous_date_association"})
                self.assertEqual({capture.requested_date for capture in captures}, {None})
                self.assertEqual(captures[0].spans, captures[1].spans)


if __name__ == "__main__":
    unittest.main()
