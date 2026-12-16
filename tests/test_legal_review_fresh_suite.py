"""Check the frozen suite and its budget without using any provider."""
from collections import Counter

import pytest

from scripts import run_legal_review_benchmark as benchmark


def test_fresh_suite_is_distinct_balanced_and_has_explicit_anchor_labels():
    fixtures = benchmark.FRESH_FIXTURES
    previous = (*benchmark.FIXTURES, *benchmark.CHALLENGE_FIXTURES)
    assert len({item.name for item in fixtures}) == len({item.draft for item in fixtures}) == 12
    assert {item.name for item in fixtures}.isdisjoint(item.name for item in previous)
    assert {item.draft for item in fixtures}.isdisjoint(item.draft for item in previous)
    assert Counter(item.lang for item in fixtures) == {"fr": 6, "nl": 6}
    assert Counter(item.expected for item in fixtures) == {
        "possible_overstatement": 3,
        "possibly_unsupported": 3,
        "no_issue_suggested": 3,
        "insufficient_context": 3,
    }
    for item in fixtures:
        if item.expected == "insufficient_context":
            assert item.source_paragraph is None
        else:
            assert item.source_paragraph is not None
            assert 0 <= item.source_paragraph < len(item.article.splitlines())
        assert len(item.draft) <= 1000 and len(item.article) <= 1800


def test_fresh_suite_refuses_a_budget_for_the_default_smoke_suite(monkeypatch, capsys):
    monkeypatch.setenv("CASEPROOF_LIVE_LEGAL_BENCHMARK", "YES")
    monkeypatch.setattr("sys.argv", ["benchmark", "--suite", "fresh-v1", "--authorize-billable-calls", "12"])

    def unreachable(*args, **kwargs):
        pytest.fail("A smoke budget must not authorize this suite")

    monkeypatch.setattr(benchmark, "provider_ports", unreachable)
    with pytest.raises(SystemExit) as exc:
        benchmark.main()
    assert exc.value.code == 2
    assert "--authorize-billable-calls 24" in capsys.readouterr().err
