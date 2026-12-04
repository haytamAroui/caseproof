from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.content_release import ContentRelease
from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import DossierStore, create_dossier_router
from apps.api.dossier_model_advisor import DossierModelAdvisor
from apps.api.requesty_legal_review import (
    CHAT_ENDPOINT,
    DECISION_ENDPOINT,
    DECISION_MODEL,
    DOSSIER_EXTRACTOR_MODEL,
    DOSSIER_REQUESTY_DESTINATION,
    make_requesty_dossier_advisor,
)

_REF = "law-" + "c" * 64
_SNAPSHOT = "a" * 64
_URL = f"/v2/matters/case/briefs/brief/dossier/snapshots/{_SNAPSHOT}/references/{_REF}/model-advisory"
_HEADERS = {"Authorization": "Bearer signed", "If-Match": f"snapshot_id:{_SNAPSHOT}"}
_ARTICLE = "Heading\nThe judge may grant an extension."
_DRAFT = "The judge must grant an extension."


class FixtureStore(DossierStore):
    def __init__(self) -> None:
        self.current = "brief"
        self.report = {
            "case_id": "case",
            "brief_id": "brief",
            "snapshot_hash": _SNAPSHOT,
            "findings": [{"reference_id": _REF, "finding_kind": "legal", "support": "not_assessed"}],
            "legal_check": {
                "corpus_pack_sha256": "b" * 64,
                "rows": [
                    {
                        "reference_id": _REF,
                        "draft_context": _DRAFT,
                        "draft_context_truncated": False,
                        "article_excerpt": _ARTICLE,
                        "article_excerpt_truncated": False,
                        "source_sha256": hashlib.sha256(_ARTICLE.encode()).hexdigest(),
                    }
                ],
            },
        }

    def reopen(self, bearer, case, brief, snapshot):  # type: ignore[no-untyped-def]
        assert (bearer, case, brief, snapshot) == ("signed", "case", "brief", _SNAPSHOT)
        return self.report, b"unchanged Word"

    def current_draft_version(self, bearer: str, case: str) -> str:
        return self.current


def make_client(store: FixtureStore, advisor: DossierModelAdvisor | None = None) -> TestClient:
    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def masked(_: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(create_dossier_router(store, model_advisor=advisor))
    return TestClient(app)


def test_model_advisor_route_does_not_exist_without_host_composition(monkeypatch) -> None:
    monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "fixture-only")
    monkeypatch.setenv("REQUESTY_API_KEY", "fixture-only")
    assert make_client(FixtureStore()).post(_URL, headers=_HEADERS).status_code == 404


def test_read_only_api_rechecks_consent_without_writing_the_dossier() -> None:
    import copy

    store = FixtureStore()
    before = copy.deepcopy(store.report)
    events = []
    consent = {"allowed": True}

    def release(bearer: str, case: str, brief: str, snapshot: str, reference: str, destination: str):
        assert reference == _REF
        events.append("grant")
        if not consent["allowed"]:
            return None
        return ContentRelease(
            case,
            brief,
            snapshot,
            destination,
            hashlib.sha256(bearer.encode()).hexdigest(),
            datetime.now(UTC) + timedelta(seconds=40),
            reference_id=reference,
        )

    def extract(data: dict[str, Any]) -> dict[str, Any]:
        events.append("extract")
        assert set(data) == {"draft_context"}
        return {"claim_quote": data["draft_context"]}

    def decide(data: dict[str, Any]) -> dict[str, Any]:
        events.append("decide")
        return {"disposition": "possible_overstatement", "source_option": "p2"}

    client = make_client(store, DossierModelAdvisor("fixture", release, extract, decide))
    assert client.post(_URL, headers={"Authorization": "Bearer signed"}).status_code == 412
    assert events == []
    available = client.get(_URL, headers=_HEADERS)
    assert available.status_code == 200 and available.headers["Cache-Control"] == "no-store"
    assert available.json() == {
        "schema": "caseproof-dossier-model-capability-v1",
        "snapshot_hash": _SNAPSHOT,
        "reference_id": _REF,
        "destination": "fixture",
        "available": True,
    }
    assert events == ["grant"]  # Checking availability never starts either model.
    events.clear()
    good = client.post(_URL, headers=_HEADERS)
    assert good.status_code == 200 and good.headers["Cache-Control"] == "no-store"
    assert good.json()["advisory"]["source_span"]["quote"] == _ARTICLE.splitlines()[1]
    assert good.json()["advisory"]["release_authorized"] is False
    assert events == ["grant", "grant", "extract", "grant", "decide", "grant"]
    assert store.report == before
    consent["allowed"] = False
    assert client.get(_URL, headers=_HEADERS).status_code == 404
    assert client.post(_URL, headers=_HEADERS).status_code == 404
    assert events.count("extract") == 1
    consent["allowed"] = True
    store.current = "corrected-version"
    assert client.get(_URL, headers=_HEADERS).status_code == 412
    assert client.post(_URL, headers=_HEADERS).status_code == 412
    assert events.count("extract") == 1

    store.current = "brief"
    row = store.report["legal_check"]["rows"][0]
    for flag in (True, None):
        if flag is None:
            row.pop("draft_context_truncated")
        else:
            row["draft_context_truncated"] = flag
        events.clear()
        assert client.get(_URL, headers=_HEADERS).json()["available"] is False
        assert client.post(_URL, headers=_HEADERS).json()["state"] == "not_evaluated"
        assert events == ["grant", "grant"]


def test_consent_revocation_after_extraction_blocks_verifier() -> None:
    events: list[str] = []
    active = True

    def issue(bearer: str, case: str, brief: str, snapshot: str, reference: str, destination: str):
        if not active:
            return None
        return ContentRelease(
            case,
            brief,
            snapshot,
            destination,
            hashlib.sha256(bearer.encode()).hexdigest(),
            datetime.now(UTC) + timedelta(seconds=40),
            reference_id=reference,
        )

    def extract(data: dict[str, Any]) -> dict[str, Any]:
        nonlocal active
        active = False
        events.append("extract")
        return {"claim_quote": data["draft_context"]}

    def decide(data: dict[str, Any]) -> dict[str, Any]:
        events.append("decide")
        return {}

    response = make_client(FixtureStore(), DossierModelAdvisor("fixture", issue, extract, decide)).post(
        _URL, headers=_HEADERS
    )
    assert response.status_code == 404
    assert events == ["extract"]


def test_missing_source_context_is_returned_without_verifier_or_report_write() -> None:
    from copy import deepcopy

    store = FixtureStore()
    row = store.report["legal_check"]["rows"][0]
    source = "L'annexe B n'est pas reproduite dans cet extrait."
    row.update(article_excerpt=source, source_sha256=hashlib.sha256(source.encode()).hexdigest())
    before = deepcopy(store.report)
    events = []

    def issue(bearer, case, brief, snapshot, reference, destination):
        return ContentRelease(
            case, brief, snapshot, destination, hashlib.sha256(bearer.encode()).hexdigest(),
            datetime.now(UTC) + timedelta(seconds=40),
            reference_id=reference,
        )

    def extract(data):
        events.append("extract")
        return {"claim_quote": data["draft_context"]}

    def decide(_):
        events.append("decide")
        return {"disposition": "possibly_unsupported", "source_option": "p1"}

    client = make_client(store, DossierModelAdvisor("fixture", issue, extract, decide))
    assert client.get(_URL, headers=_HEADERS).json()["available"]
    assert events == []
    response = client.post(_URL, headers=_HEADERS)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "schema": "caseproof-dossier-model-advisory-response-v1",
        "snapshot_hash": _SNAPSHOT,
        "reference_id": _REF,
        "state": "not_evaluated",
        "reason": "missing_source_context",
        "source_gap": {"kind": "annex", "source_span": {"start": 0, "end": len(source), "quote": source}},
    }
    assert events == ["extract"]
    assert store.report == before


@pytest.mark.parametrize(
    ("scenario", "expected_status", "expected_calls", "expected_budget", "expected_state"),
    [
        ("ok", 200, [CHAT_ENDPOINT, DECISION_ENDPOINT], ["extraction", "verification"], "advisory_only"),
        ("wrong_reference", 404, [], [], None),
        ("unbound_release", 404, [], [], None),
        ("no_consent", 404, [], [], None),
        ("deny_extraction", 200, [], ["extraction"], "not_evaluated"),
        ("deny_verification", 200, [CHAT_ENDPOINT], ["extraction", "verification"], "not_evaluated"),
        ("revoke_on_reserve", 404, [], ["extraction"], None),
    ],
)
def test_requesty_dossier_route_requires_reference_consent_and_budget(
    scenario, expected_status, expected_calls, expected_budget, expected_state,
) -> None:
    store = FixtureStore()
    calls = []
    reservations = []
    revoked = False

    def issue(bearer, case, brief, snapshot, reference, destination):
        assert destination == DOSSIER_REQUESTY_DESTINATION
        assert reference == _REF
        if revoked or scenario == "no_consent":
            return None
        scoped_ref = "law-other" if scenario == "wrong_reference" else (
            None if scenario == "unbound_release" else reference
        )
        return ContentRelease(
            case, brief, snapshot, destination, hashlib.sha256(bearer.encode()).hexdigest(),
            datetime.now(UTC) + timedelta(seconds=40), reference_id=scoped_ref,
        )

    def reserve(grant, stage):
        nonlocal revoked
        assert (grant.case_id, grant.brief_id, grant.snapshot_hash, grant.reference_id) == (
            "case", "brief", _SNAPSHOT, _REF,
        )
        reservations.append(stage)
        if scenario == "revoke_on_reserve":
            revoked = True
        return scenario != f"deny_{stage}"

    def post(key, url, payload):
        assert key == "fixture-only"
        assert not any(term in json.dumps(payload) for term in (key, "_SNAPSHOT", _REF, _SNAPSHOT, "Bearer signed"))
        calls.append(url)
        if url == CHAT_ENDPOINT:
            assert payload["model"] == DOSSIER_EXTRACTOR_MODEL
            assert set(json.loads(payload["messages"][1]["content"])) == {"draft_context"}
            assert _ARTICLE not in json.dumps(payload)
            return {"choices": [{"message": {"content": json.dumps({"claim_quote": _DRAFT})}}]}
        assert url == DECISION_ENDPOINT
        assert payload["model"] == DECISION_MODEL
        assert set(payload["state"]) == {"draft_claim", "draft_context", "article_text", "source_options"}
        assert payload["state"]["article_text"] == _ARTICLE
        return {"answers": {
            "finding": {"type": "choice", "choice": "possible_overstatement"},
            "anchor": {"type": "choice", "choice": "p2"},
            "direct_evidence": {"type": "choice", "choice": "p2"},
        }}

    advisor = make_requesty_dossier_advisor(
        api_key="fixture-only", issue_release=issue, reserve_call=reserve, post=post,
    )
    client = make_client(store, advisor)
    ready = client.get(_URL, headers=_HEADERS)
    assert ready.status_code == (404 if scenario in {"wrong_reference", "unbound_release", "no_consent"} else 200)
    assert calls == reservations == []
    assert client.post(_URL, headers={"Authorization": "Bearer signed"}).status_code == 412
    assert calls == reservations == []
    result = client.post(_URL, headers=_HEADERS)
    assert result.status_code == expected_status
    if expected_state is not None:
        assert result.json()["state"] == expected_state
    assert calls == expected_calls
    assert reservations == expected_budget
    assert store.report["findings"][0]["support"] == "not_assessed"


def test_requesty_factory_requires_a_budget_hook_and_rejects_malformed_secret() -> None:
    with pytest.raises(ValueError, match="atomic budget"):
        make_requesty_dossier_advisor(api_key="fixture-only", issue_release=lambda *_: None, reserve_call=None)
    with pytest.raises(ValueError, match="API key"):
        make_requesty_dossier_advisor(
            api_key="bad key", issue_release=lambda *_: None, reserve_call=lambda *_: True,
        )
