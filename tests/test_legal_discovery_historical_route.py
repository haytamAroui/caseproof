"""Actual signed-route logic with synthetic Word, injected identity and local research ports.

No law is approved here. Negative cases exercise the HTTP display boundary
even when an injected research adapter does not cooperate with that boundary.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.legal_discovery_history import (
    HISTORY_SOURCE_COMMIT,
    HistoricalDisplayDenied,
    HistoricalIdentity,
    HistoricalMappingReceipt,
    HistoricalResearchResult,
    HistoricalVersionLead,
    ReviewedHistoricalBinding,
)
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_legal_discovery import bind_legal_discovery
from tests.test_legal_discovery_coverage_stage1 import (
    _HEADER,
    _PATH,
    _ROOT,
    _docx,
    _index,
    _report,
    _request_anchor,
    _SignedReader,
)

_DATE = "2021-06-07"
_CITE = "Article 848 du Code judiciaire, dans sa version du 7 juin 2021."


class _HistoricalPort:
    def __init__(self, mode: str = "normal"):
        self.mode = mode
        self.calls = 0

    def lookup(self, primary, requested_date, *, may_display):
        self.calls += 1
        doc, = primary.candidates
        identity = HistoricalIdentity(doc.act, doc.numac, doc.subdivision, doc.language, primary.article)
        if self.mode == "other-act":
            identity = replace(identity, act="belgium:other-act")
        binding = ReviewedHistoricalBinding(identity, doc.blob_sha256, "judicial-code", "art-848",
                                            "receipt-1", "3" * 64)
        if self.mode == "other-blob":
            binding = replace(binding, catalog_blob_sha256="e" * 64)
        result = HistoricalResearchResult(
            "HISTORICAL_LEAD", "mirror_history_only", requested_date,
            HistoricalMappingReceipt("receipt-1", "3" * 64), "lexifina/belgium-law", HISTORY_SOURCE_COMMIT,
            "judicial-code", "art-848", doc.language,
            HistoricalVersionLead("2" * 40, "fr/judicial-code/art-848.md", "3" * 40, "4" * 64,
                                  "text", "2020-06-07", None, None, "recorded_later_change"),
        )
        if self.mode == "extra-fields":
            @dataclass(frozen=True, slots=True)
            class NonPublicReceipt(HistoricalMappingReceipt):
                private_text: str = "not-for-output"
            result = replace(result, mapping=NonPublicReceipt("receipt-1", "3" * 64))
        if self.mode == "wrong-date":
            result = replace(result, requested_date="2022-01-01")
        if self.mode != "omitted":
            may_display(binding, result)
        if self.mode == "swallowed-denial":
            try:
                may_display(binding, result)
            except HistoricalDisplayDenied:
                pass  # The route must still fail closed.
        if self.mode == "substitute":
            return replace(result, source_act="another-native-act")
        return result


def _app(tmp_path, text, history, *, policy=None, catalog_allowed=True):
    original = _docx(text)
    reader = _SignedReader(_report(original))
    app, router = FastAPI(), APIRouter()

    @app.exception_handler(AccessRejected)
    async def handled(_request: Request, rejected: AccessRejected) -> JSONResponse:
        return JSONResponse({"detail": rejected.code.value}, status_code=rejected.http_status)

    def signed(header):
        if header != _HEADER["Authorization"]:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        return reader, "synthetic-reviewer"

    def display(binding, item):
        return True if policy is None else policy(reader, binding, item)

    bind_legal_discovery(
        router, _ROOT, signed, lambda *_: original, None, None,
        catalog_index=_index(tmp_path / "catalog.sqlite"), may_display_catalog=lambda _: catalog_allowed,
        history=history, may_display_history=display if history is not None else None,
    )
    app.include_router(router)
    return TestClient(app), reader


def _post(client, *, unexamined=False):
    listing = client.get(_PATH, headers=_HEADER)
    assert listing.status_code == 200
    key = "unexamined_locations" if unexamined else "locations"
    anchor, = listing.json()[key]
    return client.post(_PATH, headers=_HEADER, json=_request_anchor(anchor))


def test_history_is_additive_scoped_and_not_authority(tmp_path):
    port = _HistoricalPort()
    client, reader = _app(tmp_path, _CITE, port)
    response = _post(client)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["requested_date"] == _DATE
    assert data["status"] == "CANDIDATE" and data["edition"] == "NOT_ESTABLISHED"
    history = data["historical_research"]
    assert history["status"] == "HISTORICAL_LEAD" and history["language"] == "fr"
    assert history["requested_date"] == _DATE and history["numac"] is None
    assert history["research_only"] and not history["verified"] and not data["verified"]
    assert history["edition"] == "NOT_ESTABLISHED" and port.calls == 1
    assert history["lead"]["date_role"] == "recorded_later_change"
    assert "private, no-store" in response.headers["cache-control"]
    assert "historical_research" not in repr(reader.report)


@pytest.mark.parametrize("mode", ["omitted", "substitute", "other-act", "other-blob", "wrong-date",
                                   "swallowed-denial", "extra-fields"])
def test_adapter_cannot_release_an_unapproved_result(tmp_path, mode):
    client, _ = _app(tmp_path, _CITE, _HistoricalPort(mode))
    response = _post(client)
    assert response.status_code == 403
    assert all(value not in response.text for value in ("judicial-code", "HISTORICAL_LEAD", "not-for-output"))


@pytest.mark.parametrize("action,code", [("deny", 403), ("revoke", 403), ("supersede", 412)])
def test_policy_is_independent_and_scope_survives_callback(tmp_path, action, code):
    def decide(reader, binding, result):
        if action == "revoke":
            reader.revoked = True
        if action == "supersede":
            reader.current = "replacement-brief"
        return action != "deny"
    client, _ = _app(tmp_path, _CITE, _HistoricalPort(), policy=decide)
    response = _post(client)
    assert response.status_code == code
    assert "receipt-1" not in response.text


def test_catalog_denial_prevents_any_historical_lookup(tmp_path):
    port = _HistoricalPort()
    client, _ = _app(tmp_path, _CITE, port, catalog_allowed=False)
    assert _post(client).status_code == 403 and port.calls == 0


@pytest.mark.parametrize("text,reason", [
    ("Article 848 du Code judiciaire.", "historical_date_required"),
    ("Article 849 du Code judiciaire, dans sa version du 7 juin 2021.", "primary_unresolved"),
])
def test_unresolved_or_undated_does_not_read_history(tmp_path, text, reason):
    port = _HistoricalPort()
    client, _ = _app(tmp_path, text, port)
    data = _post(client).json()
    assert data["historical_research"]["reason"] == reason
    assert data["historical_research"]["mapping"] is None and port.calls == 0


def test_missing_history_is_explicit_not_a_pass(tmp_path):
    client, _ = _app(tmp_path, _CITE, None)
    data = _post(client).json()
    assert data["status"] == "CANDIDATE"
    assert data["historical_research"]["status"] == "NOT_CONFIGURED"
    assert data["historical_research"]["requested_date"] == _DATE


def test_not_examined_row_has_no_historical_projection(tmp_path):
    port = _HistoricalPort()
    client, _ = _app(tmp_path, "Les articles 848 à 850 du Code judiciaire.", port)
    data = _post(client, unexamined=True).json()
    assert data["status"] == "NOT_EXAMINED"
    assert "historical_research" not in data and port.calls == 0
