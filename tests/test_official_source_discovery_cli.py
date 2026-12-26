"""Exercise the actual operator command on local data, never in the dossier/API runtime."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import inspect_source_discovery

ROOT = Path(__file__).resolve().parents[1]
COURT = "be-constitutional-court"
CELLAR = "eu-cellar"
ANNUAL = "https://fr.const-court.be/api/v2/juris/judgments?lang=fr&flat=1&year=1985"
SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"
WORK = "http://publications.europa.eu/resource/cellar/00000000-0000-0000-0000-000000000001"
CASE_SENTINEL = "PRIVATE_MATTER_DO_NOT_PRINT"
OPTS = ["--language", "fr", "--year", "1985", "--number", "7", "--source-url", ANNUAL]


def court_sample() -> list[dict[str, str]]:
    return [
        {
            "nr": "7",
            "fileName": "1985-007",
            "filePath": "/public/f/1985/1985-007f.pdf",
            "judgmentDateISO": "1985-12-20",
            "ecli": "ECLI:BE:GHCC:1985:ARR.007",
            "pdfLang": "fr",
            "path": "1985/1985-007f.pdf",
            "title": CASE_SENTINEL,
        }
    ]


def cellar_sample() -> dict[str, object]:
    fields = {
        "work": {"type": "uri", "value": WORK},
        "expression": {"type": "uri", "value": WORK + ".0011"},
        "celex": {"type": "literal", "value": "32012R1215"},
        "language": {"type": "uri", "value": "http://publications.europa.eu/resource/authority/language/FRA"},
    }
    return {"head": {"vars": list(fields)}, "results": {"bindings": [fields]}}


class TestOfficialSourceDiscoveryCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.file = Path(self.directory.name) / "public-metadata.json"

    def run_case(self, source: str, data: object, options: list[str], *, expected: int) -> dict[str, object]:
        raw = json.dumps(data).encode()
        self.file.write_bytes(raw)
        proc = self.invoke(source, self.file, hashlib.sha256(raw).hexdigest(), options)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertNotIn(CASE_SENTINEL, proc.stdout)
        output = json.loads(proc.stdout)
        self.assertIs(output["verified"], False)
        self.assertIs(output["origin_authenticated"], False)
        self.assertIs(output["network_used"], False)
        self.assertEqual(output["edition"], "NOT_ESTABLISHED")
        return output

    @staticmethod
    def invoke(source: str, capture: Path, digest: str, opts: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.inspect_source_discovery",
                source,
                "--capture",
                str(capture),
                "--sha256",
                digest,
                *opts,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def test_scoped_concourt_lookup_and_repeat(self) -> None:
        first = self.run_case(COURT, court_sample(), OPTS, expected=0)
        self.assertEqual(first["status"], "RESEARCH_ONLY")
        self.assertEqual(first, self.run_case(COURT, court_sample(), OPTS, expected=0))
        result = first["result"]
        self.assertIsInstance(result, dict)
        assert isinstance(result, dict)
        self.assertEqual(result["judgment"]["ecli"], "ECLI:BE:GHCC:1985:ARR.007")

    def test_empty_or_wrong_language_does_not_find_a_judgment(self) -> None:
        other = self.run_case(COURT, court_sample(), [x if x != "7" else "8" for x in OPTS], expected=2)
        self.assertEqual(other["status"], "NOT_FOUND")
        lang = self.run_case(COURT, court_sample(), [x if x != "fr" else "nl" for x in OPTS], expected=2)
        self.assertEqual(lang["status"], "NOT_EXAMINED")

    def test_duplicate_identity_is_not_success(self) -> None:
        self.assertEqual(self.run_case(COURT, court_sample() * 2, OPTS, expected=2)["status"], "AMBIGUOUS")

    def test_cellar_original_work_not_legal_version(self) -> None:
        output = self.run_case(
            CELLAR,
            cellar_sample(),
            [
                "--language",
                "fr",
                "--celex",
                "32012R1215",
                "--source-url",
                SPARQL,
            ],
            expected=0,
        )
        self.assertEqual(output["status"], "RESEARCH_ONLY")
        result = output["result"]
        assert isinstance(result, dict)
        self.assertEqual(result["work_uri"], WORK)
        self.assertIsNone(result["effective_date"])

    def test_cross_publisher_or_lookalike_does_not_fall_back(self) -> None:
        for bad_url in ("https://example.test/?" + CASE_SENTINEL, SPARQL, ANNUAL + "&year=1986"):
            with self.subTest(bad_url=bad_url):
                output = self.run_case(COURT, court_sample(), [*OPTS[:-1], bad_url], expected=2)
                self.assertEqual(output["status"], "NOT_EXAMINED")
        output = self.run_case(
            CELLAR,
            court_sample(),
            [
                "--language",
                "fr",
                "--celex",
                "32012R1215",
                "--source-url",
                SPARQL,
            ],
            expected=2,
        )
        self.assertNotIn("result", output)

    def test_wrong_digest_directory_oversized_and_missing_file(self) -> None:
        self.file.write_bytes(b"[]")
        for path, digest in (
            (self.file, "0" * 64),
            (Path(self.directory.name), "0" * 64),
            (self.file.with_name(CASE_SENTINEL), "0" * 64),
            (self.file, "bad"),
        ):
            with self.subTest(digest=digest, path=path):
                p = self.invoke(COURT, path, digest, OPTS)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(p.stderr, "")
                self.assertNotIn(CASE_SENTINEL, p.stdout)
                self.assertNotIn(str(path), p.stdout)
                self.assertEqual(json.loads(p.stdout)["reason_code"], "capture_unavailable_or_pin_mismatch")
        with self.file.open("wb") as stream:
            stream.truncate(8 * 1024 * 1024 + 1)
        p = self.invoke(COURT, self.file, "0" * 64, OPTS)
        self.assertEqual(json.loads(p.stdout)["reason_code"], "capture_unavailable_or_pin_mismatch")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO test is POSIX-specific")
    def test_fifo_rejected_without_reader_hang(self) -> None:
        os.mkfifo(self.file)
        proc = self.invoke(COURT, self.file, "0" * 64, OPTS)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)["reason_code"], "capture_unavailable_or_pin_mismatch")

    def test_leaf_symlink_rejected_even_when_target_pin_matches(self) -> None:
        target = self.file.with_name("permitted.json")
        raw = json.dumps(court_sample()).encode()
        target.write_bytes(raw)
        try:
            self.file.symlink_to(target)
        except OSError:
            self.skipTest("symlink not available to test user")
        p = self.invoke(COURT, self.file, hashlib.sha256(raw).hexdigest(), OPTS)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("result", json.loads(p.stdout))

    def test_consumer_rejects_an_accidental_verdict_or_unknown_state(self) -> None:
        raw = b"{}"
        self.file.write_bytes(raw)
        args = [COURT, "--capture", str(self.file), "--sha256", hashlib.sha256(raw).hexdigest(), *OPTS]
        for extra in ({"verified": True}, {"edition": "CURRENT"}, {"status": "APPROVED"}):
            result = {"status": "CANDIDATE", "edition": "NOT_ESTABLISHED", "verified": False}
            result.update(extra)
            stream = StringIO()
            with (
                patch.object(inspect_source_discovery, "_inspect", return_value=result),
                redirect_stdout(stream),
            ):
                self.assertEqual(inspect_source_discovery.main(args), 2)
            self.assertNotIn("result", json.loads(stream.getvalue()))

    def test_malformed_argument_cannot_print_matter_or_local_path(self) -> None:
        p = self.invoke(COURT, self.file, "0" * 64, [*OPTS, "--dossier", CASE_SENTINEL])
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(CASE_SENTINEL, p.stderr + p.stdout)
        self.assertNotIn(str(self.file), p.stderr + p.stdout)
        self.assertEqual(json.loads(p.stderr)["reason_code"], "invalid_command_arguments")

    def test_tax_requires_act_as_well_as_language_and_article(self) -> None:
        path = ROOT / "docs/legal-sources/fisconet-history-observations.proposed.v1.json"
        digest = "62236da9f8e79ae9ad74ec681bf56e302ae0b390f65a39e95def806e12032d75"
        for act, lang, art, ok in (
            ("CIR92", "fr", "49", True),
            ("WIB92", "nl", "49", True),
            ("CIR92", "fr", "344", True),
            ("WIB92", "nl", "344", True),
            ("CIR92", "nl", "49", False),
            ("WIB92", "nl", "5", False),
        ):
            with self.subTest(act=act, language=lang, article=art):
                p = self.invoke(
                    "be-fisconet", path, digest, ["--act", act, "--language", lang, "--article", art]
                )
                self.assertEqual(p.returncode, 0 if ok else 2, p.stdout + p.stderr)
                output = json.loads(p.stdout)
                self.assertIs(output["verified"], False)
                if ok:
                    result = output["result"]
                    self.assertEqual(result["article"], art)
                    self.assertEqual(result["document_class"], "article_history_collection")
                    self.assertEqual(result["language"], lang)
                    self.assertNotIn("effective_date", result)
        p = self.invoke("be-fisconet", path, digest, ["--language", "fr", "--article", "49"])
        self.assertEqual(p.returncode, 2)

    def test_official_cellar_fr_and_nl_capture_through_real_command(self) -> None:
        fixtures = ROOT / "tests/fixtures/cellar"
        for filename, pin, celex, lang, expected_date in (
            (
                "brussels_ia_fr.live.json",
                "7f19d96d164611ad92880a588197a05b145de1a80a3f429564c99bde035c5fc5",
                "32012R1215",
                "fr",
                None,
            ),
            (
                "brussels_ia_2015_nl.live.json",
                "2674b92f222845912dd3663240be67e68c9c2a285467fd076410b339fc0abafc",
                "02012R1215-20150226",
                "nl",
                "2015-02-26",
            ),
        ):
            p = self.invoke(
                CELLAR,
                fixtures / filename,
                pin,
                ["--celex", celex, "--language", lang, "--source-url", SPARQL],
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            row = json.loads(p.stdout)
            self.assertEqual(row["capture_sha256"], pin)
            self.assertEqual(row["result"]["identifier_consolidation_date"], expected_date)
            self.assertIsNone(row["result"]["effective_date"])
            self.assertIs(row["result"]["article_verified"], False)

    def test_codex_public_version_edges_through_cli(self) -> None:
        from tests.test_codex_version_diagnostic import listing, packed

        self.file.write_bytes(packed(listing()))
        pin = "ea86fd90733f735945150b797bcef1caf6b36e3029e25e065f8bbde0bee5b549"
        url = "https://codex.opendata.api.vlaanderen.be/api/WetgevingArtikel/1249132/Versies"
        for day, expected_id in (
            ("2021-07-16", 1357216),
            ("2021-07-17", 1428903),
            ("2022-12-11", 1460388),
            ("2018-12-31", None),
            ("2026-12-26", None),
        ):
            p = self.invoke("be-vlaamse-codex", self.file, pin, ["--date", day, "--source-url", url])
            self.assertEqual(p.returncode, 0 if expected_id else 2, p.stdout + p.stderr)
            result = json.loads(p.stdout)["result"]
            self.assertEqual(result["article_version_id"], expected_id)
            self.assertIs(result["verified"], False)
            self.assertEqual(result["edition"], "NOT_ESTABLISHED")

    def test_metadata_results_cannot_be_loaded_as_stage13_authorization_or_registry(self) -> None:
        from application.litigation.legal_source_registry import RegistryError, SourceRegistry
        from infrastructure.legal_sources.discovery_research_locators import load_research_locators
        from tests.test_codex_version_diagnostic import listing, packed

        cases = [
            (COURT, json.dumps(court_sample()).encode(), OPTS),
            (
                CELLAR,
                json.dumps(cellar_sample()).encode(),
                ["--celex", "32012R1215", "--language", "fr", "--source-url", SPARQL],
            ),
            (
                "be-vlaamse-codex",
                packed(listing()),
                [
                    "--date",
                    "2021-07-17",
                    "--source-url",
                    "https://codex.opendata.api.vlaanderen.be/api/WetgevingArtikel/1249132/Versies",
                ],
            ),
            (
                "be-fisconet",
                (ROOT / "docs/legal-sources/fisconet-history-observations.proposed.v1.json").read_bytes(),
                ["--act", "WIB92", "--article", "49", "--language", "nl"],
            ),
        ]
        for source, raw, options in cases:
            with self.subTest(source=source):
                self.file.write_bytes(raw)
                p = self.invoke(source, self.file, hashlib.sha256(raw).hexdigest(), options)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                envelope = json.loads(p.stdout)
                for obj in (envelope, envelope["result"]):
                    serialized = json.dumps(obj).encode()
                    self.file.write_bytes(serialized)
                    self.assertIs(obj["verified"], False)
                    with self.assertRaises(RegistryError):
                        SourceRegistry.from_json(serialized.decode())
                    with self.assertRaises(ValueError):
                        load_research_locators(
                            self.file, expected_sha256=hashlib.sha256(serialized).hexdigest()
                        )

    def test_closed_adapter_projection_withholds_new_body_or_unreviewed_legal_fields(self) -> None:
        raw = json.dumps(court_sample()).encode()
        self.file.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        valid = json.loads(self.invoke(COURT, self.file, digest, OPTS).stdout)["result"]
        args = [COURT, "--capture", str(self.file), "--sha256", digest, *OPTS]
        for extra in (
            {"memo": CASE_SENTINEL},
            {"judgment": {**valid["judgment"], "party": CASE_SENTINEL}},
            {"judgment": {**valid["judgment"], "court": {"summary": CASE_SENTINEL}}},
            {"reason_code": "a free text reason mentioning " + CASE_SENTINEL},
        ):
            stream = StringIO()
            with (
                patch.object(inspect_source_discovery, "_inspect", return_value={**valid, **extra}),
                redirect_stdout(stream),
            ):
                self.assertEqual(inspect_source_discovery.main(args), 2)
            self.assertNotIn(CASE_SENTINEL, stream.getvalue())
            self.assertNotIn("result", json.loads(stream.getvalue()))

    def test_no_dossier_or_network_inputs(self) -> None:
        cmd = [sys.executable, "-m", "scripts.inspect_source_discovery", "--help"]
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=10, check=True)
        for option in ("--dossier", "--matter", "--approve", "--fetch", "--grant", "--download"):
            self.assertNotIn(option, p.stdout)


if __name__ == "__main__":
    unittest.main()
