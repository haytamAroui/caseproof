"""Instrument metadata: never infer a verified identity or read the text.md body."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from infrastructure.legal_sources.discovery_lexifina import HistoryImportError
from infrastructure.legal_sources.discovery_lexifina_instruments import (
    import_instruments,
    lookup_instrument_metadata,
    parse_instrument,
)

P = "loi/justice/2014/2014009267/record.json"


def encoded(value: dict[str, object]) -> tuple[str, bytes]:
    raw = json.dumps(value).encode()
    oid = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw,
                       usedforsecurity=False).hexdigest()
    return oid, raw


class InstrumentTests(unittest.TestCase):
    def test_explicit_identity_and_source_metadata(self) -> None:
        oid, raw = encoded({
            "id": "2014009267", "act": "NUMAC 2014009267, dossier 2014-02-28/25",
            "title": "Synthetic act title", "made": "2014-02-28", "published": "2014-05-15",
            "in_force": "2014-02-03", "text_as_of": "2014-05-15",
            "source_url": "https://etaamb.openjustice.be/fr/2014009267.html",
            "history": "current-only", "body": "PRIVATE_SYNTHETIC_LAW_TEXT",
        })
        result = parse_instrument(P, oid, raw)
        self.assertEqual(result.declared_numac, "2014009267")
        self.assertEqual(result.reported_in_force, "2014-02-03")
        self.assertEqual(result.published, "2014-05-15")
        self.assertEqual(result.mirror_language, "fr")
        self.assertEqual(result.language_basis, "declared_url_language_token")
        self.assertEqual(result.upstream_copy, "etaamb_openjustice_copy")
        self.assertNotIn("PRIVATE_SYNTHETIC_LAW_TEXT", repr(result))

    def test_alphanumeric_numac_directory_is_retained_without_text(self) -> None:
        oid, raw = encoded({
            "id": "2025A02056", "act": "NUMAC 2025A02056", "title": "Synthetic alphanumeric act",
            "in_force": "2025-01-01", "in_force_basis": "date de publication (source example)",
        })
        result = parse_instrument("accord/justice/2025/2025A02056/record.json", oid, raw)
        self.assertEqual(result.declared_numac, "2025A02056")
        self.assertEqual(result.reported_in_force_basis, "date de publication (source example)")

    def test_numac_not_inferred_from_path_or_native_id(self) -> None:
        oid, raw = encoded({"id": "2014009267", "title": "Synthetic title"})
        result = parse_instrument(P, oid, raw)
        self.assertIsNone(result.declared_numac)
        self.assertIn("numac_not_declared", result.issues)
        self.assertIsNone(result.mirror_language)
        self.assertIsNone(result.published)

    def test_conflicting_identifier_and_language_fail_visibly(self) -> None:
        oid, raw = encoded({
            "id": "2014009267", "act": "NUMAC 2014009267",
            "source_metadata": {"Numéro": "2014009268"}, "language": "nl",
            "source_url": "https://etaamb.openjustice.be/fr/2014009267.html",
        })
        result = parse_instrument(P, oid, raw)
        self.assertIsNone(result.declared_numac)
        self.assertIsNone(result.mirror_language)
        self.assertIn("conflicting_declared_numac", result.issues)
        self.assertIn("conflicting_language_metadata", result.issues)
        other_oid, other_raw = encoded({
            "id": "2014009267", "act": "NUMAC 2014009267",
            "source_url": "https://etaamb.openjustice.be/fr/2014009268.html",
        })
        self.assertIsNone(parse_instrument(P, other_oid, other_raw).declared_numac)

    def test_bad_path_injection_or_case_law_refused(self) -> None:
        oid, raw = encoded({"id": "2014009267"})
        for path in ["../record.json", "caselaw/2026/test/record.json", "foo/../record.json"]:
            with self.subTest(path=path), self.assertRaises(HistoryImportError):
                parse_instrument(path, oid, raw)
        with self.assertRaises(HistoryImportError):
            parse_instrument(P, "0" * 40, raw)

    def test_pinned_stream_inventory_does_not_read_text_or_case_law(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

            def git(*args: str) -> str:
                return subprocess.run(
                    ["git", "-C", str(repo), *args], env=env, text=True, capture_output=True, check=True,
                ).stdout.strip()

            git("init", "--quiet")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "fixture@example.invalid")

            def write(path: str, text: str) -> None:
                p = repo / path
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")

            write(P, json.dumps({"id": "2014009267", "act": "NUMAC 2014009267",
                                "title": "Synthetic law", "body": "PRIVATE_BODY_TEST"}))
            write(P.replace("record.json", "text.md"), "PRIVATE_TEXT_FILE_TEST")
            write("caselaw/2026/test/record.json", json.dumps({"title": "PRIVATE_CASE_TITLE_TEST"}))
            git("add", "--all")
            git("commit", "-qm", "Synthetic metadata")
            pin = git("rev-parse", "HEAD")
            output = root / "instrument.sqlite"
            with self.assertRaises(HistoryImportError):
                import_instruments(repo, output, pin=pin)
            result = import_instruments(repo, output, pin=pin, synthetic=True)
            self.assertEqual(result["record_paths_seen"], 2)
            self.assertEqual(result["instrument_records"], 1)
            self.assertEqual(result["case_law_records_excluded_unread"], 1)
            self.assertEqual(result["text_paths_seen_unread"], 1)
            self.assertFalse(any((output.parent / (output.name + suffix)).exists()
                                 for suffix in ("-journal", "-wal", "-shm")))
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o400)
            packet = output.read_bytes()
            for marker in (b"PRIVATE_BODY_TEST", b"PRIVATE_TEXT_FILE_TEST", b"PRIVATE_CASE_TITLE_TEST"):
                self.assertNotIn(marker, packet)
            with closing(sqlite3.connect(output)) as db:
                self.assertEqual(db.execute("SELECT source, edition, synthetic FROM inventory_metadata").fetchone(),
                                 ("synthetic:test", "NOT_ESTABLISHED", 1))
            with self.assertRaisesRegex(HistoryImportError, "unexpected_instrument_inventory_identity"):
                lookup_instrument_metadata(output, expected_sha256=hashlib.sha256(packet).hexdigest(),
                                           numac="2014009267")
            with self.assertRaisesRegex(HistoryImportError, "instrument_inventory_hash_mismatch"):
                lookup_instrument_metadata(output, expected_sha256="0" * 64, numac="2014009267")
            with self.assertRaises(FileExistsError):
                import_instruments(repo, output, pin=pin, synthetic=True)
