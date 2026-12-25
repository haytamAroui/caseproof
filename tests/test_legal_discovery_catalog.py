"""Synthetic engineering checks for metadata-only full-catalog discovery."""
from __future__ import annotations

import hashlib
import sqlite3
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    SYNTHETIC_COMMIT,
    SYNTHETIC_SOURCE,
)
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    CatalogQuery,
    CatalogResult,
    build_catalog,
    normalize_article_identifier,
)


def sample(
    language: str = "fr", *, numac: str = "2022012345", title: str = "Loi fictive",
    path_suffix: str = "a", document_type: str = "act", act: str | None = None,
    subdivision: str | None = None, region: str | None = None,
) -> CatalogDocument:
    kind = {"act": ("loi", "wet"), "decree": ("decret", "decreet"), "code": ("loi", "wet")}[document_type]
    return CatalogDocument(
        source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="1" * 64,
        path=f"{language}/{numac.lower()}-{path_suffix}.md", numac=numac, language=language,
        eli=f"https://www.ejustice.just.fgov.be/eli/{kind[language == 'nl']}/2022/01/01/{numac}/justel",
        jurisdiction="be", document_type=document_type, signature_date="2022-01-01",
        title=title, snapshot_date="2026-10-15", act=act, subdivision=subdivision, region=region,
    )


class CatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.path = Path(directory.name) / "catalog.sqlite"
        self.addCleanup(directory.cleanup)

    def build(self, *entries: CatalogEntry) -> CatalogIndex:
        build_catalog(self.path, entries, synthetic=True)
        return CatalogIndex(self.path, allow_synthetic=True)

    def test_exact_identity_language_and_normalized_structural_forms(self) -> None:
        fr = sample()
        nl = sample("nl", title="Fictieve wet")
        labels = (
            "I.1", "I.4/1", "1:1", "D.1er", "1.1.0.0.1", "4/1", "1er", "1bis/1", "enig",
            "32undecies", "135duodecies", "32quaterdecies", "387terdecies",
        )
        index = self.build(CatalogEntry(fr, labels), CatalogEntry(nl, labels))
        for doc in (fr, nl):
            for raw in labels:
                result = index.resolve(CatalogQuery(doc.language, raw, numac=doc.numac.lower()))
                self.assertEqual(result.status, "CANDIDATE")
                self.assertEqual(result.candidates, (doc,))
                self.assertEqual(result.article, normalize_article_identifier(raw))
                self.assertIs(result.verified, False)
                self.assertEqual(result.edition, "NOT_ESTABLISHED")

    def test_title_exactness_and_article_cannot_disambiguate_title(self) -> None:
        fr = sample(title="Loi   fictive")
        other = sample(numac="2022012346", title="LOI fictive")
        index = self.build(CatalogEntry(fr, ("1",)), CatalogEntry(other, ("2",)))
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", title="loi fictive")).reason, "ambiguous_identity")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", title="loi fictiv")).reason, "document_not_indexed")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac=fr.numac, title="LOI fictive")).candidates, (fr,))

    def test_dated_type_region_not_guessed_by_article(self) -> None:
        one = sample(document_type="decree", region="wallonie")
        other = sample(numac="2022012346", document_type="decree", region="bruxelles")
        index = self.build(CatalogEntry(one, ("1",)), CatalogEntry(other, ("2",)))
        query = CatalogQuery("fr", "1", document_type="decree", signature_date="2022-01-01")
        self.assertEqual(index.resolve(query).reason, "ambiguous_identity")
        self.assertEqual(index.resolve(replace(query, region="wallonie")).candidates, (one,))
        self.assertEqual(index.resolve(replace(query, region="bruxelles")).reason, "article_not_indexed")
        self.assertEqual(index.resolve(replace(query, requested_date="1900-01-01")).reason, "ambiguous_identity")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", document_type="decree")).reason, "missing_identity")

    def test_explicit_identity_conflict_language_and_foreign_jurisdiction(self) -> None:
        fr = sample()
        index = self.build(CatalogEntry(fr, ("1",)))
        self.assertEqual(index.resolve(CatalogQuery("nl", "1", numac=fr.numac)).reason, "language_not_indexed")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac=fr.numac, title="Other")).reason, "identity_conflict")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac="2022099999")).reason, "document_not_indexed")
        self.assertEqual(index.resolve(CatalogQuery("fr", "2", numac=fr.numac)).reason, "article_not_indexed")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac=fr.numac, jurisdiction="fr")).reason,
                         "unsupported_jurisdiction")
        for act in ("belgium:civil-code-unspecified", "belgium:code-penal-unspecified"):
            self.assertEqual(index.resolve(CatalogQuery("fr", "1", act=act)).reason, "ambiguous_act")

    def test_repeated_markers_and_duplicate_identity_paths_abstain(self) -> None:
        first = sample()
        other = sample(path_suffix="b")
        repeated = sample(numac="2022012346")
        index = self.build(
            CatalogEntry(first, ("1",)), CatalogEntry(other, ("2",)), CatalogEntry(repeated, ("1er", "1")),
        )
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac=first.numac)).reason, "ambiguous_identity")
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac=repeated.numac)).reason, "ambiguous_identity")

    def test_narrowed_type_title_or_date_cannot_override_duplicate_identity(self) -> None:
        first = sample(document_type="act")
        other = replace(first, path="fr/2022012345-competing.md", document_type="decree-law", title="Different")
        index = self.build(CatalogEntry(first, ("1",)), CatalogEntry(other, ("2",)))
        # Every selector could narrow one path, but the competing same-language
        # mirror NUMAC remains an identity conflict regardless of article body.
        for query in (
            CatalogQuery("fr", "1", numac=first.numac, document_type="act"),
            CatalogQuery("fr", "1", title=first.title),
            CatalogQuery("fr", "1", signature_date=first.signature_date, document_type="act"),
        ):
            self.assertEqual(index.resolve(query).reason, "ambiguous_identity")

    def test_only_curated_act_parts_can_locate_by_unique_structural_article(self) -> None:
        one = sample(act="belgium:code-judiciaire", subdivision="part-1", document_type="code")
        two = sample(numac="2022012346", act=one.act, subdivision="part-4", document_type="code")
        x = sample(numac="2022012347", act="belgium:generic-act")
        y = sample(numac="2022012348", act=x.act)
        a = sample(numac="2022012349", act="belgium:code-instruction-criminelle", subdivision="book-1")
        b = sample(numac="2022012350", act=a.act, subdivision="book-2-title-1")
        index = self.build(CatalogEntry(one, ("1",)), CatalogEntry(two, ("870",)),
                           CatalogEntry(x, ("1",)), CatalogEntry(y, ("2",)),
                           CatalogEntry(a, ("3",)), CatalogEntry(b, ("4",)))
        self.assertEqual(index.resolve(CatalogQuery("fr", "4", act=a.act)).candidates, (b,))
        self.assertEqual(index.resolve(CatalogQuery("fr", "870", act=one.act)).candidates, (two,))
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", act=x.act)).reason, "ambiguous_identity")

    def test_no_article_text_or_edition_and_no_repealed_marker(self) -> None:
        doc = replace(sample(), eli=None)
        repealed = replace(sample(numac="2022012346"), mirror_status="repealed")
        with self.assertRaises(ValueError):
            CatalogEntry(repealed, ("1",))
        index = self.build(CatalogEntry(doc, ("1",)), CatalogEntry(repealed, ()))
        self.assertEqual(index.resolve(CatalogQuery("fr", "1", numac=repealed.numac)).reason, "article_not_indexed")
        result = index.resolve(CatalogQuery("fr", "1", numac=doc.numac, requested_date="1900-01-01"))
        self.assertEqual(result.candidates[0].eli, None)
        self.assertEqual(result.edition, "NOT_ESTABLISHED")
        self.assertIs(result.verified, False)
        self.assertFalse({"text", "raw_text", "approved", "rights_grant", "case_id"}.intersection(asdict(doc)))

    def test_requested_legal_date_never_selects_an_edition(self) -> None:
        doc = sample()
        index = self.build(CatalogEntry(doc, ("1",)))
        base = CatalogQuery("fr", "1", numac=doc.numac)
        expected = index.resolve(base)
        for day in ("1800-01-01", "2022-01-01", "2099-12-31"):
            self.assertEqual(index.resolve(replace(base, requested_date=day)), expected)
        self.assertEqual(expected.edition, "NOT_ESTABLISHED")
        self.assertIs(expected.verified, False)

    def test_even_pinned_malformed_metadata_cannot_return_a_candidate(self) -> None:
        doc = sample()
        self.build(CatalogEntry(doc, ("1",)))
        self.path.chmod(0o644)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE catalog_documents SET eli='https://evil.invalid/not-law'")
        self.path.chmod(0o444)
        pin = hashlib.sha256(self.path.read_bytes()).hexdigest()
        result = CatalogIndex(self.path, expected_sha256=pin, allow_synthetic=True).resolve(
            CatalogQuery("fr", "1", numac=doc.numac),
        )
        self.assertEqual((result.status, result.reason, result.candidates),
                         ("NOT_FOUND", "index_unavailable", ()))
        self.assertEqual(result.edition, "NOT_ESTABLISHED")
        self.assertIs(result.verified, False)

    def test_digest_once_and_mutation_fence(self) -> None:
        # Simulated pinned metadata shape only, never production source evidence.
        doc = replace(sample(), source=LAWCODEX_SOURCE, commit=LAWCODEX_COMMIT, snapshot_date=LAWCODEX_SNAPSHOT_DATE)
        with self.assertRaises(ValueError):
            replace(doc, path="fr/2022012346-other-id.md")
        with self.assertRaises(ValueError):
            replace(doc, act="belgium:code-judiciaire", subdivision="part-4")
        build_catalog(self.path, [CatalogEntry(doc, ("1",))])
        query = CatalogQuery("fr", "1", numac=doc.numac)
        self.assertEqual(CatalogIndex(self.path).resolve(query).reason, "index_unavailable")
        pin = hashlib.sha256(self.path.read_bytes()).hexdigest()
        index = CatalogIndex(self.path, expected_sha256=pin)
        with patch("application.litigation.legal_discovery_catalog.hashlib.file_digest",
                   wraps=hashlib.file_digest) as hashed:
            for _ in range(3):
                self.assertEqual(index.resolve(query).candidates, (doc,))
            self.assertEqual(hashed.call_count, 1)
        self.path.chmod(0o644)
        self.assertEqual(index.resolve(query).reason, "index_unavailable")
        self.path.chmod(0o444)
        self.assertEqual(index.resolve(query).reason, "index_unavailable")
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), pin)

    def test_synthetic_and_bounds_and_no_overwrite(self) -> None:
        doc = sample()
        with self.assertRaises(ValueError):
            build_catalog(self.path, [CatalogEntry(doc, ("1",))])
        self.assertFalse(self.path.exists())
        with patch("application.litigation.legal_discovery_catalog.MAX_CATALOG_ARTICLES", 1):
            with self.assertRaises(ValueError):
                build_catalog(self.path, [CatalogEntry(doc, ("1", "2"))], synthetic=True)
        self.assertFalse(self.path.exists())
        self.build(CatalogEntry(doc, ("1",)))
        self.assertEqual(CatalogIndex(self.path).resolve(CatalogQuery("fr", "1", numac=doc.numac)).reason,
                         "index_unavailable")
        with self.assertRaises(FileExistsError):
            build_catalog(self.path, [], synthetic=True)

    def test_invalid_metadata_and_no_source_promotion(self) -> None:
        doc = sample()
        for kwargs in (
            {"eli": doc.eli.replace("/loi/", "/wet/") if doc.eli else None},
            {"eli": doc.eli.replace("/2022/01/01/", "/2022/01/02/") if doc.eli else None},
            {"eli": "https://evil.invalid/example"}, {"path": "nl/mismatch.md"},
            {"path": "fr/../escape.md"}, {"commit": "f" * 40}, {"title": "\x00"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                replace(doc, **kwargs)
        for label in ("1' OR 1=1", "N1", "1N", "1erter", "12undeciester"):
            with self.subTest(label=label), self.assertRaises(ValueError):
                CatalogQuery("fr", label, numac=doc.numac)
        with self.assertRaises(ValueError):
            CatalogResult("CANDIDATE")
