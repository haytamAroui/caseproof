"""Offline research guards. The source schema can never double as an approved edition."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import unittest
from pathlib import Path

from infrastructure.legal_sources.discovery_research_locators import load_research_locators
from scripts.research.inspect_fedict_catalog import inspect_titles

_ROOT = Path(__file__).resolve().parents[1]
_PROPOSAL = _ROOT / "docs/legal-sources/source-expansion/federal-research-proposals.v1.json"
_HEADER = "ID JUSTEL DOCTYPE NUMAC DOCDATE PUBDATE LANG TYPE SOURCE TITLE".split()


def _example(language: str = "nl") -> list[str]:
    # Identity from Fedict's slide, except FR form / CSV publication date supplied
    # synthetically for parser regression. Not a real rights-cleared title dump.
    kind = {"nl": "wet", "fr": "loi"}[language]
    url = f"http://www.ejustice.just.fgov.be/eli/{kind}/2017/02/09/2017029171"
    return [url, url + "/justel", "LAW", "2017029171", "2017-02-09", "2017-03-01",
            language, kind, "fixture only", "a synthetic title, not a quotation"]


def _encoded(rows: list[list[str]]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(_HEADER)
    writer.writerows(rows)
    return stream.getvalue().encode()


def _inspect(rows: list[list[str]]) -> dict[str, object]:
    data = _encoded(rows)
    return inspect_titles(data, expected_sha256=hashlib.sha256(data).hexdigest())


class FederalResearchTests(unittest.TestCase):
    def test_correct_digest_does_not_make_proposal_a_runtime_locator(self) -> None:
        with self.assertRaisesRegex(ValueError, "manifest unavailable or invalid"):
            load_research_locators(_PROPOSAL, expected_sha256=hashlib.sha256(_PROPOSAL.read_bytes()).hexdigest())

    def test_proposals_disclose_limited_scope_no_edition_or_text(self) -> None:
        p = json.loads(_PROPOSAL.read_text(encoding="utf-8"))
        self.assertIs(p["runtime"], False)
        self.assertFalse(p["granted_operations"])
        self.assertEqual(p["reviewed_editions"], 0)
        self.assertEqual({(r["related_numac"], r["language"], r["article"]) for r in p["proposals"]},
                         {(n, lang, a) for n, a in (("1994021048", "36"), ("1804032153", "1134")) for lang in ("fr", "nl")})
        for row in p["proposals"]:
            self.assertIsNone(row["article_effective_date"])
            self.assertIsNone(row["applicable_edition"])
            self.assertNotIn("text", row)
            self.assertNotIn("quote", row)

    def test_deduplicates_distinctly_and_never_promotes_a_publication_date(self) -> None:
        r = _inspect([_example(), _example("fr"), _example()])
        self.assertEqual(r["input_rows"], 3)
        self.assertEqual(r["distinct_numac"], 1)
        self.assertEqual(r["article_inventory"], "not_examined")
        self.assertEqual(r["edition"], "not_established")
        self.assertFalse(r["rights_granted"])
        self.assertEqual(r["records"], _inspect([_example("fr"), _example()])["records"])
        self.assertNotIn("a synthetic title", json.dumps(r))

    def test_rejects_mismatched_numac_language_dates_or_foreign_targets(self) -> None:
        for index, value in [(0, "https://example.com/"), (1, "https://example.com/"), (2, "CONST"),
                             (3, "2017029172"), (4, "2017-02-08"), (5, "2017-02-30"),
                             (5, "2000-01-01"), (6, "fr"), (7, "loi")]:
            with self.subTest(index=index, value=value):
                row = _example()
                row[index] = value
                with self.assertRaises(ValueError):
                    _inspect([row])

    def test_conflicting_duplicate_blocked(self) -> None:
        variant = _example()
        variant[5] = "2017-03-02"
        with self.assertRaisesRegex(ValueError, "conflicting duplicate"):
            _inspect([_example(), variant])

    def test_unpinned_empty_oversize_or_malformed_batch_rejected(self) -> None:
        rows = [[], [["untrusted"]], [_example()] * 2001]
        for batch in rows:
            with self.subTest(length=len(batch)), self.assertRaises(ValueError):
                _inspect(batch)
        raw = _encoded([_example()])
        with self.assertRaises(ValueError):
            inspect_titles(raw, expected_sha256="0" * 64)

    def test_conflicting_dates_and_missing_label_remain_unresolved(self) -> None:
        p = json.loads(_PROPOSAL.read_text(encoding="utf-8"))
        x = p["unresolved_conflicts"][0]
        self.assertEqual(x["amending_numac"], "2021201324")
        self.assertEqual({d["date"] for d in x["observed_dates"]}, {"2021-03-30", "2021-04-09"})
        self.assertIsNone(x["effective_date"])
        q = p["observed_public_metadata"][0]
        self.assertEqual(q["pinned_revision"], 2172108567)
        self.assertIsNone(q["nl_label"])
        self.assertIsNone(q["effectivity_or_edition"])

