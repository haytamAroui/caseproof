"""Exercise the disposable Requesty stub using the real Decision-1 wire contract."""

from __future__ import annotations

from typing import Any

import pytest

from application.litigation.legal_decision_contract import RUBRIC_VERSION, RUBRIC_VERSION_V6
from apps.api.requesty_legal_review import DECISION_ENDPOINT, DOSSIER_EXTRACTOR_MODEL, provider_ports
from scripts.disposable_requesty_stub import _decision1_response


@pytest.mark.parametrize("rubric", [RUBRIC_VERSION, RUBRIC_VERSION_V6])
@pytest.mark.parametrize(
    ("claim", "options", "expected", "category"),
    [
        ("Article 8.5 du Code civil", {"p1": "Texte de la loi."}, "no_issue_suggested", "none_detected"),
        ("La pièce 1 établit un paiement.", {"p2": "Facture émise."}, "possibly_unsupported", "other_mismatch"),
        ("Sans preuve.", {}, "insufficient_context", "none_detected"),
    ],
)
def test_packaged_stub_answers_the_requested_rubric(
    rubric: str, claim: str, options: dict[str, str], expected: str, category: str,
) -> None:
    def post(_key: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
        assert url == DECISION_ENDPOINT
        reply = _decision1_response(body)
        answers, questions = reply["answers"], body["questions"]
        assert set(answers) == set(questions)
        for q, choice in answers.items():
            assert choice["choice"] in questions[q]["criteria"]
        if rubric == RUBRIC_VERSION_V6:
            assert answers["semantic_risk_category"]["choice"] == category
        else:
            assert "semantic_risk_category" not in answers
        return reply

    _, decide = provider_ports("synthetic-demo", DOSSIER_EXTRACTOR_MODEL, post=post, rubric_version=rubric)
    assert decide({"claim": claim, "source_options": options}) == {
        "disposition": expected, "source_option": next(iter(options), "none"),
    }


def test_packaged_signed_rubric_rejects_legacy_stub_reply() -> None:
    def legacy(_key: str, _url: str, body: dict[str, Any]) -> dict[str, Any]:
        reply = _decision1_response(body)
        del reply["answers"]["semantic_risk_category"]
        return reply

    _, decide = provider_ports("synthetic-demo", DOSSIER_EXTRACTOR_MODEL, post=legacy, rubric_version=RUBRIC_VERSION_V6)
    with pytest.raises(ValueError, match="malformed Decision answer"):
        decide({"claim": "Article 8.5", "source_options": {"p1": "Texte de la loi."}})
