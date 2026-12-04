"""Structural regression for the benchmark's revised reviewer rubric."""
import pytest

from application.litigation.legal_decision_contract import (
    SourceRelevanceUnclear,
    legal_decision_questions,
    parse_legal_decision_answers,
)


def test_questions_distinguish_rule_scope_from_factual_scope():
    questions = legal_decision_questions({"p1": "Record excerpt", "p2": "Context"})
    assert "normative rule" in questions["finding"]["criteria"]["possible_overstatement"]
    assert "subset" in questions["finding"]["criteria"]["possibly_unsupported"]
    assert "missing exception" in questions["anchor"]["instructions"]
    assert "limits of the evidence" in questions["anchor"]["instructions"]
    assert "confirms a faithful claim" in questions["direct_evidence"]["instructions"]
    assert "different transaction" in questions["direct_evidence"]["instructions"]
    assert set(questions["direct_evidence"]["criteria"]) == {"none", "p1", "p2"}


@pytest.mark.parametrize(
    ("finding", "anchor", "direct"),
    [
        ("possible_overstatement", "p1", "p2"),
        ("possibly_unsupported", "p1", "none"),
        ("no_issue_suggested", "none", "p1"),
        ("insufficient_context", "p2", "p2"),
    ],
)
def test_disagreement_or_missing_required_evidence_still_abstains(finding, anchor, direct):
    payload = {"answers": {
        question: {"type": "choice", "choice": value}
        for question, value in (("finding", finding), ("anchor", anchor), ("direct_evidence", direct))
    }}
    with pytest.raises(SourceRelevanceUnclear):
        parse_legal_decision_answers(payload, {"p1": "one", "p2": "two"})

@pytest.mark.parametrize("finding", ["no_issue_suggested", "possibly_unsupported", "possible_overstatement",
                                     "insufficient_context"])
def test_two_none_choices_are_not_a_verdict(finding):
    payload = {"answers": {
        "finding": {"type": "choice", "choice": finding},
        "anchor": {"type": "choice", "choice": "none"},
        "direct_evidence": {"type": "choice", "choice": "none"},
    }}
    assert parse_legal_decision_answers(payload, {"p1": "Unrelated source"}) == {
        "disposition": "insufficient_context", "source_option": "none",
    }
