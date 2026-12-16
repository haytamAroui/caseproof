"""Contract tests with fake transport, not measured provider accuracy."""

from __future__ import annotations

import json
from typing import Any

import pytest

from application.litigation.legal_model_pipeline import run_legal_review
from application.litigation.legal_model_review import LegalReviewInput
from apps.api import requesty_legal_review
from apps.api.requesty_legal_review import CHAT_ENDPOINT as _CHAT
from apps.api.requesty_legal_review import DECISION_ENDPOINT as _DECISION
from apps.api.requesty_legal_review import DECISION_MODEL as _DECISION_MODEL
from apps.api.requesty_legal_review import provider_ports
from scripts.run_legal_review_benchmark import FIXTURES, run_fixtures


def context() -> LegalReviewInput:
    return LegalReviewInput(
        "case",
        "brief",
        "a" * 64,
        "law-1",
        "The judge must grant an extension.",
        "General context.\nThe judge may grant an extension if the condition is met.",
        "b" * 64,
        "c" * 64,
        "test",
    )


def test_decision_is_grounded_in_the_paragraph_it_selects() -> None:
    def extract(data: dict[str, Any]) -> dict[str, Any]:
        assert set(data) == {"draft_context"}
        return {"claim_quote": data["draft_context"]}

    def decide(data: dict[str, Any]) -> dict[str, Any]:
        assert data["article_text"].startswith("General context.\n")
        assert "disposition" not in data and "bearer" not in data
        assert data["source_options"]["p2"].startswith("The judge may")
        return {"disposition": "possible_overstatement", "source_option": "p2"}

    result = run_legal_review(context(), extract=extract, decide=decide)
    a = result["advisory"]
    assert a["source_span"]["start"] == len("General context.\n")
    assert a["source_span"]["quote"].startswith("The judge may")
    assert a["legal_support_verified"] is False
    assert a["release_authorized"] is False


def test_bad_extraction_stops_before_decision() -> None:
    def unreachable(_: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("No paid verification call without exact anchor")

    out = run_legal_review(context(), extract=lambda _: {"claim_quote": "invented"}, decide=unreachable)
    assert out == {"state": "not_evaluated", "reason": "invalid_draft_anchor"}


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ({"disposition": "possible_overstatement", "source_option": "p99"}, "invalid_source_anchor"),
        ({"disposition": "insufficient_context", "source_option": "none"}, "insufficient_context"),
        ({"disposition": "insufficient_context", "source_option": "p1"}, "invalid_verifier_response"),
        ({"disposition": "certified", "source_option": "p2"}, "invalid_verifier_response"),
        (
            {"disposition": "no_issue_suggested", "source_option": "p2", "approval": True},
            "invalid_verifier_response",
        ),
    ],
)
def test_invalid_or_unanchored_verifier_outputs_are_not_results(
    response: dict[str, str], reason: str
) -> None:
    out = run_legal_review(
        context(),
        extract=lambda d: {"claim_quote": d["draft_context"]},
        decide=lambda _: response,
    )
    assert out == {"state": "not_evaluated", "reason": reason}


def test_public_benchmark_exercises_both_provider_contracts() -> None:
    calls: list[str] = []

    def fixture_post(key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert key == "fixture-only"
        calls.append(url)
        if url == _CHAT:
            assert payload["response_format"] == {"type": "json_object"}
            # Azure rejects JSON mode unless a message explicitly mentions JSON.
            assert "json" in payload["messages"][0]["content"].casefold()
            data = json.loads(payload["messages"][1]["content"])
            assert set(data) == {"draft_context"}
            return {"choices": [{"message": {"content": json.dumps({"claim_quote": data["draft_context"]})}}]}
        assert url == _DECISION and payload["model"] == _DECISION_MODEL
        state = payload["state"]
        fixture = next(f for f in FIXTURES if f.draft == state["draft_claim"])
        expected_paragraph = list(state["source_options"])[-1]
        return {
            "answers": {
                "finding": {"type": "choice", "choice": fixture.expected},
                "anchor": {"type": "choice", "choice": expected_paragraph},
                "direct_evidence": {"type": "choice", "choice": expected_paragraph},
            }
        }

    extract, decide = provider_ports("fixture-only", "azure/example@francecentral", post=fixture_post)
    report = run_fixtures(extract, decide)
    assert calls == [_CHAT, _DECISION] * len(FIXTURES)
    assert report["match_count"] == len(FIXTURES)
    assert {row["language"] for row in report["rows"]} == {"fr", "nl"}
    assert report["release_authorized"] is False
    assert all(
        row["draft_anchor_matches_gold"] and row["source_anchor_matches_gold"] for row in report["rows"]
    )


@pytest.mark.parametrize("model", ["", "other/region", "azure/example@eastus", _DECISION_MODEL])
def test_extractor_configuration_does_not_bypass_model_boundary(model: str) -> None:
    with pytest.raises(ValueError):
        provider_ports("fixture-only", model)


def test_cli_refuses_to_open_transport_without_all_opt_ins(monkeypatch, capsys) -> None:
    from scripts import run_legal_review_benchmark as benchmark

    monkeypatch.delenv("CASEPROOF_LIVE_LEGAL_BENCHMARK", raising=False)
    monkeypatch.delenv("CASEPROOF_BENCH_REQUESTY_KEY", raising=False)
    monkeypatch.setattr("sys.argv", ["benchmark", "--authorize-billable-calls", "12"])

    def unreachable(*args: object, **kwargs: object) -> None:
        pytest.fail("No network port should be initialized")

    monkeypatch.setattr(benchmark, "provider_ports", unreachable)
    for condition, expected_message in (
        (None, "environment opt-in"),
        ("YES", "must be configured"),
    ):
        if condition is not None:
            monkeypatch.setenv("CASEPROOF_LIVE_LEGAL_BENCHMARK", condition)
        with pytest.raises(SystemExit) as exc:
            benchmark.main()
        assert exc.value.code == 2
        message = capsys.readouterr().err
        assert ("Live benchmark disabled" in message) if condition is None else (expected_message in message)


@pytest.mark.parametrize(
    ("draft", "fragment"),
    [
        ("It is not true that the judge must grant an extension.", "the judge must grant an extension"),
        ("Le juge ne prolonge le d\u00e9lai que si la maladie est prouv\u00e9e.", "Le juge ne prolonge le d\u00e9lai"),
        ("De rechter kan de termijn verlengen, tenzij het verzoek te laat is.", "De rechter kan de termijn verlengen"),
    ],
)
def test_partial_draft_anchor_cannot_drop_qualifications(draft, fragment) -> None:
    from dataclasses import replace

    review = replace(context(), draft_context=draft)

    def unreachable(_: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("No paid verification call for a partial draft anchor")

    out = run_legal_review(review, extract=lambda _: {"claim_quote": fragment}, decide=unreachable)
    assert out == {"state": "not_evaluated", "reason": "invalid_draft_anchor"}


def test_full_anchor_preserves_context_and_codepoint_offsets() -> None:
    from dataclasses import replace

    passage = "The judge may grant an extension only if illness is established."
    review = replace(context(), draft_context="  " + passage + "\t")
    out = run_legal_review(
        review,
        extract=lambda _: {"claim_quote": passage},
        decide=lambda _: {"disposition": "no_issue_suggested", "source_option": "p2"},
    )
    assert out["advisory"]["draft_span"] == {"start": 2, "end": 2 + len(passage), "quote": passage}


@pytest.mark.parametrize("failure_stage", ["extraction", "decision"])
def test_benchmark_stops_at_first_http_error_without_printing_body(monkeypatch, failure_stage) -> None:
    from io import BytesIO
    from urllib.error import HTTPError


    calls: list[str] = []
    secret_body = BytesIO(b'{"error":"private test sentinel"}')

    class StubOpener:
        def open(self, request, timeout):
            stage = "extraction" if request.full_url == _CHAT else "decision"
            calls.append(stage)
            if stage == failure_stage:
                raise HTTPError(request.full_url, 400, "private reason sentinel", {}, secret_body)
            data = json.loads(request.data)
            draft = json.loads(data["messages"][1]["content"])["draft_context"]
            return BytesIO(json.dumps({
                "choices": [{"message": {"content": json.dumps({"claim_quote": draft})}}],
            }).encode())

    monkeypatch.setattr(requesty_legal_review, "build_opener", lambda *_: StubOpener())
    extract, decide = provider_ports("fixture-only", "azure/example@francecentral")
    result = run_fixtures(extract, decide)
    assert secret_body.closed
    assert calls == (["extraction"] if failure_stage == "extraction" else ["extraction", "decision"])
    assert result["status"] == "blocked"
    assert result["blocked"] == {
        "stage": failure_stage,
        "reason": "provider_unavailable",
        "http_status": 400,
        "fixture_id": FIXTURES[0].name,
    }
    assert result["evaluated_count"] == 0
    assert result["match_count"] is None
    assert result["fixture_count"] == len(FIXTURES)
    assert result["not_run_count"] == len(FIXTURES) - 1
    assert result["provider_attempt_count"] == len(calls)
    assert "private" not in json.dumps(result["blocked"])


def test_challenge_suite_balanced_and_independent() -> None:
    from collections import Counter

    from scripts.run_legal_review_benchmark import CHALLENGE_FIXTURES

    assert len({f.name for f in (*FIXTURES, *CHALLENGE_FIXTURES)}) == 18
    assert {f.draft for f in FIXTURES}.isdisjoint(f.draft for f in CHALLENGE_FIXTURES)
    assert Counter(f.lang for f in CHALLENGE_FIXTURES) == {"fr": 6, "nl": 6}
    assert Counter(f.expected for f in CHALLENGE_FIXTURES) == {
        "possible_overstatement": 3,
        "possibly_unsupported": 3,
        "no_issue_suggested": 3,
        "insufficient_context": 3,
    }
    for f in CHALLENGE_FIXTURES:
        if f.source_paragraph is None:
            assert f.expected == "insufficient_context"
        else:
            assert 0 <= f.source_paragraph < len(f.article.splitlines())
        assert len(f.draft) <= 1000 and len(f.article) <= 1800


@pytest.mark.parametrize("wrong_anchor", [False, True])
def test_challenge_scores_gold_paragraphs_and_distinguishes_abstention(wrong_anchor) -> None:
    from scripts.run_legal_review_benchmark import CHALLENGE_FIXTURES

    calls = []

    def fixture_post(key, url, payload):
        calls.append(url)
        if url == _CHAT:
            data = json.loads(payload["messages"][1]["content"])
            assert set(data) == {"draft_context"}
            return {"choices": [{"message": {"content": json.dumps({"claim_quote": data["draft_context"]})}}]}
        assert url == _DECISION
        state = payload["state"]
        assert set(state) == {"draft_claim", "draft_context", "article_text", "source_options"}
        row = next(f for f in CHALLENGE_FIXTURES if f.draft == state["draft_claim"])
        if row.source_paragraph is None:
            option = "p1" if wrong_anchor else "none"
        else:
            assert row.source_paragraph >= 0
            option = f"p{row.source_paragraph + 1}"
            if wrong_anchor and row.source_paragraph == 0:
                option = "p2"
        return {
            "answers": {
                "finding": {"type": "choice", "choice": row.expected},
                "anchor": {"type": "choice", "choice": option},
                "direct_evidence": {"type": "choice", "choice": option},
            }
        }

    extract, decide = provider_ports("fixture-only", "azure/example@francecentral", post=fixture_post)
    report = run_fixtures(extract, decide, suite="challenge-v1")
    assert report["suite"] == "challenge-v1" and report["source"] is None
    assert report["decision_rubric"] == "legal-finding-v4"
    assert report["provider_attempt_count"] == 18
    assert calls == [_CHAT, _DECISION] * 9
    assert report["status"] == "completed" and report["evaluated_count"] == 12
    assert report["release_authorized"] is False
    assert (report["match_count"] < 12 if wrong_anchor else report["match_count"] == 12)
    abstentions = [row for row in report["rows"] if row["expected"] == "insufficient_context"]
    assert all(row["passed"] and row["abstention_origin"] == "coverage_check" for row in abstentions)
    assert all(row["draft_anchor_matches_gold"] is None for row in abstentions)
    assert [row["result"]["source_gap"]["kind"] for row in abstentions] == ["annex", "receipt", "definition"]


def test_challenge_cli_rejects_smoke_call_budget_before_provider_setup(monkeypatch, capsys) -> None:
    from scripts import run_legal_review_benchmark as benchmark

    monkeypatch.setenv("CASEPROOF_LIVE_LEGAL_BENCHMARK", "YES")
    monkeypatch.setattr("sys.argv", ["benchmark", "--suite", "challenge-v1", "--authorize-billable-calls", "12"])

    def unreachable(*args, **kwargs):
        pytest.fail("A smoke budget must not authorize the 24-call suite")

    monkeypatch.setattr(benchmark, "provider_ports", unreachable)
    with pytest.raises(SystemExit) as exc:
        benchmark.main()
    assert exc.value.code == 2
    assert "--authorize-billable-calls 24" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Pour la qualification, l'annexe II n'est pas fournie dans ce passage.", "annex"),
        ("Het ontvangstbewijs ontbreekt in het uittreksel.", "receipt"),
        ("De bijlage, die niet is opgenomen in dit fragment, vermeldt het bedrag niet.", "annex"),
        ("La d\u00e9finition n'est pas reproduite dans cet extrait.", "definition"),
    ],
)
def test_explicit_omission_is_anchored_and_skips_both_providers(text, kind) -> None:
    from dataclasses import replace

    prefix = "Titre introductif.\n"
    review = replace(context(), article_text=prefix + text)

    def unreachable(_: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("A proven coverage gap must not reach either provider")

    out = run_legal_review(review, extract=unreachable, decide=unreachable)
    assert out == {
        "state": "not_evaluated",
        "reason": "missing_source_context",
        "source_gap": {"kind": kind, "source_span": {"start": len(prefix), "end": len(prefix + text), "quote": text}},
    }


@pytest.mark.parametrize(
    "text",
    [
        "Le r\u00e9c\u00e9piss\u00e9 figure dans cet extrait. La date n'est pas reproduite dans ce passage.",
        "L'annexe B est mentionn\u00e9e dans le fragment. Aucun exemplaire sign\u00e9 ne figure au dossier.",
        "De bijlage is opgenomen in dit fragment.",
        "De bijlage die niet is opgenomen in het dossier wordt beschreven in dit fragment.",
        "Het ontvangstbewijs ontbreekt in het dossier.",
    ],
)
def test_ordinary_references_and_record_absence_are_not_extract_gaps(text) -> None:
    from dataclasses import replace

    review = replace(context(), article_text=text)
    out = run_legal_review(
        review,
        extract=lambda d: {"claim_quote": d["draft_context"]},
        decide=lambda _: {"disposition": "possibly_unsupported", "source_option": "p1"},
    )
    assert out["state"] == "advisory_only"


def test_verifier_disagreement_is_withheld_and_does_not_stop_benchmark() -> None:
    stages = []

    def fixture_post(key, url, payload):
        stages.append(url)
        if url == _CHAT:
            data = json.loads(payload["messages"][1]["content"])
            return {"choices": [{"message": {"content": json.dumps({"claim_quote": data["draft_context"]})}}]}
        assert url == _DECISION
        rules = payload["questions"]
        assert set(rules) == {"finding", "anchor", "direct_evidence"}
        assert "normative rule" in rules["finding"]["criteria"]["possible_overstatement"]
        assert "missing exception" in rules["anchor"]["instructions"]
        assert rules["anchor"]["criteria"] == rules["direct_evidence"]["criteria"]
        assert set(rules["direct_evidence"]["criteria"]) == {"none", "p1", "p2"}
        return {
            "answers": {
                "finding": {"type": "choice", "choice": "possible_overstatement"},
                "anchor": {"type": "choice", "choice": "p1"},
                "direct_evidence": {"type": "choice", "choice": "p2"},
            }
        }

    extract, decide = provider_ports("fixture-only", "azure/example@francecentral", post=fixture_post)
    # The seed Binche fixture uses two paragraphs; the model selecting different paragraphs is not an outage.
    first = run_legal_review(context(), extract=extract, decide=decide)
    assert first == {"state": "not_evaluated", "reason": "uncertain_source_relevance"}
    assert stages == [_CHAT, _DECISION]


def test_inconsistent_anchor_is_not_scored_as_success_or_provider_failure() -> None:
    from scripts.run_legal_review_benchmark import CHALLENGE_FIXTURES

    disputed = "fr-projet-confondu-avec-signature"

    def fixture_post(key, url, payload):
        if url == _CHAT:
            data = json.loads(payload["messages"][1]["content"])
            return {"choices": [{"message": {"content": json.dumps({"claim_quote": data["draft_context"]})}}]}
        f = next(f for f in CHALLENGE_FIXTURES if f.draft == payload["state"]["draft_claim"])
        assert f.source_paragraph is not None
        gold = f"p{f.source_paragraph + 1}"
        return {"answers": {
            "finding": {"type": "choice", "choice": f.expected},
            "anchor": {"type": "choice", "choice": "p2" if f.name == disputed else gold},
            "direct_evidence": {"type": "choice", "choice": gold},
        }}

    extract, decide = provider_ports("fixture-only", "azure/example@francecentral", post=fixture_post)
    report = run_fixtures(extract, decide, suite="challenge-v1")
    row = next(r for r in report["rows"] if r["id"] == disputed)
    assert report["blocked"] is None and report["not_run_count"] == 0
    assert report["provider_attempt_count"] == 18
    assert report["evaluated_count"] == report["match_count"] == 11
    assert report["status"] == "incomplete"
    assert row["result"] == {"state": "not_evaluated", "reason": "uncertain_source_relevance"}
    assert row["passed"] is False
