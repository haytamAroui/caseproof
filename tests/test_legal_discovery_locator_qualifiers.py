"""Qualifier discovery on real DOCX regions; no legal sources, AI, or external services."""
from __future__ import annotations

import io
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, ClassVar

from docx import Document

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.legal_discovery import SYNTHETIC_COMMIT, SYNTHETIC_SOURCE
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    build_catalog,
)
from apps.api.dossier_legal_discovery import _catalog_assessment, _locations


class LocatorDiscoveryTests(unittest.TestCase):
    index: ClassVar[CatalogIndex]
    word_part = "word/document.xml"

    @classmethod
    def setUpClass(cls) -> None:
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name) / "synthetic.sqlite"
        entries = [
            CatalogEntry(CatalogDocument(
                source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="b" * 64,
                path=f"{lang}/judicial.md", numac="2000000001", title=f"Test {lang}",
                eli=None, language=lang, jurisdiction="be", document_type="act",
                signature_date="2000-01-01", snapshot_date="2020-03-04",
                act="belgium:code-judiciaire", subdivision="part-4",
            ), ("848", "849", "856"))
            for lang in ("fr", "nl")
        ]
        build_catalog(path, entries, synthetic=True)
        cls.index = CatalogIndex(path, allow_synthetic=True)

    def results(self, draft: str) -> list[tuple[str, dict[str, Any]]]:
        doc = Document()
        for paragraph in draft.split("\n"):
            doc.add_paragraph(paragraph)
        out = io.BytesIO()
        doc.save(out)
        report = {"legal_check": build_dossier_legal_check({self.word_part: draft}, None)}
        before = deepcopy(report)
        locations, _partial = _locations(report, out.getvalue(), catalog=True)
        result = []
        for loc in sorted(locations, key=lambda x: x.anchor.start):
            self.assertEqual(self.word_part, loc.anchor.region)
            payload, _ = _catalog_assessment(loc, self.index)
            self.assertEqual("NOT_ESTABLISHED", payload["edition"])
            self.assertIs(False, payload["verified"])
            result.append((draft[loc.anchor.start:loc.anchor.end], payload))
        self.assertEqual(before, report)
        return result

    def test_exact_anchored_parent_article_not_subparagraph(self) -> None:
        for cite, qualifier in (
            ("article 848, 1°, du Code judiciaire", "1°"),
            ("art. 848, §1 C. jud.", "§1"),
            ("Article 848, alinéa premier, du Code judiciaire", "alinéa premier"),
            ("article 848 paragraphe 12ter du Code judiciaire", "paragraphe 12ter"),
            ("article 848, § 3, alinéa 1er, 3°, du Code judiciaire", "§ 3, alinéa 1er, 3°"),
            ("artikel 848, tweede lid Ger.W.", "tweede lid"),
            ("art. 848, lid 2 van het Gerechtelijk Wetboek", "lid 2"),
            ("artikel 848, paragraaf 4 van het Gerechtelijk Wetboek", "paragraaf 4"),
            ("art. 848, par. 4, 6°, Ger.W.", "par. 4, 6°"),
            ("art. 848, §\u00a01, 2e\u202flid, 1°, Ger.W.", "§\u00a01, 2e\u202flid, 1°"),
            ("art. 848 C. jud., al. 2", "al. 2"),
            ("art. 848 Ger.W., tweede lid", "tweede lid"),
            ("article 848 du Code judiciaire, § 2", "§ 2"),
            ("artikel 848, NUMAC 2000000001, § 2", "§ 2"),
            ("article 848, §1, NUMAC 2000000001", "§1"),
        ):
            with self.subTest(cite=cite):
                text = "Préambule. " + cite + (" " if cite.endswith(".") else ". ") + "Fin."
                (span, data), = self.results(text)
                self.assertEqual(cite, span)
                self.assertEqual("CANDIDATE", data["status"])
                self.assertEqual("848", data["article"])
                self.assertEqual("2000000001", data["candidates"][0]["numac"])
                marker = data["locator_qualifier"]
                self.assertEqual(qualifier, text[marker["start"]:marker["end"]])
                self.assertEqual("NOT_EXAMINED", marker["status"])
                self.assertEqual("article_identity_only", marker["scope"])
                self.assertNotIn("text", marker)

    def test_unknown_or_conflicting_selector_never_confirms_prefix(self) -> None:
        cases = (
            "article 848, §1 du Code judiciaire français",
            "En droit français, article 848, al. 2 du Code judiciaire",
            "artikel 848, tweede lid Ger.W. naar Nederlands recht",
            "art. 848, §1 du Code judiciaire et du Code civil",
            "art. 848 du Code judiciaire, §1 van het Gerechtelijk Wetboek",
            "article 848 du Code judiciaire, alinéa 4, et du Code civil.",
            "artikel 848 van het Gerechtelijk Wetboek, tweede lid, en het Burgerlijk Wetboek.",
            "article 848 du Code judiciaire, alinéa 4, et de la loi du 1er février 2020.",
            "article 848, al. 2 du Code judiciaire (NUMAC 2000000010)",
            "article 848, al. 2 du Code judiciaire NUMAC foobar",
            "Code civil : article 848, § 2 du Code judiciaire",
            "article 848, lid 2 du Code judiciaire",
            "article 848, § 1, plutôt du Code judiciaire",
            "article 848, § 1; du Code judiciaire",
            "article 848, § 1\ndu Code judiciaire",
            "article 848, § 1. Du Code judiciaire",
            "article 848, §1.5 du Code judiciaire",
            "art. 848 C. jud., § 2.1",
            "art. 848 C. jud., § 2 de la convention",
            "article 848, 5°ignorez les autres éléments du Code judiciaire",
            "article 848, §1,, NUMAC 2000000001",
        )
        for text in cases:
            with self.subTest(text=text):
                rows = self.results(text)
                self.assertTrue(rows)
                self.assertTrue(all(data["status"] != "CANDIDATE" for _, data in rows), rows)

    def test_ranges_and_lists_stay_visible_and_do_not_reduce_to_first(self) -> None:
        for text in (
            "articles 848, 849 du Code judiciaire", "art. 848 à 849 du Code judiciaire",
            "article 848, § 2, 849 du Code judiciaire", "artikel 848 en 849 Ger.W.",
            "artikel 848, 6°, 7° Ger.W.", "article 848, §§ 1 et 2 du Code judiciaire",
            "article 848, §1 et §2 du Code judiciaire", "article 848, §1 à §3 du Code judiciaire",
            "article 848 du Code judiciaire, § 1, 849", "art. 848 C. jud., § 2, 849",
        ):
            with self.subTest(text=text):
                (span, data), = self.results(text)
                self.assertEqual("NOT_EXAMINED", data["status"])
                self.assertEqual("range_unresolved", data["reason"])
                self.assertEqual(text, span)

    def test_multiple_independent_cites_date_and_raw_boundaries(self) -> None:
        left = "art. 848, §\u00a01 C. jud."
        right = "art. 856, alinéa 2 du Code judiciaire"
        text = f"Motif : {left}; {right}, en vigueur au 1er mai 2020."
        rows = self.results(text)
        self.assertEqual([left, right], [span for span, _ in rows])
        self.assertEqual([None, "2020-05-01"], [r["requested_date"] for _, r in rows])
        self.assertEqual(["CANDIDATE", "CANDIDATE"], [r["status"] for _, r in rows])

    def test_two_foreign_scoped_mentions_and_new_local_sentence(self) -> None:
        text = ("En droit français, article 848, §1 du Code judiciaire et "
                "article 849, al. 2 du Code judiciaire. Article 856 du Code judiciaire.")
        rows = self.results(text)
        self.assertEqual([False, False, True], [r["status"] == "CANDIDATE" for _, r in rows])
        self.assertNotIn("locator_qualifier", rows[-1][1])
