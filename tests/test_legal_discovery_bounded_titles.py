"""Non-oracle regressions for article-owner discovery; no external I/O or AI."""
from __future__ import annotations

import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest import TestCase

from application.litigation.legal_discovery import SYNTHETIC_COMMIT, SYNTHETIC_SOURCE
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    CatalogQuery,
    DatedTitleQuery,
    build_catalog,
)
from apps.api.dossier_legal_catalog_discovery import catalog_mentions
from apps.api.dossier_legal_discovery import _foreign_qualified


def mentions(text: str):
    return tuple(catalog_mentions(text, requested_date=lambda *_: None, foreign_qualified=_foreign_qualified))


def entry(numac: str, title: str, articles: tuple[str, ...], *, lang: str = "fr",
          date: str = "2021-08-03", path: str = "a") -> CatalogEntry:
    return CatalogEntry(CatalogDocument(
        source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="a" * 64,
        path=f"{lang}/{path}.md", numac=numac, eli=None, language=lang,
        jurisdiction="be", document_type="act", signature_date=date,
        title=title, snapshot_date="2026-10-15",
    ), articles)


class TestBoundTitles(TestCase):
    def lookup(self, citation, *entries):
        rows = mentions(citation)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].query, citation)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.sqlite"
            build_catalog(path, entries, synthetic=True)
            index = CatalogIndex(path, allow_synthetic=True)
            return index.resolve(rows[0].query)

    def test_exact_quoted_and_unquoted_title_across_unrelated_acts(self):
        title = "Loi relative aux obligations de déclaration"
        records = [entry("2021000101", title, ("7bis",)),
                   entry("2021000102", title + " fiscale", ("7bis",), path="b")]
        for suffix in ("«relative aux obligations de déclaration»", "relative aux obligations de déclaration.",
                       "‘relative aux obligations de déclaration’", ", “relative aux obligations de déclaration”"):
            with self.subTest(suffix=suffix):
                result = self.lookup("Article 7bis de la loi du 3 août 2021 " + suffix, *records)
                self.assertEqual([d.numac for d in result.candidates], ["2021000101"])
        for suffix in ("", "«relative aux obligations de déclaration individuelle»"):
            result = self.lookup("Article 7bis de la loi du 3 août 2021 " + suffix, *records)
            self.assertFalse(result.candidates)

    def test_full_and_date_free_titles_compete_before_article_check(self):
        citation = "Article 5 de la loi du 3 août 2021 «portant organisation des registres»"
        docs = [entry("2021000101", "Loi portant organisation des registres", ("5",)),
                entry("2021000102", "Loi du 3 août 2021 portant organisation des registres", ("7",), path="b")]
        result = self.lookup(citation, *docs)
        self.assertEqual((result.status, result.reason, result.candidates), ("AMBIGUOUS", "ambiguous_identity", ()))
        self.assertEqual(self.lookup(citation, docs[1]).reason, "article_not_indexed")

    def test_title_bound_to_conflicting_date_is_not_reported_as_missing(self):
        result = self.lookup("Article 7 de la loi du 3 août 2021 ‘portant création du registre’",
                             entry("2021000103", "Loi portant création du registre", ("7",), date="2021-08-05"))
        self.assertEqual((result.status, result.reason), ("NOT_FOUND", "identity_conflict"))

    def test_no_date_fallback_after_unclosed_or_conflicting_quote(self):
        for suffix in (" ‘relative aux choses", "’relative aux choses’", " «relative aux choses”",
                       " ‘relative aux choses’français", " «portant une réforme» française", " relative au A.B."):
            with self.subTest(suffix=suffix):
                self.assertFalse(any(m.query for m in mentions("Article 9 de la loi du 3 août 2021" + suffix)))

    def test_no_clipping_punctuation_within_quoted_title(self):
        result = self.lookup("article 11 de la loi du 3 août 2021 «portant réforme.»",
                             entry("2021000101", "Loi portant réforme", ("11",)))
        self.assertFalse(result.candidates)

    def test_unrelated_article_of_employment_law_and_conflicting_selectors(self):
        docs = [entry("1978070303", "Wet betreffende de arbeidsovereenkomsten.", ("22",), lang="nl", date="1978-07-03")]
        good = "artikel 22 van de Arbeidsovereenkomstenwet"
        self.assertEqual(self.lookup(good, *docs).status, "CANDIDATE")
        self.assertFalse(self.lookup(good.replace("22", "30"), *docs).candidates)
        for text in (good + " van Nederland", good + " 1950", good + " (NUMAC 1999001234)",
                     good.replace("artikel", "article"), good.replace("wet", "wetgeving"),
                     "Naar Nederlands recht, " + good):
            self.assertFalse(any(m.query for m in mentions(text)), text)

    def test_no_tax_candidate_when_only_other_instrument_has_the_article(self):
        for lang, citation in (("fr", "art. 33 du CIR 1992"), ("nl", "art. 18 WIB'92")):
            result = self.lookup(citation, entry("1992043000", "Other act", ("33", "18"), lang=lang,
                                                 date="1992-04-10"))
            self.assertEqual((result.status, result.reason), ("NOT_FOUND", "document_not_indexed"))
        self.assertFalse(any(m.query for m in mentions("article 30 du CIR 64")))

    def test_two_explicit_owners_are_not_the_first_matching_law(self):
        for citation in (
            "article 81 de la loi du 5 mai 2014 «relative à l’internement» et de la loi relative aux marchés publics.",
            "article 81 de la loi du 5 mai 2014 «relative à l’internement» et de la loi du 17 juin 2016.",
            "artikel 22 van de Arbeidsovereenkomstenwet, of van de wet inzake overheidsopdrachten.",
            "article 22 du Code judiciaire et de l’ordonnance bruxelloise du 3 août 2021.",
        ):
            self.assertFalse(any(m.query for m in mentions(citation)), citation)
        different = ("article 81 de la loi du 5 mai 2014 «relative à l’internement» et "
                     "article 3 de la loi du 17 juin 2016 «relative aux marchés publics».")
        self.assertEqual([(m.language, m.article) for m in mentions(different) if m.query],
                         [("fr", "81"), ("fr", "3")])

    def test_existing_operator_query_serialization_is_unchanged(self):
        old = CatalogQuery("nl", "17", numac="2021000101")
        self.assertEqual(set(asdict(old)), {"language", "article", "numac", "title", "jurisdiction",
                                           "document_type", "signature_date", "requested_date", "act",
                                           "subdivision", "region"})
        q, = mentions("Article 4 de la loi du 3 août 2021 «portant réforme des registres»")
        self.assertIsInstance(q.query, DatedTitleQuery)
        self.assertEqual(asdict(replace(q.query, requested_date="2022-01-01"))["dated_title_variants"],
                         ("loi portant réforme des registres",))

    def test_constrained_title_variants_cannot_be_used_as_unbound_search(self):
        for args in ({"title": "Wet"},
                     {"signature_date": "2021-08-03", "document_type": "act"},
                     {"title": "Wet", "signature_date": "2021-08-03"}):
            with self.assertRaises(ValueError):
                DatedTitleQuery("nl", "1", **args, dated_title_variants=("een wet",))


if __name__ == "__main__":
    unittest.main()
