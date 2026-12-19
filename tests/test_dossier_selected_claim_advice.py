"""Law and exhibit advisory must be attributable to the selected, frozen assertion only."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import create_dossier_router
from apps.api.dossier_model_advisor import DossierModelAdvisor
from apps.api.requesty_legal_review import DOSSIER_REQUESTY_DESTINATION
from apps.api.requesty_multipass_adapter import make_requesty_luna_multipass_advisor
from tests.test_luna_multipass_api import (
    _SNAP_V1,
    MultipassFixtureStore,
    _allow_release,
    _headers,
    _queue_url,
)

LAW = "Article 8.4"
CLAIM = LAW + " impose une remise écrite."
SECOND_LAW = "Article 8.5"
SECOND_CLAIM = SECOND_LAW + " fixe un délai de trente jours."
PARA = CLAIM + " " + SECOND_CLAIM
SOURCE = "Une demande écrite peut être déposée."
SECOND_SOURCE = "Un délai commence à la réception de la notification."


def _scenario(mode: str = "normal") -> tuple[TestClient, str, list[dict[str, Any]], list[str]]:
    store = MultipassFixtureStore([PARA])
    report = store.reports["brief-v1", _SNAP_V1]
    ref = "law-" + "a" * 64
    report["legal_check"]["rows"] = [{
        "region": "word/document.xml", "start": 0, "end": len(LAW), "citation": LAW,
        "reference_id": ref, "article": "8.4", "corpus_version": "test-version",
        "draft_context": PARA, "draft_context_truncated": False, "article_excerpt": SOURCE,
        "article_excerpt_truncated": False, "source_sha256": hashlib.sha256(SOURCE.encode()).hexdigest(),
        "status": "PASS", "reason": "article_exists_in_corpus_no_quotation_checked_claim_not_verified",
    }]
    report["findings"] = [{"finding_kind": "legal", "reference_id": ref}]
    leads = [{"paragraph_ordinal": 1, "exact_quote": CLAIM, "invoked_reference_raw": LAW, "claim_kind": "legal_reasoning"}]
    if mode == "second_claim":
        sibling_ref = "law-" + "b" * 64
        original = report["legal_check"]["rows"][0]
        report["legal_check"]["rows"].append({
            **original, "reference_id": sibling_ref, "article": "8.5", "citation": SECOND_LAW,
            "start": len(CLAIM) + 1, "end": len(CLAIM) + 1 + len(SECOND_LAW),
            "article_excerpt": SECOND_SOURCE, "source_sha256": hashlib.sha256(SECOND_SOURCE.encode()).hexdigest(),
        })
        report["findings"].append({"finding_kind": "legal", "reference_id": sibling_ref})
        leads.append({"paragraph_ordinal": 1, "exact_quote": SECOND_CLAIM, "invoked_reference_raw": SECOND_LAW,
                      "claim_kind": "legal_reasoning"})
    captured: list[dict[str, Any]] = []
    reservations: list[str] = []
    active = True

    def decide(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal active
        captured.append(payload)
        if mode == "timeout":
            raise TimeoutError("fixture-only")
        if mode == "revoked":
            active = False
        elif mode == "source_changed":
            report["legal_check"]["rows"][0]["article_excerpt"] = "Source modifiée."
        return {"source_option": "p1", "disposition": "possible_overstatement"}

    def grant(b: str, c: str, br: str, s: str, r: str, d: str) -> Any:
        if active and mode != "missing_selection_grant":
            return replace(_allow_release(b, c, br, s, d), reference_id=r)
        return None

    advisor = DossierModelAdvisor(
        destination=DOSSIER_REQUESTY_DESTINATION if mode != "other_destination" else "Other",
        issue_release=grant, extract=lambda _: pytest.fail("Luna already anchored the exact selection"),
        decide=decide, reserve_call=lambda _r, stage: reservations.append(stage) is None,
    )
    multipass = make_requesty_luna_multipass_advisor(
        api_key="fixture-only", issue_release=_allow_release, reserve_call=lambda *_: True,
        post=lambda *_: {"choices": [{"message": {"content": json.dumps({"claims": leads})}}]},
    )
    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def masked(_: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(create_dossier_router(store, model_advisor=advisor, luna_multipass_advisor=multipass))
    client = TestClient(app)
    queue = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False})
    assert queue.status_code == 200
    claims = queue.json()["claims"]
    assert len(claims) == (2 if mode == "second_claim" else 1)
    lead = claims[-1]
    return client, _queue_url().rsplit("/", 1)[0] + f"/claims/{lead['queue_item_id']}/model-advisory", captured, reservations


def test_law_advisory_carries_immutable_selected_item_and_source_only() -> None:
    client, url, requests, reservations = _scenario()
    assert client.post(url, headers={}, json={}).status_code != 200
    assert client.post(url, headers=_headers(), json={"exact_quote": "different"}).status_code == 422
    assert not requests
    res = client.post(url, headers=_headers(), json={})
    assert res.status_code == 200
    body = res.json()
    assert body["source_kind"] == "law" and body["reference_id"] == "law-" + "a" * 64
    nested = body["advisory"]
    assert nested["state"] == "advisory_only" and nested["advisory"]["reference_id"] == body["queue_item_id"]
    assert nested["advisory"]["draft_span"] == {"start": 0, "end": len(CLAIM), "quote": CLAIM}
    assert [(r["draft_context"], r["article_text"]) for r in requests] == [(CLAIM, SOURCE)]
    assert reservations == ["verification"]
    assert body["tier1_override_permitted"] is False
    assert client.post(url, headers=_headers(), json={}).json() == body
    assert len(requests) == 1 and reservations == ["verification"]


@pytest.mark.parametrize("mode", ["missing_selection_grant", "other_destination"])
def test_selected_route_without_matching_destination_and_release_costs_nothing(mode: str) -> None:
    client, url, requests, reservations = _scenario(mode)
    assert client.post(url, headers=_headers(), json={}).status_code == 404
    assert not requests and not reservations


@pytest.mark.parametrize(("mode", "status"), [("revoked", 404), ("source_changed", 412)])
def test_selected_result_is_not_delivered_after_consent_or_evidence_changes(mode: str, status: int) -> None:
    client, url, requests, reservations = _scenario(mode)
    res = client.post(url, headers=_headers(), json={})
    assert res.status_code == status and "possible_overstatement" not in res.text
    assert len(requests) == 1 and reservations == ["verification"]

def test_unknown_selected_verifier_outcome_is_not_dispatched_again() -> None:
    client, url, requests, reservations = _scenario("timeout")
    for _ in range(2):
        response = client.post(url, headers=_headers(), json={})
        assert response.status_code == 200 and response.json()["advisory"]["reason"] == "outcome_unknown"
    assert len(requests) == 1 and reservations == ["verification"]

def test_second_selection_in_same_paragraph_never_inherits_first_source_or_claim() -> None:
    client, url, requests, reservations = _scenario("second_claim")
    result = client.post(url, headers=_headers(), json={}).json()
    assert result["reference_id"] == "law-" + "b" * 64
    advisory = result["advisory"]["advisory"]
    assert advisory["draft_span"]["quote"] == SECOND_CLAIM and advisory["source_span"]["quote"] == SECOND_SOURCE
    assert [(r["draft_context"], r["article_text"]) for r in requests] == [(SECOND_CLAIM, SECOND_SOURCE)]
    assert reservations == ["verification"]
