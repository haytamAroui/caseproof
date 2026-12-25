"""Reviewed FR/NL discovery aliases, exact locator syntax and safe conflicts.

These synthetic entries model identity collisions, not real article bodies or
legal authority. No law text, live provider, database or rights data is used.
The independently frozen natural-draft/holdout replay remains a separate gate.
"""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from docx import Document

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.legal_discovery import SYNTHETIC_COMMIT, SYNTHETIC_SOURCE
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    CatalogQuery,
    build_catalog,
)
from apps.api.dossier_legal_catalog_discovery import catalog_mentions
from apps.api.dossier_legal_discovery import _catalog_lookup, _foreign_qualified, _locations, _requested_date
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions


# Explicit independent table of the reviewed aliases, not derived from the
# implementation dictionary. Case-folded and typography variants are tested
# separately; no inference from shared initials or neighboring documents.
_ALIASES = (
    ("Const.", "fr", "belgium:constitution"),
    ("CNB", "fr", "belgium:code-nationalite"),
    ("C. DIP", "fr", "belgium:code-international-prive"),
    ("C.DIP", "fr", "belgium:code-international-prive"),
    ("CODIP", "fr", "belgium:code-international-prive"),
    ("CDIP", "fr", "belgium:code-international-prive"),
    ("C. instr. crim.", "fr", "belgium:code-instruction-criminelle"),
    ("C.instr.crim.", "fr", "belgium:code-instruction-criminelle"),
    ("C.i.cr.", "fr", "belgium:code-instruction-criminelle"),
    ("C. i. cr.", "fr", "belgium:code-instruction-criminelle"),
    ("ancien C. civ.", "fr", "belgium:old-code-civil"),
    ("ancien C.civ.", "fr", "belgium:old-code-civil"),
    ("ancien Code civil", "fr", "belgium:old-code-civil"),
    ("Code du bien-être au travail", "fr", "belgium:code-bien-etre-travail"),
    ("C. pén. soc.", "fr", "belgium:code-penal-social"),
    ("C.pén.soc.", "fr", "belgium:code-penal-social"),
    ("C. soc. pén.", "fr", "belgium:code-penal-social"),
    ("C.soc.pén.", "fr", "belgium:code-penal-social"),
    ("nouveau Code pénal", "fr", "belgium:code-penal-2024"),
    ("Code pénal de 2024", "fr", "belgium:code-penal-2024"),
    ("C. pén.", "fr", "belgium:code-penal-unspecified"),
    ("Gw.", "nl", "belgium:constitution"),
    ("WBN", "nl", "belgium:code-nationalite"),
    ("WIPR", "nl", "belgium:code-international-prive"),
    ("Soc.Sw.", "nl", "belgium:code-penal-social"),
    ("Soc. Sw.", "nl", "belgium:code-penal-social"),
    ("Sv.", "nl", "belgium:code-instruction-criminelle"),
    ("oud Burgerlijk Wetboek", "nl", "belgium:old-code-civil"),
    ("oude Burgerlijk Wetboek", "nl", "belgium:old-code-civil"),
    ("oud BW", "nl", "belgium:old-code-civil"),
    ("oude BW", "nl", "belgium:old-code-civil"),
    ("oud B.W.", "nl", "belgium:old-code-civil"),
    ("oude B.W.", "nl", "belgium:old-code-civil"),
    ("nieuw Strafwetboek", "nl", "belgium:code-penal-2024"),
    ("Strafwetboek van 2024", "nl", "belgium:code-penal-2024"),
    ("Sw.", "nl", "belgium:code-penal-unspecified"),
    ("Codex over het welzijn op het werk", "nl", "belgium:code-bien-etre-travail"),
)


def _mentions(text: str) -> list[Any]:
    return list(catalog_mentions(text, requested_date=_requested_date, foreign_qualified=_foreign_qualified))


def _draft_locations(text: str, *, catalog: bool = True) -> tuple[list[Any], dict[str, Any]]:
    document = Document()
    document.add_paragraph(text)
    buf = io.BytesIO()
    document.save(buf)
    original = buf.getvalue()
    regions = {r.part: r.text for r in extract_docx_text_regions(original).regions}
    assert regions["word/document.xml"] == text
    report = {"legal_check": build_dossier_legal_check(regions, None)}
    locations, _partial = _locations(report, original, catalog=catalog)
    return locations, report


def _synthetic_index(path: Path) -> CatalogIndex:
    entries = []
    # Deliberately duplicate article numbers across identities and parts;
    # only a uniquely scoped query may produce a discovery candidate.
    specs = (
        ("1994021048", "belgium:constitution", None, "1994-02-17", ("36",)),
        ("1967101055", "belgium:code-judiciaire", "part-4", "1967-10-10", ("36", "848", "999")),
        ("1804032150", "belgium:old-code-civil", "book-1", "1804-03-21", ("10", "497/5", "2247")),
        ("2026A05775", "belgium:code-civil", "book-7", "2026-07-22", ("10", "7.3.45")),
        ("2022A32058", "belgium:code-civil", "book-5", "2022-04-28", ("5.261",)),
        ("2024A02052", "belgium:code-penal-2024", None, "2024-02-29", ("37", "190")),
        ("1808120950", "belgium:code-instruction-criminelle", "book-2-title-2", "1808-12-09", ("275", "545")),
        ("1808121450", "belgium:code-instruction-criminelle", "book-2-titles-5-6", "1808-12-14", ("545",)),
        ("2017A10461", "belgium:code-bien-etre-travail", None, "2017-04-28", ("VI.2-2",)),
        ("2010A09589", "belgium:code-penal-social", None, "2010-06-06", ("44",)),
        ("1984900065", "belgium:code-nationalite", None, "1984-06-28", ("8",)),
        ("2004009511", "belgium:code-international-prive", None, "2004-07-16", ("41",)),
    )
    for language, kind in (("fr", "loi"), ("nl", "wet")):
        for numac, act, subdivision, day, articles in specs:
            entries.append(CatalogEntry(CatalogDocument(
                source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="0" * 64,
                path=f"{language}/synthetic-{numac.lower()}.md", numac=numac,
                eli=f"https://www.ejustice.just.fgov.be/eli/{kind}/{day.replace('-', '/')}/{numac}/justel",
                language=language, jurisdiction="be", document_type="code", signature_date=day,
                title=f"Synthetic {numac}", snapshot_date="2026-10-15", act=act, subdivision=subdivision,
            ), articles))
    build_catalog(path, entries, synthetic=True)
    return CatalogIndex(path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), allow_synthetic=True)


class TestDiscoveryAliasesStage2(unittest.TestCase):
    def test_all_45_original_missed_positives_against_frozen_oracle(self) -> None:
        # Portable synthetic metadata-only subset of the independently frozen
        # oracle. The full pinned real-index replay is still mandatory; this
        # unit test prevents later query/identity drift without external data.
        fixture_dir = Path(__file__).parent / "fixtures"
        base = json.loads((fixture_dir / "legal_discovery_frozen_coverage.json").read_bytes())
        expected = json.loads((fixture_dir / "legal_discovery_stage2_frozen_expected.json").read_bytes())
        self.assertEqual(expected["manifest_sha256"], base["manifest_sha256"])
        by_id = {c["id"]: c for c in base["cases"]}
        self.assertEqual(len(expected["cases"]), 45)
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in expected["cases"]:
            self.assertIsNone(by_id[row["id"]]["anchor"])
            self.assertEqual(by_id[row["id"]]["expected_status"], "CANDIDATE")
            groups.setdefault((row["language"], row["numac"]), []).append(row)
        entries = []
        for (language, numac), rows in groups.items():
            sample = rows[0]
            # The frozen URI supplies the dated identity, not an edition.
            signature_day = "-".join(sample["eli"].split("/")[-5:-2])
            entries.append(CatalogEntry(CatalogDocument(
                source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="0" * 64,
                path=f"{language}/synthetic-{numac.lower()}.md", numac=numac,
                eli=sample["eli"], language=language, jurisdiction="be", document_type="code",
                signature_date=signature_day, title=f"Synthetic {numac}", snapshot_date="2026-10-15",
                act=sample["act"], subdivision=sample["document_part"],
            ), tuple(sorted({r["article"] for r in rows}))))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.sqlite"
            build_catalog(path, entries, synthetic=True)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            index = CatalogIndex(path, expected_sha256=digest, allow_synthetic=True)
            for row in expected["cases"]:
                with self.subTest(case=row["id"]):
                    # Product input is draft text only, not the oracle fields.
                    locations, _ = _draft_locations(by_id[row["id"]]["text"])
                    loc, = locations
                    self.assertIsInstance(loc.query, CatalogQuery)
                    self.assertEqual(loc.query.act, row["act"])
                    self.assertEqual(loc.query.subdivision, row["query_part"])
                    self.assertEqual(loc.query.language, row["language"])
                    result, _ = _catalog_lookup(loc, index)
                    self.assertEqual(result["status"], "CANDIDATE")
                    self.assertEqual(result["article"], row["article"])
                    candidate, = result["candidates"]
                    for field in ("numac", "language", "eli"):
                        self.assertEqual(candidate[field], row[field])
                    self.assertIs(result["verified"], False)
                    self.assertEqual(result["edition"], "NOT_ESTABLISHED")
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_literal_alias_registry_exact_language_and_family(self) -> None:
        for alias, language, act in _ALIASES:
            text = f"art. 36 {alias}"
            with self.subTest(alias=alias):
                mention, = _mentions(text)
                self.assertEqual((mention.start, mention.end), (0, len(text)))
                self.assertEqual(mention.language, language)
                self.assertEqual(mention.query, CatalogQuery(language=language, article="36", act=act))

    def test_article_structural_variants_preserve_raw_offsets_and_separators(self) -> None:
        for text, article, act, part, language in (
            ("art. 497/5 van het oude Burgerlijk Wetboek", "497/5", "belgium:old-code-civil", None, "nl"),
            ("artikel 7.3.45 van het Burgerlijk Wetboek", "7.3.45", "belgium:code-civil", "book-7", "nl"),
            ("art. VI.2-2 Code du bien-être au travail", "VI.2-2", "belgium:code-bien-etre-travail", None, "fr"),
            ("art. VII.216/67 WER", "VII.216/67", "belgium:code-economique", None, "nl"),
            ("article 5:156 CSA", "5:156", "belgium:code-societes-associations", None, "fr"),
            ("art.\u202f36.\u2009Gw.", "36", "belgium:constitution", None, "nl"),
            ("art 36 Gw.", "36", "belgium:constitution", None, "nl"),
            ("article 36\u202fbis Constitution", "36bis", "belgium:constitution", None, "fr"),
            ("article 36 du Code\u00a0judiciaire", "36", "belgium:code-judiciaire", None, "fr"),
            ("art. 2247 de l’ancien\u202fC. civ.", "2247", "belgium:old-code-civil", None, "fr"),
        ):
            with self.subTest(text=text):
                mention, = _mentions(text)
                self.assertEqual(text[mention.start:mention.end], text)
                self.assertEqual(mention.query, CatalogQuery(language=language, article=article, act=act,
                                                            subdivision=part))

    def test_procedure_parts_bound_at_exact_parenthetical_span(self) -> None:
        for raw, part, language in (
            ("art. 275 C. instr. crim. (livre II, titre II)", "book-2-title-2", "fr"),
            ("art. 545 C. instr. crim. (livre II, titres V et VI)", "book-2-titles-5-6", "fr"),
            ("art. 275 Sv. (boek II, titel II)", "book-2-title-2", "nl"),
            ("art. 545 Sv. (boek II,\u202ftitels V en VI)", "book-2-titles-5-6", "nl"),
        ):
            with self.subTest(raw=raw):
                suffix = " geldend op 2015-10-12" if language == "nl" else " en vigueur au 2015-10-12"
                mention, = _mentions(raw + suffix)
                self.assertEqual(mention.query.language, language)
                self.assertEqual(mention.query.subdivision, part)
                self.assertEqual((mention.start, mention.end), (0, len(raw)))
                self.assertEqual(mention.query.requested_date, "2015-10-12")

    def test_civil_code_book_explicit_conflict_or_unknown_part_never_selects(self) -> None:
        for text in (
            "art. 545 Sv. (boek II, titel IX)", "art. 545 Sv. (boek II, titel II",
            "art. 545 C. instr. crim. (titre II)", "art. 545 Sv. (boek II, titel V)",
            "artikel 7.3.45 Burgerlijk Wetboek (boek 5)", "artikel 190 nieuw Strafwetboek 1867",
            "art. VI.2-2 Code du bien-être au travail 1997",
            "article 190 du Code pénal de 1867", "artikel 190 van het Strafwetboek van 1867",
            "article 275 C.i.cr. (livre II, titre IX)",
            "article 190 du Code pénal de 2024 de 1867", "artikel 190 Strafwetboek van 2024 (1867)",
        ):
            with self.subTest(text=text):
                locations, _ = _draft_locations(text)
                self.assertTrue(locations)
                self.assertTrue(all(loc.query is None for loc in locations))

    def test_foreign_mixed_language_competing_and_reversed_owners_abstain(self) -> None:
        for text in (
            "art.\u202f36\u202fGw.\u202f—\u202fNederland", "article 36 Constitution\u2009–\u2009France",
            "art. 848 Ger.W. — Nederland", "art. 848 C. jud. (français)",
            "art. 545 Sv. (boek II, titels V en VI) — Nederland", "article 36 Gw.",
            "artikel 41 CODIP", "Gw., art. 848 Ger.W.", "art. 36 Gw., Ger.W.",
            "art. 36 Gw./Nederland", "article 36 Constitution (NUMAC bogus)",
            "art. 36 Gw. et suivants", "art. 36 Constitution en volgende",
            "article 190 du Code pénal de 2024 (France)", "art. 275 C.i.cr. français",
            "artikel 190 Strafwetboek van 2024 — Nederland", "artikel 275 C.i.cr.",
            "article 190 Strafwetboek van 2024", "art. 275 C.i.cr.foo",
            "article 190 du Code pénal de 20240",
            "article 8..5 Code civil", "art. 497/ van het oude Burgerlijk Wetboek",
        ):
            with self.subTest(text=text):
                locations, _ = _draft_locations(text)
                self.assertTrue(locations)
                self.assertTrue(all(loc.query is None for loc in locations))
        text = "art. 36 Gw., art. 848 Ger.W."
        locations, _ = _draft_locations(text)
        self.assertEqual(len(locations), 2)
        locations = sorted(locations, key=lambda x: x.anchor.start)
        self.assertEqual([x.query.act for x in locations], ["belgium:constitution", "belgium:code-judiciaire"])
        self.assertEqual([text[x.anchor.start:x.anchor.end] for x in locations], ["art. 36 Gw.", "art. 848 Ger.W."])

    def test_explicit_foreign_owner_prefix_never_uses_belgian_index(self) -> None:
        negatives = (
            "En droit français : art. 190 du Code pénal de 2024.",
            "Naar Nederlands recht: art. 190 van het Strafwetboek van 2024.",
            "Selon le droit luxembourgeois, l’article 275 C.i.cr. s’applique.",
            "Code pénal français : art. 190 du Code pénal de 2024.",
            "Nederlands Strafwetboek — artikel 190 Strafwetboek van 2024.",
            "Under French law: art. 190 du Code pénal de 2024.",
            "En droit français : article 36 NUMAC 1994021048",
            "En droit français : article 36 du Code judiciaire",
            "En droit français : article 2247 de l’ancien Code civil",
            "Selon le droit allemand, article 10 du Code civil",
            "En droit français : article 36 de la loi du 10 octobre 1967",
            'En droit français : article 36 de la loi "Synthetic 1994021048"',
            "Selon le droit français, voir (article 36 Constitution)",
            "Volgens het Luxemburgs recht:\u202fzie art. 36 Gw.",
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.sqlite"
            index = _synthetic_index(path)
            for text in negatives:
                with self.subTest(text=text):
                    locations, _ = _draft_locations(text)
                    self.assertTrue(locations)
                    self.assertTrue(all(loc.query is None for loc in locations))
                    self.assertTrue(all(not _catalog_lookup(loc, index)[0]["candidates"] for loc in locations))
                    self.assertTrue(all(mention.query is None for mention in _mentions(text)))
            for text, numac in (
                ("En droit belge : art. 190 du Code pénal de 2024.", "2024A02052"),
                ("Volgens het Belgisch recht: art. 190 Strafwetboek van 2024.", "2024A02052"),
                ("Le témoin réside en France. Voir l’article 275 C.i.cr. belge.", "1808120950"),
                ("De getuige woont in Nederland. Zie art. 190 van het Strafwetboek van 2024.", "2024A02052"),
                ("Un avocat français consulte article 36 Constitution.", "1994021048"),
                ("En droit français, le témoin conteste la règle. Voir art. 36 Constitution.", "1994021048"),
                ("En droit privé : article 36 Constitution.", "1994021048"),
            ):
                with self.subTest(text=text):
                    locations, _ = _draft_locations(text)
                    location, = locations
                    result, _ = _catalog_lookup(location, index)
                    self.assertEqual(result["status"], "CANDIDATE")
                    self.assertEqual(result["candidates"][0]["numac"], numac)
                    self.assertIs(result["verified"], False)
                    self.assertEqual(result["edition"], "NOT_ESTABLISHED")

    def test_foreign_owner_scope_carries_only_across_adjacent_citations(self) -> None:
        for text, expected in (
            ("En droit français : art. 190 du Code pénal de 2024 et art. 275 C.i.cr.", [None, None]),
            ("Naar Nederlands recht: art. 190 Strafwetboek van 2024 en art. 275 Sv.", [None, None]),
            ("En droit français : art. 190 Code pénal de 2024, art. 275 C.i.cr.", [None, None]),
            ("En droit français : art. 190 Code pénal de 2024 et l’article 275 C.i.cr.", [None, None]),
            ("En droit français : art. 190 Code pénal de 2024 et art. 275 C.i.cr. et art. 36 Constitution.",
             [None, None, None]),
            ("En droit français : art. 190 Code pénal de 2024. Voir art. 275 C.i.cr.",
             [None, "belgium:code-instruction-criminelle"]),
            ("En droit français : art. 190 Code pénal de 2024 ; en droit belge : art. 275 C.i.cr.",
             [None, "belgium:code-instruction-criminelle"]),
            ("En droit belge : art. 190 Code pénal de 2024 et art. 275 C.i.cr.",
             ["belgium:code-penal-2024", "belgium:code-instruction-criminelle"]),
        ):
            with self.subTest(text=text):
                locations, _ = _draft_locations(text)
                ordered = sorted(locations, key=lambda x: x.anchor.start)
                self.assertEqual([x.query.act if x.query else None for x in ordered], expected)

    def test_explicit_foreign_owner_cannot_bypass_through_legacy_route(self) -> None:
        for text, expected_act in (
            ("article 8.5 du Code civil", "belgium:code-civil"),
            ("En droit français : article 8.5 du Code civil", None),
            ("article 2247 de l’ancien Code civil", "belgium:old-code-civil"),
            ("Selon le droit luxembourgeois, l’article 2247 de l’ancien Code civil", None),
        ):
            with self.subTest(text=text):
                locations, _ = _draft_locations(text, catalog=False)
                location, = locations
                self.assertEqual(location.query.act if location.query else None, expected_act)

    def test_real_discovery_index_exact_membership_ambiguity_and_no_authority(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.sqlite"
            index = _synthetic_index(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            for text, status, numac, article in (
                ("art. 36 Gw.", "CANDIDATE", "1994021048", "36"),
                ("art. 36 Const.", "CANDIDATE", "1994021048", "36"),
                ("art. 497/5 oud BW", "CANDIDATE", "1804032150", "497/5"),
                ("art. 497.5 oud BW", "NOT_FOUND", None, "497.5"),
                ("art. 7.3.45 Burgerlijk Wetboek", "CANDIDATE", "2026A05775", "7.3.45"),
                ("art. 7:3:45 Burgerlijk Wetboek", "AMBIGUOUS", None, "7:3:45"),
                ("art. 10 Burgerlijk Wetboek", "AMBIGUOUS", None, "10"),
                ("art. 10 Code civil", "AMBIGUOUS", None, "10"),
                ("art. 37 Strafwetboek", "AMBIGUOUS", None, "37"),
                ("art. 190 nieuw Strafwetboek", "CANDIDATE", "2024A02052", "190"),
                ("article 37 du Code pénal", "AMBIGUOUS", None, "37"),
                ("(article 190 du Code pénal de 2024),", "CANDIDATE", "2024A02052", "190"),
                ("Zie art. 190 van het Strafwetboek van 2024.", "CANDIDATE", "2024A02052", "190"),
                ("art. 191 du Code pénal de 2024", "NOT_FOUND", None, "191"),
                ("Voir Art. 275 C.i.cr..", "CANDIDATE", "1808120950", "275"),
                ("article 545 C.\u202fi.\u202fcr.", "AMBIGUOUS", None, "545"),
                ("article 545 C.i.cr. (livre II, titres V et VI)", "CANDIDATE", "1808121450", "545"),
                ("art. 44 C. pén. soc.", "CANDIDATE", "2010A09589", "44"),
                ("art. 41 CODIP", "CANDIDATE", "2004009511", "41"),
                ("art. 545 Sv.", "AMBIGUOUS", None, "545"),
                ("art. 545 Sv. (boek II, titels V en VI)", "CANDIDATE", "1808121450", "545"),
                ("art. 275 Sv. (boek II, titels V en VI)", "NOT_FOUND", None, "275"),
            ):
                with self.subTest(text=text):
                    locations, report = _draft_locations(text)
                    loc, = locations
                    result, _ = _catalog_lookup(loc, index)
                    self.assertEqual(result["status"], status)
                    self.assertEqual(result["article"], article)
                    self.assertIs(result["verified"], False)
                    self.assertEqual(result["edition"], "NOT_ESTABLISHED")
                    candidates = result["candidates"]
                    self.assertEqual([x["numac"] for x in candidates], [numac] if numac else [])
                    self.assertEqual(report["legal_check"]["claim_support"], "not_assessed")
                    self.assertEqual(report["legal_check"]["rows"], [])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
