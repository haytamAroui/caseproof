"""Synthetic source fixtures matching observed pinned LawCodex layout, not legal text."""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
)
from application.litigation.legal_discovery_lawcodex import (
    LawCodexError,
    expected_identities,
    parse_lawcodex_file,
)
from scripts.build_legal_discovery import (
    _list_blobs,
    _read_blob,
    build_from_local_checkout,
    check_operator_authorization,
)

# All bodies are invented, deliberately not legal quotations or publisher data.
FILES = (
    ("fr/codes/code-civil/2022a32058-code-civil-livre-5-les-obligations.md",
     "2022A32058", "2022-04-28", "fr", "**Art. 5.1**", "5.1"),
    ("nl/wetboeken/burgerlijk-wetboek/2022a32058-burgerlijk-wetboek-boek-5-verbintenissen.md",
     "2022A32058", "2022-04-28", "nl", "**Art. 5.1**", "5.1"),
    ("fr/codes/code-civil/2019a12168-code-civil-livre-8-la-preuve.md",
     "2019A12168", "2019-04-13", "fr", "###### Art. 8.5", "8.5"),
    ("nl/wetboeken/burgerlijk-wetboek/2019a12168-burgerlijk-wetboek-boek-8-bewijs.md",
     "2019A12168", "2019-04-13", "nl", "###### Art. 8.1.", "8.1"),
    ("fr/codes/code-judiciaire/1967101055-code-judiciaire-quatrieme-partie-de-la-procedure-civile-art-664-a.md",
     "1967101055", "1967-10-10", "fr", "**Art. 870**", "870"),
    ("nl/wetboeken/gerechtelijk-wetboek/1967101055-gerechtelijk-wetboek-deel-iv-burgerlijke-rechtspleging-art-664-tot.md",
     "1967101055", "1967-10-10", "nl", "**Art. 870**", "870"),
)


def fixture(
    numac: str, signature: str, language: str, body: str,
    *, last_amended: str = "2024-07-01", retrieved: str = LAWCODEX_SNAPSHOT_DATE,
) -> bytes:
    eli = (
        "https://www.ejustice.just.fgov.be/eli/"
        + ("loi" if language == "fr" else "wet")
        + "/" + signature.replace("-", "/") + "/" + numac + "/justel"
    )
    return (
        '---\ntitle: "SYNTHETIC TEST ONLY"\n'
        f'identifier: "{numac}"\neli: "{eli}"\n'
        f"type: code\njurisdiction: be\nlanguage: {language}\ndate: {signature}\n"
        f'last_amended: {last_amended}\nstatus: in_force\nsource: "{eli}"\n'
        f"retrieved: {retrieved}\n---\n\n# SYNTHETIC\n\n{body}\n"
    ).encode()


def receipt() -> dict[str, object]:
    return {
        "source": LAWCODEX_SOURCE,
        "commit": LAWCODEX_COMMIT,
        "snapshot_date": LAWCODEX_SNAPSHOT_DATE,
        "allowed_operations": ["read_pinned_local_blobs", "retain_discovery_metadata"],
        "authorization_ref": "SYNTHETIC_TEST_RECEIPT_NOT_A_REAL_GRANT",
        "reviewed_on": "2026-12-01",
        "expires_on": "2026-12-31",
    }


class LawCodexParserTests(unittest.TestCase):
    def test_six_observed_layouts_with_synthetic_content(self) -> None:
        for path, numac, sign, lang, label, article in FILES:
            with self.subTest(path=path):
                data = fixture(numac, sign, lang, label + "\n\nInvented article body.")
                parsed = parse_lawcodex_file(path, data, synthetic=True)
                self.assertEqual(len(parsed.records), 1)
                row = parsed.records[0]
                self.assertEqual((row.article, row.numac, row.language), (article, numac, lang))
                self.assertTrue(row.synthetic)
                self.assertEqual(row.blob_sha256, hashlib.sha256(data).hexdigest())
                self.assertNotIn("Invented article body", repr(row))
                self.assertEqual(row.snapshot_date, LAWCODEX_SNAPSHOT_DATE)

    def test_mentions_and_fenced_or_commented_labels_do_not_match(self) -> None:
        path, numac, sign, lang, _, _ = FILES[0]
        body = (
            "**Art. 5.73**\n\nInvented provision mentions Art. 5.730.\n\n"
            "```\n**Art. 5.999**\n```\n\n"
            "<!--\n**Art. 5.888**\n-->\n\n"
            "**Art. 5.3** extra prose is an unaudited form\n\n"
            "Plain body mentions Art. 5.777.\n---\n**Art. 5.123**\nPostscript."
        )
        parsed = parse_lawcodex_file(path, fixture(numac, sign, lang, body), synthetic=True)
        self.assertEqual([x.article for x in parsed.records], ["5.73"])
        self.assertEqual(parsed.unsupported_labels, 1)

    def test_repealed_and_ambiguous_duplicate_labels_excluded(self) -> None:
        path = (
            "fr/codes/code-civil/1804032153-ancien-code-civil-livre-iii-manieres"
            "-dont-on-acquiert-la-propriete-titre-iii-a.md"
        )
        body = (
            "###### Art. 1101\n\n&lt;Abrogé (synthetic)&gt;\n\n"
            "###### Art. 1102\n\nInvented retained text.\n\n"
            "###### Art. 1102\n\nOther invented text.\n\n"
            "###### Art. 1103\n\nInvented separate article.\n\n"
            "###### Art. 1104\n\n"
        )
        parsed = parse_lawcodex_file(path, fixture("1804032153", "1804-03-21", "fr", body), synthetic=True)
        self.assertEqual(parsed.identity.act, "belgium:old-code-civil")
        self.assertEqual([row.article for row in parsed.records], ["1103"])
        self.assertEqual(parsed.duplicate_labels, 1)
        self.assertEqual(parsed.empty_or_repealed_labels, 2)

    def test_modern_book_files_may_end_in_non_book_labels(self) -> None:
        # Both genuine Book5/8 FR/NL files end in an integral-only article
        # label. Invented article bodies reproduce the discovered structure.
        for path, numac, sign, lang, label, article in FILES[:4]:
            nonbook = article.split(".")[0]
            trailing_label = f"**Art. {nonbook}**" if label.startswith("**") else f"###### Art. {nonbook}"
            data = fixture(numac, sign, lang, label + "\n\nInvented.\n\n" + trailing_label + "\n\nOther.")
            with self.subTest(path=path):
                parsed = parse_lawcodex_file(path, data, synthetic=True)
                self.assertEqual([r.article for r in parsed.records], [article])
                self.assertEqual(parsed.out_of_book_labels, 1)

    def test_suffix_and_exact_numeric_article(self) -> None:
        path, numac, sign, lang, _, _ = FILES[4]
        body = "## Art. 870 bis.\n\nInvented.\n\n## Art. 870\n\nAnother invented item."
        parsed = parse_lawcodex_file(path, fixture(numac, sign, lang, body), synthetic=True)
        self.assertEqual([row.article for row in parsed.records], ["870", "870bis"])

    def test_unsupported_judicial_variants_never_collapse_to_base_article(self) -> None:
        # Observed source forms; all body text invented.
        path = "fr/codes/code-judiciaire/1967101052-code-judiciaire-premiere-partie.md"
        body = (
            "## Art. 32quater/1\n\nInvented.\n\n"
            "## Art. 32quater/2\n\nInvented.\n\n"
            "## Art. 32quater/3\n\nInvented.\n\n"
            "## Art. 42\n\nInvented.\n\n"
            "## Art. 42_REGION_WALLONNE\n\nInvented."
        )
        parsed = parse_lawcodex_file(path, fixture("1967101052", "1967-10-10", "fr", body), synthetic=True)
        self.assertEqual([x.article for x in parsed.records], ["42"])
        self.assertEqual(parsed.unsupported_labels, 4)
        self.assertEqual(parsed.duplicate_labels, 0)

    def test_wrong_language_wrong_numac_wrong_eli_and_duplicate_metadata_refused(self) -> None:
        path, numac, sign, lang, label, _ = FILES[0]
        data = fixture(numac, sign, lang, label + "\n\nInvented.")
        bad = (
            data.replace(b"language: fr", b"language: nl"),
            data.replace(b'identifier: "2022A32058"', b'identifier: "2022032058"'),
            data.replace(b"/eli/loi/", b"/eli/wet/"),
            data.replace(b"2026-10-15", b"2025-10-15"),
            data.replace(b"language: fr", b"language: fr\nlanguage: fr"),
            data.replace(b"www.ejustice.just.fgov.be", b"evil.invalid"),
        )
        for blob in bad:
            with self.subTest(blob=blob[:35]), self.assertRaises(LawCodexError):
                parse_lawcodex_file(path, blob, synthetic=True)

    def test_unknown_and_annex_documents_are_not_in_scope(self) -> None:
        for path in (
            "fr/codes/code-civil/2024a01600-code-civil-livre-6.md",
            "fr/codes/code-civil/2022032058-enacting-law.md",
            "fr/codes/code-judiciaire/1967101058-code-judiciaire-annexe.md",
            "fr/lois/anything.md",
        ):
            with self.subTest(path=path), self.assertRaises(LawCodexError):
                parse_lawcodex_file(path, b"", synthetic=True)
        self.assertEqual(len(expected_identities()), 40)


class OperatorBoundaryTests(unittest.TestCase):
    def test_receipt_must_be_valid_scope_and_current(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            auth = Path(folder) / "rights.json"
            auth.write_text(json.dumps(receipt()), encoding="utf-8")
            check_operator_authorization(auth, today=date(2026, 12, 25))
            for key, wrong in (
                ("source", "different/repo"),
                ("commit", "a" * 40),
                ("snapshot_date", "2020-01-01"),
                ("allowed_operations", ["promote", "display"]),
                ("expires_on", "2026-12-24"),
                ("authorization_ref", ""),
            ):
                invalid = receipt() | {key: wrong}
                auth.write_text(json.dumps(invalid), encoding="utf-8")
                with self.subTest(key=key), self.assertRaises(LawCodexError):
                    check_operator_authorization(auth, today=date(2026, 12, 25))

    def test_build_rejects_missing_authorization_before_git_reads(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch("scripts.build_legal_discovery._git") as git:
                with self.assertRaises(LawCodexError):
                    build_from_local_checkout(root, root / "index.sqlite", root / "missing.json")
                git.assert_not_called()

    def test_pinned_git_tree_ignores_modified_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            path, numac, sign, lang, label, _ = FILES[0]
            target = repo / path
            target.parent.mkdir(parents=True)
            data = fixture(numac, sign, lang, label + "\n\nInvented.")
            target.write_bytes(data)
            subprocess.run(
                ["git", "-C", str(repo), "init", "-q"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=Test", "-c",
                 "user.email=synthetic@example.invalid", "-c", "commit.gpgsign=false",
                 "commit", "-qm", "Synthetic fixture only"],
                check=True,
            )
            commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]).decode().strip()
            target.write_bytes(b"tampered worktree not in commit")
            blobs = _list_blobs(repo, commit)
            self.assertEqual(len(blobs), 1)
            self.assertEqual(_read_blob(repo, blobs[0]), data)
            self.assertNotEqual(target.read_bytes(), data)
            with self.assertRaises(LawCodexError):
                _list_blobs(repo, LAWCODEX_COMMIT)


if __name__ == "__main__":
    unittest.main()
