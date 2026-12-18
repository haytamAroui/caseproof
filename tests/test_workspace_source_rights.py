"""Signed source-rights step in the Web intake, offline.

The database refuses to write a dossier snapshot for a source version that has
no `process` rights policy, and only `caseproof_rights_manage` may append one.
These tests pin the intake's half of that contract: it reports readiness with
counts only, records the processing policy through the signed RPC with the
caller's own bearer, replays instead of duplicating on a retry, and turns a
refused grant into one neutral answer that identifies no object.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.source_rights import RIGHTS_SCHEMA, SourceRights
from apps.api.workspace_intake import (
    RecordRightsCommand,
    WorkspaceIntake,
    create_workspace_intake_router,
)

CASE = "46d2ff06-3caf-4c12-89b8-4be5a616a16d"
BEARER = "signed-reviewer"
DOCS = {
    "draft": "11111111-1111-4111-8111-111111111111",
    "inventory": "22222222-2222-4222-8222-222222222222",
    "exhibit1": "33333333-3333-4333-8333-333333333333",
    "exhibit2": "44444444-4444-4444-8444-444444444444",
}
VERSIONS = {
    "draft": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "inventory": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    "exhibit1": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
    "exhibit2": "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
}


class FakeTransport:
    """PostgREST twin: keeps policies, honours the caller's grant."""

    def __init__(self, *, may_manage: bool = True) -> None:
        self.may_manage = may_manage
        self.policies: dict[str, list[dict[str, Any]]] = {}
        self.requests: list[tuple[str, str, dict[str, Any]]] = []

    def call(self, path: str, bearer: str, body: dict[str, Any]) -> tuple[int, bytes]:
        self.requests.append((path, bearer, body))
        if path.endswith("caseproof_rights_current"):
            rows = self.policies.get(body["p_version"], [])
            if not rows:
                return 200, json.dumps({"policy_status": "missing"}).encode()
            latest = rows[-1]
            return 200, json.dumps(
                {
                    "policy_status": "present",
                    "policy_version": latest["policy_version"],
                    "origin": latest["origin"],
                    "classification": latest["classification"],
                    "authorization_reference_present": bool(
                        latest["authorization_reference"]
                    ),
                    "process": latest["process"],
                    "indexForSearch": latest["index_for_search"],
                    "useAcrossMatters": latest["use_across_matters"],
                    "export": latest["export_same_matter"],
                }
            ).encode()
        if path.endswith("caseproof_rights_manage"):
            if not self.may_manage:
                return 403, json.dumps({"code": "42501", "message": "rights unavailable"}).encode()
            rows = self.policies.setdefault(body["p_version"], [])
            current = rows[-1]["policy_version"] if rows else 0
            if body["p_expected_version"] != current:
                return 409, json.dumps({"code": "23505"}).encode()
            if any(row["request_id"] == body["p_request"] for row in rows):
                return 200, json.dumps({"policy_version": current, "replay": True}).encode()
            policy = body["p_policy"]
            rows.append(
                {
                    "policy_version": current + 1,
                    "request_id": body["p_request"],
                    "origin": policy["origin"],
                    "classification": policy["classification"],
                    "authorization_reference": policy["authorization_reference"],
                    "process": policy["process"],
                    "index_for_search": policy["indexForSearch"],
                    "use_across_matters": policy["useAcrossMatters"],
                    "export_same_matter": policy["export"],
                }
            )
            return 200, json.dumps({"policy_version": current + 1, "replay": False}).encode()
        raise AssertionError(path)


class FakeStore:
    def __init__(self, key: str = "sb_publishable_" + "a" * 40) -> None:
        self._key = key
        self.calls: list[str] = []

    def sources(self, bearer: str, case: str, *, inspect_pdf: bool = True) -> Any:
        self.calls.append(f"sources:{inspect_pdf}")
        rows = [
            {
                "role": role,
                "document_id": DOCS[role],
                "version_id": VERSIONS[role],
                "filename": f"{role}.bin",
                "media_type": "application/octet-stream",
                "sha256": "e" * 64,
                "byte_length": 1,
            }
            for role in ("draft", "inventory", "exhibit1", "exhibit2")
        ]
        return rows, {row["version_id"]: b"x" for row in rows}


def _intake(transport: FakeTransport) -> WorkspaceIntake:
    store = FakeStore()
    return WorkspaceIntake(store, store, SourceRights(transport))  # type: ignore[arg-type]


def test_status_reports_counts_only_and_names_no_object() -> None:
    transport = FakeTransport()
    view = _intake(transport).rights_status(BEARER, CASE)
    assert view.schema_version == RIGHTS_SCHEMA
    assert view.rights_ready is False
    assert view.missing_count == 4
    assert view.recorded_count == 0
    body = view.model_dump(by_alias=True)
    assert set(body) == {"schema", "case_id", "rights_ready", "missing_count", "recorded_count"}
    assert all(value not in json.dumps(body) for value in VERSIONS.values())


def test_record_appends_one_processing_policy_per_source() -> None:
    transport = FakeTransport()
    intake = _intake(transport)
    command = RecordRightsCommand(
        request_id=str(uuid4()), authorization_reference="synthetic run, fictional dossier"
    )
    view = intake.record_rights(BEARER, CASE, command)
    assert view.recorded_count == 4
    assert view.rights_ready is True and view.missing_count == 0
    manage = [body for path, _, body in transport.requests if path.endswith("manage")]
    assert len(manage) == 4
    assert {body["p_expected_version"] for body in manage} == {0}
    assert len({body["p_request"] for body in manage}) == 4
    for body in manage:
        assert body["p_policy"] == {
            "origin": "CLIENT_UPLOAD",
            "classification": "CLIENT_CONFIDENTIAL",
            "process": True,
            "export": False,
            "indexForSearch": False,
            "useAcrossMatters": False,
            "authorization_reference": "synthetic run, fictional dossier",
        }
    # The rights step never parses PDFs and never touches the document pipeline.
    assert set(intake.store.calls) == {"sources:False"}


def test_a_retried_command_replays_instead_of_appending() -> None:
    transport = FakeTransport()
    intake = _intake(transport)
    command = RecordRightsCommand(
        request_id=str(uuid4()), authorization_reference="synthetic run, fictional dossier"
    )
    assert intake.record_rights(BEARER, CASE, command).recorded_count == 4
    again = intake.record_rights(BEARER, CASE, command)
    assert again.recorded_count == 0
    assert again.rights_ready is True
    assert all(len(rows) == 1 for rows in transport.policies.values())


def test_a_source_that_already_allows_processing_is_left_alone() -> None:
    transport = FakeTransport()
    transport.policies[VERSIONS["draft"]] = [
        {
            "policy_version": 3,
            "request_id": str(uuid4()),
            "origin": "CLIENT_UPLOAD",
            "classification": "CLIENT_CONFIDENTIAL",
            "authorization_reference": "earlier decision",
            "process": True,
            "index_for_search": False,
            "use_across_matters": False,
            "export_same_matter": True,
        }
    ]
    intake = _intake(transport)
    command = RecordRightsCommand(
        request_id=str(uuid4()), authorization_reference="synthetic run, fictional dossier"
    )
    assert intake.record_rights(BEARER, CASE, command).recorded_count == 3
    assert len(transport.policies[VERSIONS["draft"]]) == 1


def test_a_refused_grant_is_neutral_and_changes_nothing() -> None:
    transport = FakeTransport(may_manage=False)
    intake = _intake(transport)
    command = RecordRightsCommand(
        request_id=str(uuid4()), authorization_reference="synthetic run, fictional dossier"
    )
    with pytest.raises(Exception) as raised:
        intake.record_rights(BEARER, CASE, command)
    assert getattr(raised.value, "status_code", None) == 409
    assert "not recorded" in str(getattr(raised.value, "detail", ""))
    assert transport.policies == {}


def _app(intake: WorkspaceIntake) -> TestClient:
    app = FastAPI()
    app.include_router(create_workspace_intake_router(intake))

    @app.exception_handler(AccessRejected)
    async def denied(request: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    return TestClient(app, raise_server_exceptions=False)


def test_routes_report_readiness_and_record_the_reference() -> None:
    transport = FakeTransport()
    client = _app(_intake(transport))
    auth = {"Authorization": f"Bearer {BEARER}"}
    status = client.get(f"/v2/workspace/intake/matters/{CASE}/rights", headers=auth)
    assert status.status_code == 200, status.text
    assert status.json() == {
        "schema": RIGHTS_SCHEMA,
        "case_id": CASE,
        "rights_ready": False,
        "missing_count": 4,
        "recorded_count": 0,
    }
    recorded = client.post(
        f"/v2/workspace/intake/matters/{CASE}/rights",
        headers=auth,
        json={"request_id": str(uuid4()), "authorization_reference": "synthetic run"},
    )
    assert recorded.status_code == 200, recorded.text
    assert recorded.json()["rights_ready"] is True
    assert recorded.json()["recorded_count"] == 4


def test_route_rejects_a_blank_reference_and_an_unsigned_caller() -> None:
    transport = FakeTransport()
    client = _app(_intake(transport))
    auth = {"Authorization": f"Bearer {BEARER}"}
    blank = client.post(
        f"/v2/workspace/intake/matters/{CASE}/rights",
        headers=auth,
        json={"request_id": str(uuid4()), "authorization_reference": "   "},
    )
    assert blank.status_code == 422
    unsigned = client.get(f"/v2/workspace/intake/matters/{CASE}/rights")
    assert unsigned.status_code == 401
    assert transport.policies == {}
