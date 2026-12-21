"""Offline replay controls. No model predictions or network access."""
from typing import Any
from unittest import TestCase

from application.litigation.legal_decision_contract import RUBRIC_VERSION, legal_decision_questions
from scripts.neutral_decision_benchmark import (
    STRATIFIED_50_IDS,
    STRATIFIED_50_SELECTION_NAME,
    cases,
    fingerprint,
    main,
    mapping,
    model_input,
    score,
    select_cases,
    summarize,
)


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

    def test_pinned_50_case_selection_enforces_strict_completeness(self) -> None:
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        all_cases = cases()
        selected = select_cases(all_cases, STRATIFIED_50_SELECTION_NAME)
        self.assertEqual(len(selected), 50)
        self.assertEqual(len(set(STRATIFIED_50_IDS)), 50)
        self.assertEqual(sum(c["language"] == "fr" for c in selected), 25)
        self.assertEqual(sum(c["language"] == "nl" for c in selected), 25)

        full_replay = {c["case_id"]: replay(c, "no_issue_suggested", "p1") for c in selected}
        with TemporaryDirectory() as tmp:
            ok_path = Path(tmp) / "ok50.json"
            ok_path.write_text(json.dumps(full_replay), encoding="utf-8")
            main([str(ok_path), "--selection", STRATIFIED_50_SELECTION_NAME])

            # Default all-100 MUST fail on a 50-case file
            with self.assertRaises(SystemExit) as exc_100:
                main([str(ok_path)])
            self.assertEqual(exc_100.exception.code, 1)

            # Missing 1 case inside stratified-50-v5 MUST fail
            incomplete = dict(full_replay)
            incomplete.pop(STRATIFIED_50_IDS[0])
            miss_path = Path(tmp) / "miss49.json"
            miss_path.write_text(json.dumps(incomplete), encoding="utf-8")
            with self.assertRaises(SystemExit) as exc_49:
                main([str(miss_path), "--selection", STRATIFIED_50_SELECTION_NAME])
            self.assertEqual(exc_49.exception.code, 1)

            # Extra case outside stratified-50-v5 MUST fail
            extra_case = next(c for c in all_cases if c["case_id"] not in set(STRATIFIED_50_IDS))
            extra_replay = dict(full_replay)
            extra_replay[extra_case["case_id"]] = replay(extra_case, "no_issue_suggested", "p1")
            extra_path = Path(tmp) / "extra51.json"
            extra_path.write_text(json.dumps(extra_replay), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid replay IDs"):
                main([str(extra_path), "--selection", STRATIFIED_50_SELECTION_NAME])
