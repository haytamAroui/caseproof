"""Stage-aware diagnosis for the signed dossier RPC surface.

The reviewer must never learn which object or stage was refused, so every
refusal still reaches the browser as the same masked 404. The operator needs
the opposite: which stage refused, and whether the refusal was an authorization
predicate or an upstream request the database could not execute at all.

Two behaviours are pinned here:

1. a 400 from PostgREST (a payload the database refused to execute, for example
   an unrepresentable character in the serialized snapshot) is not an
   authorization denial. It is surfaced as unavailable so a valid reviewer is
   not signed out of a live session by a data problem;
2. every refusal records one server-side line naming only the static stage
   label, the upstream status and the five-character SQLSTATE: no case,
   version, request or source identifier, no payload and no upstream message
   text, which can echo caller data.

Offline only: the transport is a canned connection, no live project is touched.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import zipfile
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, create_dossier_router

CASE = "46d2ff06-3caf-4c12-89b8-4be5a616a16d"
DRAFT_VERSION = "ec6d05a4-3183-4f70-994e-b1f1b63d183b"
INVENTORY_VERSION = "5b1d9f3e-7c2a-4b41-9f60-0c1d2e3f4a5b"
BEARER = "signed-reviewer-token"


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


class _Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self, size: int = -1) -> bytes:
        return self._body if size < 0 else self._body[:size]


class CannedSupabase:
    """Answers each dossier action with a canned PostgREST response."""

    def __init__(self, answers: dict[str, tuple[int, Any]]) -> None:
        self.answers = answers
        self.seen: list[str] = []

    def __call__(self, host: str, timeout: int = 30) -> Any:
        return self

    def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
        parsed = json.loads(body) if body else {}
        self._action = str(parsed.get("p_action"))
        self.seen.append(self._action)

    def getresponse(self) -> _Response:
        status, payload = self.answers[self._action]
        return _Response(status, json.dumps(payload).encode() if not isinstance(payload, bytes) else payload)

    def close(self) -> None:
        return None


@pytest.fixture()
def store(monkeypatch: pytest.MonkeyPatch) -> DossierStore:
    created = DossierStore(
        "sb_publishable_" + "a" * 40, "receipt-secret-32-bytes-minimum-value"
    )

    draft = _minimal_docx("Voir Pièce 1 pour la convention signée.")
    inventory = b"Piece 1 - Convention signee"
    rows = [
        {
            "role": "draft",
            "document_id": "doc-draft",
            "version_id": DRAFT_VERSION,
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
    ]

    def sources(bearer: str, case: str, *, inspect_pdf: bool = True) -> Any:
        return rows, {DRAFT_VERSION: draft, INVENTORY_VERSION: inventory}

    created.sources = sources  # type: ignore[method-assign]
    monkeypatch.setattr(created, "sources", sources, raising=False)
    return created


def _install(monkeypatch: pytest.MonkeyPatch, canned: CannedSupabase) -> CannedSupabase:
    from apps.api import dossier_journey

    monkeypatch.setattr(dossier_journey.http.client, "HTTPSConnection", canned)
    return canned


@pytest.fixture()
def warnings(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.WARNING, logger="caseproof.dossier")
    return caplog


def _snapshot_data() -> dict[str, Any]:
    return {"serialized": "{}", "snapshot_hash": "a" * 64}


def test_execution_refusal_is_unavailable_and_names_the_stage(
    store: DossierStore, monkeypatch: pytest.MonkeyPatch, warnings: pytest.LogCaptureFixture
) -> None:
    canned = _install(
        monkeypatch,
        CannedSupabase({"snapshot": (400, {"code": "P0001", "message": "invalid snapshot"})}),
    )
    with pytest.raises(AccessRejected) as raised:
        store.rpc(BEARER, CASE, "snapshot", _snapshot_data())
    assert raised.value.code is AccessFailure.SERVICE_UNAVAILABLE
    assert raised.value.http_status == 503
    assert "stage=snapshot upstream=400 code=P0001" in warnings.text
    # The refusal is recorded without identifiers, payload or upstream message.
    assert CASE not in warnings.text
    assert DRAFT_VERSION not in warnings.text
    assert BEARER not in warnings.text
    assert "invalid snapshot" not in warnings.text
    assert canned.seen == ["snapshot"]


def test_denials_stay_masked_and_still_record_the_stage(
    store: DossierStore, monkeypatch: pytest.MonkeyPatch, warnings: pytest.LogCaptureFixture
) -> None:
    for status, code in ((403, "42501"), (404, "PGRST202")):
        canned = _install(
            monkeypatch,
            CannedSupabase({"context": (status, {"code": code, "message": "matter unavailable"})}),
        )
        with pytest.raises(AccessRejected) as raised:
            store.rpc(BEARER, CASE, "context")
        assert raised.value.code is AccessFailure.RESOURCE_MASKED
        assert raised.value.http_status == 404
        assert f"stage=context upstream={status} code={code}" in warnings.text
        assert "matter unavailable" not in warnings.text
        assert canned.seen == ["context"]


def test_stale_conflict_and_success_are_unchanged(
    store: DossierStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, CannedSupabase({"context": (409, {"code": "23505", "message": "stale"})}))
    with pytest.raises(HTTPException) as raised:
        store.rpc(BEARER, CASE, "context")
    assert raised.value.status_code == 409

    _install(monkeypatch, CannedSupabase({"context": (200, {"bundle_signature": "b" * 64})}))
    assert store.rpc(BEARER, CASE, "context") == {"bundle_signature": "b" * 64}


def test_upstream_code_is_never_taken_from_untrusted_shapes(
    store: DossierStore, monkeypatch: pytest.MonkeyPatch, warnings: pytest.LogCaptureFixture
) -> None:
    _install(monkeypatch, CannedSupabase({"context": (400, b"<html>gateway</html>")}))
    with pytest.raises(AccessRejected):
        store.rpc(BEARER, CASE, "context")
    assert "stage=context upstream=400 code=-" in warnings.text
    assert "gateway" not in warnings.text


def _app(store: DossierStore) -> TestClient:
    app = FastAPI()
    app.include_router(create_dossier_router(store))

    @app.exception_handler(AccessRejected)
    async def denied(request: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    return TestClient(app, raise_server_exceptions=False)


def test_check_route_keeps_the_session_on_an_execution_refusal(
    store: DossierStore, monkeypatch: pytest.MonkeyPatch, warnings: pytest.LogCaptureFixture
) -> None:
    canned = CannedSupabase(
        {
            "context": (200, {"bundle_signature": "b" * 64, "confirmation": None}),
            "snapshot": (400, {"code": "22P05", "message": "unsupported Unicode escape sequence"}),
        }
    )
    _install(monkeypatch, canned)
    response = _app(store).post(
        f"/v2/matters/{CASE}/briefs/{DRAFT_VERSION}/dossier/checks",
        headers={"Authorization": f"Bearer {BEARER}"},
        json={},
    )
    assert response.status_code == 503, response.text
    assert response.json() == {"error": AccessFailure.SERVICE_UNAVAILABLE.value}
    assert canned.seen == ["context", "snapshot"]
    assert "stage=snapshot upstream=400 code=22P05" in warnings.text
    assert "unsupported Unicode escape sequence" not in warnings.text


def test_check_route_still_masks_a_predicate_refusal(
    store: DossierStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        monkeypatch,
        CannedSupabase(
            {
                "context": (200, {"bundle_signature": "b" * 64, "confirmation": None}),
                "snapshot": (403, {"code": "42501", "message": "draft outside matter"}),
            }
        ),
    )
    response = _app(store).post(
        f"/v2/matters/{CASE}/briefs/{DRAFT_VERSION}/dossier/checks",
        headers={"Authorization": f"Bearer {uuid4()}"},
        json={},
    )
    assert response.status_code == 404
    assert response.json() == {"error": AccessFailure.RESOURCE_MASKED.value}


def test_access_refusal_records_only_its_repository_raise_site(
    warnings: pytest.LogCaptureFixture,
) -> None:
    from apps.api.litigation_development_app import log_access_origin

    def refuse() -> None:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    with pytest.raises(AccessRejected) as raised:
        refuse()
    log_access_origin(raised.value)
    assert "access refused code=not_found at=tests/test_dossier_stage_diagnostics.py:refuse:" in (
        warnings.text
    )
    assert CASE not in warnings.text
    assert DRAFT_VERSION not in warnings.text
    assert BEARER not in warnings.text


def test_access_refusal_from_outside_the_repository_names_the_calling_site(
    warnings: pytest.LogCaptureFixture,
) -> None:
    from apps.api.litigation_development_app import log_access_origin

    namespace: dict[str, Any] = {
        "AccessRejected": AccessRejected,
        "AccessFailure": AccessFailure,
    }
    code = compile(
        "raise AccessRejected(AccessFailure.RESOURCE_MASKED)",
        "/opt/vendor/third_party.py",
        "exec",
    )
    with pytest.raises(AccessRejected) as raised:
        exec(code, namespace)  # noqa: S102 - fixed source, no caller input
    log_access_origin(raised.value)
    # The vendor frame is not in the repository, so the innermost repository
    # frame that led to it is reported instead of a path the operator cannot use.
    assert (
        "at=tests/test_dossier_stage_diagnostics.py:"
        "test_access_refusal_from_outside_the_repository_names_the_calling_site:"
    ) in warnings.text
    assert "/opt/vendor" not in warnings.text
