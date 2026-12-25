"""Invented fixtures reproduce observed full-snapshot LawCodex structures."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SNAPSHOT_DATE
from application.litigation.legal_discovery_lawcodex_full import (
    FullLawCodexError,
    parse_full_lawcodex_file,
)
from scripts.build_legal_discovery_full import (
    EXPECTED_LANGUAGE_COUNTS,
    _full_tree,
    _read_blobs,
    build_full_snapshot,
)


def fixture(
    numac: str, language: str, body: str,
    *,
    signature: str = "2024-01-01",
    document_type: str = "act",
    region: str | None = None,
    status: str = "in_force",
    title: str = "Invented catalog fixture",
    eli_kind: str | None = "loi",
    published: str | None = "2024-01-02",
    amended: str | None = "2025-01-01",
) -> bytes:
    lines = [
        "---", "title: " + json.dumps(title, ensure_ascii=False), f'identifier: "{numac}"',
        f"type: {document_type}", "jurisdiction: be", f"language: {language}", f"date: {signature}",
        f"status: {status}", f"retrieved: {LAWCODEX_SNAPSHOT_DATE}",
    ]
    if region:
        lines.append(f"region: {region}")
    if published:
        lines.append(f"published: {published}")
    if amended:
        lines.append(f"last_amended: {amended}")
    if eli_kind:
        eli = f"https://www.ejustice.just.fgov.be/eli/{eli_kind}/{signature.replace('-', '/')}/{numac}/justel"
        lines.extend([f'eli: "{eli}"', f'source: "{eli}"'])
    else:
        lines.append(f'source: "https://www.ejustice.just.fgov.be/cgi_loi/article.pl?language={language}&numac_search={numac}"')
    return ("\n".join(lines + ["---", "", "# Synthetic", "", body, ""])).encode()


class FullParserTests(unittest.TestCase):
    def test_broad_article_identifier_forms_no_body_text_retained(self) -> None:
        body = "\n\n".join(
            f"**Art. {marker}**\n\nInvented body material."
            for marker in ("1er", "I.1", "I.4/1", "1:1", "D.1er", "1.1.0.0.1", "4/1", "32quater/1")
        )
        result = parse_full_lawcodex_file(
            "fr/lois/2024/2024012345-invented-law.md", fixture("2024012345", "fr", body), synthetic=True,
        )
        self.assertEqual(
            result.entry.articles,
            ("1", "I.1", "I.4/1", "1:1", "D.1", "1.1.0.0.1", "4/1", "32quater/1"),
        )
        self.assertTrue(result.entry.document.synthetic)
        self.assertNotIn("Invented body material", repr(result.entry))

    def test_document_metadata_explicit_region_and_legacy_source_without_eli(self) -> None:
        result = parse_full_lawcodex_file(
            "nl/gewesten/vlaanderen/decreten/2024/2024012345-fictief.md",
            fixture(
                "2024012345", "nl", "## Art. 1.\n\nInvented.",
                document_type="decree", region="flandre", eli_kind=None, published=None, amended=None,
            ), synthetic=True,
        )
        doc = result.entry.document
        self.assertEqual((doc.jurisdiction, doc.region, doc.document_type), ("be", "flandre", "decree"))
        self.assertIsNone(doc.eli)
        self.assertIsNone(doc.published_date)
        self.assertIsNone(doc.last_amended)
        self.assertEqual(set(result.missing_fields), {"eli", "published", "last_amended"})
        self.assertEqual(result.entry.articles, ("1",))

    def test_repeated_structural_labels_preserved_and_mentions_not_counted(self) -> None:
        body = (
            "**Art. 1**\n\nInvented body cites Art. 1 and Art. 99.\n\n"
            "**Art. 1**\n\nOther invented body.\n\n"
            "```\n**Art. 3**\n\nInvented.\n```\n\n"
            "<!--\n**Art. 4**\n-->"
        )
        result = parse_full_lawcodex_file(
            "fr/lois/2024/2024012345-invented-law.md", fixture("2024012345", "fr", body), synthetic=True,
        )
        self.assertEqual(result.entry.articles, ("1", "1"))
        self.assertEqual(result.duplicate_active_labels, 1)

    def test_repealed_and_unsupported_regional_variants_do_not_seed_markers(self) -> None:
        body = (
            "## Art. 42\n\nInvented base article.\n\n"
            "## Art. 42_REGION_WALLONNE\n\nInvented regional variant.\n\n"
            "## Art. 43\n\n&lt;[Abrogé test]&gt;\n\n"
            "## Art. 44\n\n"
        )
        path = "fr/lois/2024/2024012345-invented-law.md"
        parsed = parse_full_lawcodex_file(path, fixture("2024012345", "fr", body), synthetic=True)
        self.assertEqual(parsed.entry.articles, ("42",))
        self.assertEqual(parsed.regional_variant_labels, 1)
        self.assertEqual(parsed.empty_or_repealed_labels, 2)
        repealed = parse_full_lawcodex_file(
            path, fixture("2024012345", "fr", body, status="repealed"), synthetic=True,
        )
        self.assertEqual(repealed.entry.articles, ())
        self.assertEqual(repealed.entry.document.mirror_status, "repealed")

    def test_book_label_without_prefix_is_not_promoted(self) -> None:
        parsed = parse_full_lawcodex_file(
            "fr/codes/code-civil/2022a32058-code-civil-livre-5.md",
            fixture(
                "2022A32058", "fr", "**Art. 5.73**\n\nInvented.\n\n**Art. 5**\n\nOther.",
                signature="2022-04-28", document_type="code",
            ), synthetic=True,
        )
        self.assertEqual(parsed.entry.articles, ("5.73",))
        self.assertEqual(parsed.out_of_book_labels, 1)
        self.assertEqual(parsed.entry.document.act, "belgium:code-civil")
        self.assertEqual(parsed.entry.document.subdivision, "book-5")

    def test_new_modern_book_identity_and_bilingual_escaped_repeal_markers(self) -> None:
        for path, lang, kind, marker in (
            ("fr/codes/code-civil/2024a01600-livre-6.md", "fr", "loi", "&lt;\\[Abrogé]"),
            ("nl/wetboeken/burgerlijk-wetboek/2024a01600-boek-6.md", "nl", "wet", "&lt;\\[Opgeheven]"),
        ):
            body = "**Art. 6.1**\n\nInvented.\n\n**Art. 6.2**\n\n" + marker + "\n\n**Art. 6**\n\nOther."
            parsed = parse_full_lawcodex_file(
                path, fixture("2024A01600", lang, body, signature="2024-02-07", eli_kind=kind, document_type="code"),
                synthetic=True,
            )
            self.assertEqual(parsed.entry.document.act, "belgium:code-civil")
            self.assertEqual(parsed.entry.document.subdivision, "book-6")
            self.assertEqual(parsed.entry.articles, ("6.1",))
            self.assertEqual(parsed.empty_or_repealed_labels, 1)
            self.assertEqual(parsed.out_of_book_labels, 1)

    def test_bad_eli_dates_languages_and_file_identity_never_guessed(self) -> None:
        path = "fr/lois/2024/2024012345-invented-law.md"
        data = fixture("2024012345", "fr", "## Art. 1\n\nInvented.")
        for invalid in (
            data.replace(b"/2024/01/01/", b"/2024/01/02/"),
            data.replace(b"/eli/loi/", b"/eli/wet/"),
            data.replace(b'identifier: "2024012345"', b'identifier: "2024012346"'),
            data.replace(b"language: fr", b"language: nl"),
            data.replace(b"language: fr", b"language: fr\nlanguage: fr"),
        ):
            with self.subTest(content=invalid[:15]), self.assertRaises(FullLawCodexError):
                parse_full_lawcodex_file(path, invalid, synthetic=True)
        legacy = fixture("2024012345", "fr", "## Art. 1\n\nInvented.", eli_kind=None)
        with self.assertRaisesRegex(FullLawCodexError, "invalid_legacy_source_identity"):
            parse_full_lawcodex_file(path, legacy.replace(b"numac_search=2024012345", b"numac_search=2024012346"), synthetic=True)

    def test_observed_extended_suffixes_supported_but_editorial_n_labels_excluded(self) -> None:
        body = "\n\n".join(
            f"## Art. {label}\n\nInvented."
            for label in ("32undecies", "135duodecies", "32quaterdecies", "N1", "1N", "1erter")
        )
        parsed = parse_full_lawcodex_file(
            "fr/lois/2024/2024012345-invented-law.md", fixture("2024012345", "fr", body), synthetic=True,
        )
        self.assertEqual(parsed.entry.articles, ("32undecies", "135duodecies", "32quaterdecies"))
        self.assertEqual(parsed.unsupported_labels, 3)
        self.assertEqual(sum(dict(parsed.unsupported_format_counts).values()), 3)
        self.assertEqual(dict(parsed.unsupported_format_counts)["n_style_annex_or_editorial"], 2)

    def test_long_title_preserved_not_truncated(self) -> None:
        title = "Synthetic title " + "x" * 1500
        data = fixture("2024012345", "fr", "", title=title)
        parsed = parse_full_lawcodex_file(
            "fr/lois/2024/2024012345-invented-law.md", data, synthetic=True,
        )
        self.assertEqual(parsed.entry.document.title, title)
        self.assertEqual(parsed.entry.articles, ())


class FullSourceBoundaryTests(unittest.TestCase):
    def test_snapshot_expected_file_count(self) -> None:
        self.assertEqual(sum(EXPECTED_LANGUAGE_COUNTS.values()), 34_639)

    def test_missing_authorization_prevents_any_git_read(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch("scripts.build_legal_discovery_full._full_tree") as tree:
                with self.assertRaises(ValueError):
                    build_full_snapshot(root, root / "index.sqlite", root / "missing.json")
                tree.assert_not_called()

    def test_stream_reads_exact_pin_ignoring_working_tree_modifications(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            path = "fr/lois/2024/2024012345-invented-law.md"
            target = repo / path
            target.parent.mkdir(parents=True)
            data = fixture("2024012345", "fr", "## Art. 1\n\nInvented.")
            target.write_bytes(data)
            subprocess.run(["git", "-C", str(repo), "init", "-q", "--template="], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=Test", "-c",
                 "user.email=synthetic@example.invalid", "-c", "commit.gpgsign=false",
                 "-c", "core.hooksPath=" + str(repo / "nonexistent-hooks"),
                 "commit", "-qm", "Synthetic fixture only"], check=True,
            )
            pin = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]).decode().strip()
            target.write_bytes(b"modified worktree, not pinned object")
            blobs = _full_tree(repo, pin, enforce_complete=False)
            with closing(_read_blobs(repo, blobs)) as stream:
                self.assertEqual([(blob.path, raw) for blob, raw in stream], [(path, data)])
            with self.assertRaisesRegex(FullLawCodexError, "pinned_snapshot_file_count_mismatch"):
                _full_tree(repo, pin)
            with self.assertRaises(ValueError):
                _full_tree(repo, LAWCODEX_COMMIT)


if __name__ == "__main__":
    unittest.main()
