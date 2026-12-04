from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.content_release import ContentRelease
from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import DossierStore, create_dossier_router
from apps.api.dossier_model_advisor import DossierModelAdvisor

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


def test_model_advisor_route_does_not_exist_without_host_composition() -> None:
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
