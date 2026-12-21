"""Offline replay controls. No model predictions or network access."""
from typing import Any
from unittest import TestCase

from application.litigation.legal_decision_contract import RUBRIC_VERSION, legal_decision_questions
from scripts.neutral_decision_benchmark import cases, fingerprint, mapping, model_input, score, summarize


def replay(c: dict[str, Any], finding: str, source: str, direct: str | None = None) -> dict[str, Any]:
    choices = {"finding": finding, "anchor": source, "direct_evidence": direct or source}
    return {"input_sha256": fingerprint(c), "result": {"answers": {
        k: {"type": "choice", "choice": v} for k, v in choices.items()
    }}}


class NeutralReplayTests(TestCase):
    def test_rubric(self) -> None:
        self.assertEqual(RUBRIC_VERSION, "legal-finding-v5")
        q = legal_decision_questions({"p1": "§ 1"})
        self.assertIn("No express denial", q["finding"]["criteria"]["possibly_unsupported"])
        self.assertIn("earlier step", q["direct_evidence"]["instructions"])
        self.assertIn("affirmative support", q["finding"]["instructions"])

    def test_round_trip_all_labels_without_leaking_them(self) -> None:
        positions = set()
        rows = []
        for c in cases():
            data = model_input(c)
            self.assertEqual(set(data), {"claim_quote", "source_options", "source_paragraphs"})
            self.assertEqual(data, model_input(dict(c, source_options={}, decision1_expected={})))
            self.assertTrue(all(v == f"§ {k[1:]}" for k, v in data["source_options"].items()))
            reverse = {v: k for k, v in mapping(c).items()}
            positions.add(reverse["p2"])
            gold = c["decision1_expected"]
            key = reverse.get(gold["source_option"], "none")
            record = replay(c, gold["disposition"], key)
            rows.append(score(c, c["deterministic_expected"], record))
        self.assertEqual(len(positions), 3)
        self.assertEqual(summarize(rows)["exact"], 100)

    def test_warning_survives_false_clear(self) -> None:
        c = cases()[0]
        record = replay(c, "no_issue_suggested", "p1")
        for state in ("cue_detected", "FAIL", "status_mismatch", "candidate_difference", "conflict_detected"):
            row = score(c, state, record)
            self.assertTrue(row["ai_false_clear"])
            self.assertFalse(row["unflagged_false_clear"])
            self.assertEqual(row["queue"], "engine_warning")
        self.assertTrue(score(c, "not_assessed_by_deterministic", record)["unflagged_false_clear"])
        self.assertEqual(score(c, "UNVERIFIED", record)["queue"], "engine_unresolved")

    def test_unresolved_and_stale_answers(self) -> None:
        c = cases()[0]
        for record in (None, replay(c, "no_issue_suggested", "none"),
                       replay(c, "possibly_unsupported", "p1", "p2"), replay(c, "invalid", "p1")):
            self.assertEqual(score(c, "PASS", record)["queue"], "semantic_unresolved")
        with self.assertRaises(ValueError):
            score(c, "PASS", {"input_sha256": "stale"})
