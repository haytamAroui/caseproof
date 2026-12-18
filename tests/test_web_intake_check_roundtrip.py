"""Regression: the Web intake's confirmation and its explicit check must address
the same preserved draft document version, and the roundtrip must be repeatable
and authorization-guarded.

Offline only: no live project, no Auth, no Storage, no network. The store below
enforces the contracts public.caseproof_dossier installs
(supabase/migrations/20261031234906_dossier_draft_revisions.sql), so a change
that silently stops the check from binding the confirmed draft fails here
instead of only in a live run:

- `context` returns the current bundle signature and the latest confirmation;
- `confirm` requires the signature to still be current;
- `snapshot` requires a well-formed hash, the same bytes, the same case, the
  current signature, the current confirmation and a draft-role version id.

The Web client addresses both calls with the intake's `brief_id`, which is the
draft document version id (`WorkspaceIntake.context`). Nothing in this route
reads the M2 brief graph, so a published brief version is not a substitute.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, create_dossier_router

DRAFT_VERSION = "ec6d05a4-3183-4f70-994e-b1f1b63d183b"
INVENTORY_VERSION = "5b1d9f3e-7c2a-4b41-9f60-0c1d2e3f4a5b"
SUPERSEDING_VERSION = "9a7f2c11-3d4e-4f60-8b21-7c6d5e4f3a2b"
CASE = "46d2ff06-3caf-4c12-89b8-4be5a616a16d"
AUTH = {"Authorization": "Bearer signed-reviewer"}
BASE = f"/v2/matters/{CASE}/briefs"


def _minimal_docx(paragraph: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{paragraph}</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
    return buf.getvalue()


class ContractStore(DossierStore):
    """In-memory twin of the signed dossier RPCs, with the same refusals."""

    def __init__(self) -> None:
        self.receipt_key = b"roundtrip-fixture-key-32-bytes!!"
        self.rights_gate = None
        self.client = None  # type: ignore[assignment]
        self.draft_version = DRAFT_VERSION
        self.signature = "c" * 64
        self.confirmations: list[dict[str, Any]] = []
        self.snapshots: dict[str, dict[str, Any]] = {}
        self.actions: list[str] = []
        self._drafts = {
            DRAFT_VERSION: _minimal_docx("Voir Pièce 1 pour la convention signée."),
            SUPERSEDING_VERSION: _minimal_docx("Voir Pièce 1 pour la convention signée."),
        }
        self._inventory = b"Piece 1 - Convention signee"

    # --- signed reads -----------------------------------------------------
    def sources(
        self, bearer: str, case: str, *, inspect_pdf: bool = True
    ) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        draft = self._drafts[self.draft_version]
        inventory = self._inventory
        return (
            [
                {
                    "role": "draft",
                    "document_id": "doc-draft",
                    "version_id": self.draft_version,
                    "filename": "Conclusions.docx",
                    "media_type": "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document",
                    "sha256": hashlib.sha256(draft).hexdigest(),
                    "byte_length": len(draft),
                },
                {
                    "role": "inventory",
                    "document_id": "doc-inventory",
                    "version_id": INVENTORY_VERSION,
                    "filename": "Bordereau.txt",
                    "media_type": "text/plain",
                    "sha256": hashlib.sha256(inventory).hexdigest(),
                    "byte_length": len(inventory),
                },
            ],
            {self.draft_version: draft, INVENTORY_VERSION: inventory},
        )

    def current_draft_version(self, bearer: str, case: str) -> str:
        return self.draft_version

    def _latest_confirmation(self) -> dict[str, Any] | None:
        return self.confirmations[-1] if self.confirmations else None

    # --- signed writes ----------------------------------------------------
    def rpc(
        self, bearer: str, case: str, action: str, data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.actions.append(action)
        if action == "context":
            latest = self._latest_confirmation()
            return {
                "bundle_signature": self.signature,
                "confirmation": (
                    {
                        "request_id": latest["request_id"],
                        "reviewer_id": "reviewer-1",
                        "timestamp": "2026-12-18T17:00:00Z",
                        "payload": latest["payload"],
                    }
                    if latest is not None
                    else None
                ),
            }
        if action == "confirm":
            assert data is not None
            if data["bundle_signature"] != self.signature:
                raise HTTPException(409, "source bundle changed")
            self.confirmations.append(
                {"request_id": data["request_id"], "payload": data["payload"]}
            )
            return {"request_id": data["request_id"], "reviewer_id": "reviewer-1"}
        if action == "snapshot":
            assert data is not None
            return self._snapshot(case, data)
        raise AssertionError(f"unexpected rpc action {action}")

    def _snapshot(self, case: str, data: dict[str, Any]) -> dict[str, Any]:
        # Every refusal below mirrors a branch of the installed SQL function.
        digest = data.get("snapshot_hash")
        serialized = data.get("serialized")
        if not isinstance(digest, str) or len(digest) != 64 or not isinstance(serialized, str):
            raise HTTPException(400, "invalid snapshot")
        if hashlib.sha256(serialized.encode("utf-8")).hexdigest() != digest:
            raise HTTPException(409, "stale snapshot")
        try:
            payload = json.loads(serialized)
        except ValueError:
            raise HTTPException(400, "invalid snapshot") from None
        latest = self._latest_confirmation()
        if (
            payload.get("case_id") != case
            or payload.get("bundle_signature") != self.signature
            or payload.get("confirmation_id") != (latest["request_id"] if latest else None)
        ):
            raise HTTPException(409, "stale snapshot")
        if payload.get("brief_id") != self.draft_version:
            raise HTTPException(403, "draft outside matter")
        self.snapshots[digest] = payload
        return {"snapshot_hash": digest}


@pytest.fixture()
def store() -> ContractStore:
    return ContractStore()


@pytest.fixture()
def client(store: ContractStore) -> TestClient:
    app = FastAPI()
    app.include_router(create_dossier_router(store))

    @app.exception_handler(AccessRejected)
    async def denied(request: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    return TestClient(app, raise_server_exceptions=False)


def _confirm(client: TestClient, brief_id: str = DRAFT_VERSION) -> Any:
    body = {
        "request_id": str(uuid4()),
        "bundle_signature": "c" * 64,
        "inventory_complete": False,
        "entries": [
            {"label": "piece", "number": "1", "source_version_id": None, "pages": []}
        ],
        "exceptions": [],
    }
    return client.post(f"{BASE}/{brief_id}/dossier/confirmation", headers=AUTH, json=body)


def test_confirmation_then_check_binds_the_same_preserved_draft_version(
    client: TestClient, store: ContractStore
) -> None:
    confirmed = _confirm(client)
    assert confirmed.status_code == 200, confirmed.text
    assert [c["request_id"] for c in store.confirmations] == [confirmed.json()["request_id"]]

    check = client.post(f"{BASE}/{DRAFT_VERSION}/dossier/checks", headers=AUTH, json={})
    assert check.status_code == 200, check.text
    report = check.json()
    assert report["case_id"] == CASE
    assert report["brief_id"] == DRAFT_VERSION
    assert report["confirmation_id"] == confirmed.json()["request_id"]
    assert report["coverage"]["inventory_confirmation_mode"] == "confirmed"
    assert store.snapshots[report["snapshot_hash"]]["brief_id"] == DRAFT_VERSION
    # The confirmation validates against the preserved sources; the check reads the
    # signed context first and writes exactly one snapshot.
    assert store.actions == ["confirm", "context", "snapshot"]


def test_repeat_check_reuses_the_frozen_snapshot(
    client: TestClient, store: ContractStore
) -> None:
    assert _confirm(client).status_code == 200
    first = client.post(f"{BASE}/{DRAFT_VERSION}/dossier/checks", headers=AUTH, json={})
    second = client.post(f"{BASE}/{DRAFT_VERSION}/dossier/checks", headers=AUTH, json={})
    assert first.status_code == second.status_code == 200
    assert first.json()["snapshot_hash"] == second.json()["snapshot_hash"]
    assert len(store.snapshots) == 1
    # A repeat never silently confirms or re-signs anything else.
    assert len(store.confirmations) == 1


def test_check_refuses_a_version_that_is_not_the_preserved_draft(
    client: TestClient, store: ContractStore
) -> None:
    assert _confirm(client).status_code == 200
    for wrong in (INVENTORY_VERSION, str(uuid4())):
        response = client.post(f"{BASE}/{wrong}/dossier/checks", headers=AUTH, json={})
        assert response.status_code == 404
        assert response.json() == {"error": AccessFailure.RESOURCE_MASKED.value}
    assert store.snapshots == {}


def test_check_refuses_a_superseded_draft_after_a_new_version_is_active(
    client: TestClient, store: ContractStore
) -> None:
    assert _confirm(client).status_code == 200
    store.draft_version = SUPERSEDING_VERSION
    stale = client.post(f"{BASE}/{DRAFT_VERSION}/dossier/checks", headers=AUTH, json={})
    assert stale.status_code == 404
    current = client.post(f"{BASE}/{SUPERSEDING_VERSION}/dossier/checks", headers=AUTH, json={})
    assert current.status_code == 200, current.text
    assert current.json()["brief_id"] == SUPERSEDING_VERSION
    assert list(store.snapshots) == [current.json()["snapshot_hash"]]


def test_check_requires_a_signed_bearer(client: TestClient, store: ContractStore) -> None:
    for headers in ({}, {"Authorization": "Bearer"}, {"Authorization": "signed"}):
        response = client.post(
            f"{BASE}/{DRAFT_VERSION}/dossier/checks", headers=headers, json={}
        )
        assert response.status_code == 401
        assert response.json() == {"error": AccessFailure.AUTHENTICATION_REQUIRED.value}
    assert store.snapshots == {}
