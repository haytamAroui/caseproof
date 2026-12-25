"""Synthetic full-history fixture tests for the separate research importer."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from infrastructure.legal_sources.discovery_lexifina import HistoryImportError, import_native_history
from scripts.query_legal_discovery_history import query_artifact

PATH = "code-judiciaire/art-019.md"
MOVED = "code/judiciaire/art-0001-0499/art-019.md"
WORK = "loi/contrats-travail/art-037.md"
DUTCH = "wetboek/strafwetboek/art-001.md"


class NativeHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "--quiet")
        self.git("config", "user.name", "Synthetic Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write("LICENSE", "Synthetic test data.")
        self.write("data/paths.json", json.dumps({
            "paths": {"code-judiciaire": "code/judiciaire", "loi-contrats-travail": "loi/contrats-travail",
                      "strafwetboek": "wetboek/strafwetboek", "code-civil": "code/civil"},
        }))
        self.write("REPRODUCE.md", """| `code-judiciaire` | Code judiciaire (10 octobre 1967) | 3 | 2000-01-01 to 2026-01-01 |
| `loi-contrats-travail` | Loi relative aux contrats de travail (3 juillet 1978) | 2 | 2000-01-01 to 2026-01-01 |
| `strafwetboek` | Strafwetboek (8 juni 1867) | 1 | 2000-01-01 to 2026-01-01 |
- Code judiciaire (10 octobre 1967): 1 changes took effect retroactively: art-019 in force 2014-02-03, published 2014-05-15 (l-2014-02-28-25).
""")
        self.write(PATH, "FAKE_LAW_BODY_VERSION_1")
        self.write(WORK, "FAKE_EMPLOYMENT_BODY_VERSION_1")
        self.write(DUTCH, "FAKE_DUTCH_BODY")
        self.write("code/civil/art-5-073.md", "FAKE_CIVIL_BODY")
        self.first = self.commit("2000-01-01")
        self.write(PATH, "FAKE_LAW_BODY_VERSION_2")
        self.write(WORK, "FAKE_EMPLOYMENT_BODY_VERSION_2")
        self.second = self.commit("2014-05-15", "Published: 2014-05-15\nLaw: L 2014-02-28/25")
        (self.root / MOVED).parent.mkdir(parents=True)
        self.git("mv", PATH, MOVED)
        self.pin = self.commit("2026-01-01")

    def git(self, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_AUTHOR_DATE="2026-10-15T12:00:00+02:00", GIT_COMMITTER_DATE="2026-10-15T12:00:00+02:00",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        return subprocess.run(
            ["git", "-C", str(self.root), *args], env=env, text=True, capture_output=True, check=True,
        ).stdout.strip()

    def write(self, name: str, body: str) -> None:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")

    def commit(self, day: str, other: str = "") -> str:
        self.git("add", "--all")
        self.git("commit", "-qm", "Synthetic history\n\nIn-force: " + day + "\n" + other)
        return self.git("rev-parse", "HEAD")

    def test_native_history_versions_path_move_and_retroactive_abstention(self) -> None:
        index = import_native_history(self.root, pin=self.pin, synthetic=True)
        self.assertEqual(index.summary["pinned_article_files"], 4)
        self.assertEqual(index.summary["version_events"], 6)
        self.assertEqual(index.summary["exact_path_moves"], 1)
        old = index.lookup("code-judiciaire", "art-019", "fr", "2013-01-01")
        self.assertEqual(old["status"], "HISTORICAL_LEAD")
        lead = old["lead"]
        assert isinstance(lead, dict)
        self.assertEqual(lead["commit"], self.first)
        self.assertEqual(lead["path"], PATH)
        self.assertEqual(lead["raw_sha256"], hashlib.sha256(b"FAKE_LAW_BODY_VERSION_1").hexdigest())
        self.assertEqual(index.lookup("code-judiciaire", "art-019", "fr", "2014-03-01")["reason"],
                         "documented_retroactive_window")
        late = index.lookup("code-judiciaire", "art-019", "fr", "2015-01-01")
        self.assertEqual(late["status"], "HISTORICAL_LEAD")
        lead = late["lead"]
        assert isinstance(lead, dict)
        self.assertEqual(lead["commit"], self.second)
        self.assertEqual(lead["reported_publication"], "2014-05-15")
        self.assertEqual(lead["path"], PATH)
        self.assertEqual(late["edition"], "NOT_ESTABLISHED")
        self.assertIsNone(late["numac"])

    def test_beyond_civil_code_language_and_dates(self) -> None:
        index = import_native_history(self.root, pin=self.pin, synthetic=True)
        self.assertEqual(index.lookup("loi-contrats-travail", "art-037", "fr", "2015-01-01")["status"],
                         "HISTORICAL_LEAD")
        self.assertEqual(index.lookup("strafwetboek", "art-001", "nl", "2015-01-01")["status"],
                         "HISTORICAL_LEAD")
        self.assertEqual(index.lookup("code-judiciaire", "art-019", "nl", "2015-01-01")["reason"],
                         "historical_language_unavailable")
        self.assertEqual(index.lookup("code-civil", "art-5-073", "fr", "2015-01-01")["reason"],
                         "mirror_span_unknown")
        self.assertEqual(index.lookup("code-judiciaire", "art-019", "fr", None)["reason"],
                         "historical_date_required")
        self.assertEqual(index.lookup("code-judiciaire", "art-019", "fr", "1900-01-01")["reason"],
                         "outside_reported_mirror_span")

    def test_actual_pin_required_and_no_body_in_deterministic_artifact(self) -> None:
        with self.assertRaisesRegex(HistoryImportError, "unexpected_source_pin"):
            import_native_history(self.root, pin=self.pin)
        index = import_native_history(self.root, pin=self.pin, synthetic=True)
        packet = json.dumps(index.metadata(), sort_keys=True)
        self.assertEqual(index.source, "synthetic:test")
        self.assertNotIn("FAKE_LAW_BODY", packet)
        self.assertNotIn("FAKE_EMPLOYMENT_BODY", packet)
        self.write(MOVED, "UNPINNED_WORKTREE_BODY")
        self.commit("2027-01-01")
        second = import_native_history(self.root, pin=self.pin, synthetic=True)
        self.assertEqual(packet, json.dumps(second.metadata(), sort_keys=True))
        artifact = self.root / "fixture.json"
        artifact.write_text(packet)
        sha = hashlib.sha256(packet.encode()).hexdigest()
        # The real persisted-view command will not accept a synthetic packet.
        with self.assertRaisesRegex(HistoryImportError, "unexpected_research_artifact_identity"):
            query_artifact(artifact, expected_sha256=sha, source_act="code-judiciaire",
                           source_article="art-019", language="fr", requested_date="2015-01-01")
        with self.assertRaisesRegex(HistoryImportError, "research_artifact_hash_mismatch"):
            query_artifact(artifact, expected_sha256="0" * 64, source_act="code-judiciaire",
                           source_article="art-019", language="fr", requested_date="2015-01-01")

    def test_repeal_marker_never_returns_historical_text_as_current(self) -> None:
        self.write(WORK, "(Abrogé)\n")
        pin = self.commit("2020-01-01")
        index = import_native_history(self.root, pin=pin, synthetic=True)
        self.assertEqual(index.lookup("loi-contrats-travail", "art-037", "fr", "2021-01-01")["reason"],
                         "mirror_repeal_marker")
        self.assertEqual(index.lookup("loi-contrats-travail", "art-037", "fr", "2015-01-01")["status"],
                         "HISTORICAL_LEAD")


    def test_short_documented_penal_heading_is_not_ignored(self) -> None:
        doc = json.loads((self.root / "data/paths.json").read_text())
        doc["paths"]["code-penal"] = "code/penal"
        self.write("data/paths.json", json.dumps(doc))
        reproduction = (self.root / "REPRODUCE.md").read_text()
        self.write("REPRODUCE.md", reproduction +
                   "| `code-penal` | Code pénal (8 juin 1867) | 2 | 2000-01-01 to 2026-01-01 |\n"
                   "- Code pénal: 1 changes took effect retroactively: art-023 in force 2004-01-15, "
                   "published 2005-02-01 (l-2005-01-12-39).\n")
        self.write("code/penal/art-023.md", "FAKE_PENAL_BODY")
        pin = self.commit("2005-02-01")
        index = import_native_history(self.root, pin=pin, synthetic=True)
        self.assertEqual(index.summary["retroactive_notes_seen"], 2)
        result = index.lookup("code-penal", "art-023", "fr", "2004-03-01")
        self.assertEqual(result["reason"], "documented_retroactive_window")
