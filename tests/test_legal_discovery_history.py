"""Synthetic local Git fixtures; no downloaded texts, remote services or real legal verdicts."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

from infrastructure.legal_sources.discovery_history import (
    LEXIFINA_PIN,
    HistoricalBinding,
    HistoricalQuery,
    LexifinaHistory,
)

PATH = "code/judiciaire/art-019.md"
OLD = "code-judiciaire/art-019.md"
SCOPE = "- Code judiciaire (10 octobre 1967): bounded synthetic reconstruction.\n"
RETRO = (
    "- Code judiciaire (10 octobre 1967): 1 changes took effect retroactively: "
    "art-019 in force 2014-02-03, published 2014-05-15 (l-2014-02-28-25).\n"
)
QUERY = HistoricalQuery("belgium:code-judiciaire", "part-1", "19", "fr", date(2012, 1, 1))
BINDING = HistoricalBinding(
    QUERY.act, QUERY.subdivision, QUERY.article, QUERY.language, PATH, (OLD,), date(2026, 10, 15),
)


class HistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.repo = Path(self.directory.name).resolve()
        self.git("init", "--quiet")
        self.git("config", "user.name", "L 2007-01-02/01")
        self.git("config", "user.email", "fixture@example.invalid")

    def git(self, *args: str, day: str = "2026-01-01") -> str:
        env = {
            k: v for k, v in os.environ.items() if not k.startswith("GIT_")
        } | {
            "GIT_AUTHOR_DATE": f"{day}T12:00:00+01:00",
            "GIT_COMMITTER_DATE": f"{day}T12:00:00+01:00",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        }
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], env=env, check=True,
            text=True, capture_output=True,
        ).stdout.strip()

    def write(self, name: str, text: str) -> None:
        target = self.repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, day: str, *, trailer: str | None = None) -> str:
        self.git("add", "--all")
        message = f"synthetic amendment\n\nIn-force: {day}" if trailer is None else trailer
        # The author timestamp intentionally differs from the In-force date.
        self.git("commit", "-qm", message, day="2026-11-15")
        return self.git("rev-parse", "HEAD")

    def setup_history(self, *, provenance: str = SCOPE, rename: bool = True) -> tuple[str, str, str]:
        self.write("REPRODUCE.md", provenance)
        self.write(OLD if rename else PATH, "# Article 19\n\nSynthetic old wording PRIVATE_BODY_MARKER.\n")
        first = self.commit("2009-01-01")
        if rename:
            self.move()
            self.commit("2026-11-15", trailer="layout move only, no in-force date")
        self.write(PATH, "# Article 19\n\nSynthetic new wording PRIVATE_BODY_MARKER.\n")
        second = self.commit("2014-05-15")
        return first, second, self.git("rev-parse", "HEAD")

    def move(self) -> None:
        (self.repo / PATH).parent.mkdir(parents=True, exist_ok=True)
        self.git("mv", OLD, PATH)

    def adapter(
        self, pin: str, binding: HistoricalBinding = BINDING,
    ) -> LexifinaHistory:
        return LexifinaHistory(self.repo, [binding], pinned_commit=pin, synthetic=True)

    def test_exact_pinned_history_and_same_content_path_move(self) -> None:
        older, newer, pin = self.setup_history()
        self.write(PATH, "UNPINNED HEAD PRIVATE_BODY_MARKER")
        self.commit("2025-01-01")  # Must never affect the pinned answer.
        # Dirty worktree likewise cannot affect the pinned answer.
        self.write(PATH, "dirty text not even in Git")
        result = self.adapter(pin).lookup(QUERY)
        self.assertEqual(result.status, "HISTORICAL_LEAD")
        self.assertEqual(result.edition, "NOT_ESTABLISHED")
        assert result.lead is not None
        self.assertEqual(result.lead.repository, "synthetic:test")
        self.assertTrue(result.lead.synthetic)
        self.assertEqual(result.lead.history_commit, older)
        self.assertEqual(result.lead.article_path_at_commit, OLD)
        self.assertEqual(result.lead.article_blob_sha, self.git("rev-parse", f"{older}:{OLD}"))
        raw = b"# Article 19\n\nSynthetic old wording PRIVATE_BODY_MARKER.\n"
        self.assertEqual(result.lead.article_sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(result.lead.provenance_sha256, hashlib.sha256(SCOPE.encode()).hexdigest())
        self.assertEqual(result.lead.mirror_in_force_trailer, date(2009, 1, 1))
        self.assertTrue(result.lead.git_author_timestamp.startswith("2026-11-15"))
        self.assertNotIn("PRIVATE_BODY_MARKER", json.dumps(asdict(result), default=str))
        later = self.adapter(pin).lookup(replace(QUERY, requested_date=date(2020, 1, 1)))
        assert later.lead is not None
        self.assertEqual(later.lead.history_commit, newer)
        self.assertEqual(later.lead.article_path_at_commit, PATH)
        self.assertEqual(later.lead.pinned_commit, pin)
        self.assertEqual(later.lead.edition, "NOT_ESTABLISHED")

    def test_rename_requires_bound_prior_path(self) -> None:
        _, _, pin = self.setup_history()
        result = self.adapter(pin, replace(BINDING, previous_paths=())).lookup(QUERY)
        self.assertEqual(result.reason, "history_path_unbound")
        self.assertIsNone(result.lead)

    def test_retroactive_publication_boundary_is_not_edition(self) -> None:
        _, _, pin = self.setup_history(provenance=SCOPE + RETRO, rename=False)
        overlap = self.adapter(pin).lookup(replace(QUERY, requested_date=date(2014, 3, 1)))
        self.assertEqual(overlap.status, "AMBIGUOUS")
        self.assertEqual(overlap.reason, "retroactive_timing")
        self.assertIsNone(overlap.lead)
        assert overlap.timing is not None
        self.assertEqual(overlap.timing.reported_effective_date, date(2014, 2, 3))
        self.assertEqual(overlap.timing.reported_publication_date, date(2014, 5, 15))
        self.assertEqual(overlap.timing.amending_act_label, "l-2014-02-28-25")
        on_publication = self.adapter(pin).lookup(replace(QUERY, requested_date=date(2014, 5, 15)))
        self.assertEqual(on_publication.edition, "NOT_ESTABLISHED")
        assert on_publication.lead is not None
        self.assertEqual(on_publication.lead.mirror_in_force_trailer, date(2014, 5, 15))
        self.assertEqual(on_publication.lead.timing, overlap.timing)

    def test_source_reported_missing_wording_is_not_silently_selected(self) -> None:
        _, _, pin = self.setup_history(
            provenance=SCOPE + "- Code judiciaire (10 octobre 1967): retroactive wordings "
            "were replaced before or on their publication day and are not committed on their own: "
            "art-019 (2014-05-15, replaced 2014-02-03).\n", rename=False,
        )
        result = self.adapter(pin).lookup(QUERY)
        self.assertEqual(result.reason, "history_gap_reported")
        self.assertIsNone(result.lead)

    def test_missing_or_duplicate_in_force_trailer(self) -> None:
        self.setup_history(rename=False)
        self.write(PATH, "changed without note")
        pin = self.commit("2015-01-01", trailer="no trailer")
        self.assertEqual(self.adapter(pin).lookup(QUERY).reason, "history_missing_trailer")
        self.write(PATH, "changed with duplicate notes")
        pin = self.commit(
            "2016-01-01", trailer="amendment\n\nIn-force: 2016-01-01\nIn-force: 2016-01-01",
        )
        self.assertEqual(self.adapter(pin).lookup(QUERY).reason, "history_missing_trailer")

    def test_same_day_changed_content_is_not_arbitrarily_selected(self) -> None:
        self.setup_history(rename=False)
        self.write(PATH, "different on the same day")
        pin = self.commit("2014-05-15")
        self.assertEqual(self.adapter(pin).lookup(QUERY).reason, "history_ambiguous_dates")

    def test_no_current_text_fallback_or_language_substitution(self) -> None:
        _, _, pin = self.setup_history(rename=False)
        adapter = self.adapter(pin)
        cases = [
            (replace(QUERY, requested_date=None), "date_required"),
            (replace(QUERY, requested_date=date(1900, 1, 1)), "history_before_first_record"),
            (replace(QUERY, requested_date=date(2026, 12, 25)), "after_observed_snapshot"),
            (replace(QUERY, language="nl"), "historical_language_unavailable"),
            (replace(QUERY, article="99999"), "historical_binding_missing"),
            (replace(QUERY, act="belgium:code-civil", subdivision="book-6"), "adapter_not_built"),
        ]
        for query, reason in cases:
            with self.subTest(reason=reason):
                result = adapter.lookup(query)
                self.assertEqual(result.reason, reason)
                self.assertIsNone(result.lead)
                self.assertEqual(result.edition, "NOT_ESTABLISHED")

    def test_missing_history_pin_and_source_text(self) -> None:
        self.write("REPRODUCE.md", SCOPE)
        pin = self.commit("2009-01-01")
        self.assertEqual(self.adapter(pin).lookup(QUERY).reason, "history_not_found")
        self.assertEqual(self.adapter("0" * 40).lookup(QUERY).reason, "history_unavailable")
        self.write(PATH, "# Article 19\n\n[La source ne donne pas le texte en vigueur à cette date.]")
        pin = self.commit("2011-01-01")
        self.assertEqual(self.adapter(pin).lookup(QUERY).reason, "mirror_text_unavailable")

    def test_deleted_wording_no_current_fallback(self) -> None:
        self.setup_history(rename=False)
        self.git("rm", PATH)
        pin = self.commit("2015-01-01")
        self.assertEqual(
            self.adapter(pin).lookup(replace(QUERY, requested_date=date(2016, 1, 1))).reason,
            "mirror_article_absent",
        )
        self.assertEqual(self.adapter(pin).lookup(QUERY).status, "HISTORICAL_LEAD")

    def test_missing_provenance_and_shallow_history(self) -> None:
        _, _, pin = self.setup_history(rename=False)
        # Simulate incomplete locally available history metadata. No clone/fetch.
        (self.repo / ".git/shallow").write_text(pin + "\n", encoding="ascii")
        self.assertEqual(self.adapter(pin).lookup(QUERY).reason, "history_shallow")
        (self.repo / ".git/shallow").unlink()
        self.git("rm", "REPRODUCE.md")
        missing = self.commit("2015-01-01")
        self.assertEqual(self.adapter(missing).lookup(QUERY).reason, "history_provenance_missing")

    def test_publication_note_without_matching_history_is_not_used(self) -> None:
        _, _, pin = self.setup_history(
            provenance=(SCOPE + RETRO.replace("2014-05-15", "2014-06-15")), rename=False,
        )
        result = self.adapter(pin).lookup(replace(QUERY, requested_date=date(2015, 1, 1)))
        self.assertEqual(result.reason, "history_gap_reported")

    def test_same_provision_language_and_date_do_not_cross_to_another_book(self) -> None:
        self.write("REPRODUCE.md", "- Code civil (2019-): synthetic metadata.\n")
        path = "code/civil/livre-5/art-5-073.md"
        self.write(path, "# Article 5.73\n\nSynthetic contractual provision.\n")
        pin = self.commit("2023-01-01")
        binding = HistoricalBinding(
            "belgium:code-civil", "book-5", "5.73", "fr", path, (), date(2026, 10, 15),
        )
        query = HistoricalQuery(binding.act, binding.subdivision, binding.article, "fr", date(2024, 1, 1))
        adapter = LexifinaHistory(self.repo, [binding], pinned_commit=pin, synthetic=True)
        self.assertEqual(adapter.lookup(query).status, "HISTORICAL_LEAD")
        self.assertEqual(adapter.lookup(replace(query, subdivision="book-8")).reason, "historical_binding_missing")
        self.assertEqual(adapter.lookup(replace(query, language="nl")).reason, "historical_language_unavailable")

    def test_real_history_is_not_enabled_by_a_fixture_pin_or_unreviewed_real_pin(self) -> None:
        _, _, pin = self.setup_history(rename=False)
        with self.assertRaisesRegex(ValueError, "unexpected historical mirror pin"):
            LexifinaHistory(self.repo, [BINDING], pinned_commit=pin)
        with self.assertRaisesRegex(ValueError, "installation not configured"):
            LexifinaHistory(self.repo, [BINDING], pinned_commit=LEXIFINA_PIN)
        with self.assertRaisesRegex(ValueError, "cannot be a synthetic fixture"):
            LexifinaHistory(self.repo, [BINDING], pinned_commit=LEXIFINA_PIN, synthetic=True)

    def test_duplicate_identity_and_no_date_bound(self) -> None:
        _, _, pin = self.setup_history(rename=False)
        self.assertEqual(
            LexifinaHistory(self.repo, [BINDING, BINDING], pinned_commit=pin, synthetic=True).lookup(QUERY).reason,
            "historical_binding_ambiguous",
        )
        self.assertEqual(
            self.adapter(pin, replace(BINDING, observed_on=None)).lookup(QUERY).reason,
            "historical_snapshot_unknown",
        )

    def test_malformed_path_and_renumbering_refused(self) -> None:
        for path in ("../art-019.md", "untrusted:art-019.md", "code//art-019.md"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                replace(BINDING, path=path)
        with self.assertRaises(ValueError):
            replace(BINDING, previous_paths=("code-judiciaire/art-190.md",))
        with self.assertRaises(ValueError):
            replace(BINDING, path="code/civil/art-019.md")
        with self.assertRaises(ValueError):
            replace(BINDING, path="code/judiciaire/art-190.md")
        with self.assertRaises(ValueError):
            replace(BINDING, act="belgium:code-civil")


if __name__ == "__main__":
    unittest.main()
