"""Exercise both original GET routes over fresh signed metadata and Storage HTTPS."""
from __future__ import annotations

import hashlib
import http.client
import json
from collections import deque
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, canonical, create_dossier_router
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_source_library import SignedSourceLibrary


class Wire:
    def __init__(self, monkeypatch, stages):
        case, org = str(uuid4()), str(uuid4())
        self.case, self.org = case, org
        self.data = b"synthetic one original"
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.rows = [{"document_id": str(uuid4()), "version_id": str(uuid4()), "filename": f"source-{i}",
                      "role": "draft" if i == 0 else "inventory" if i == 1 else "exhibit",
                      "version_number": 1, "sha256": self.sha, "byte_length": len(self.data),
                      "media_type": "text/plain"} for i in range(52)]
        self.brief, self.version = self.rows[0]["version_id"], self.rows[51]["version_id"]
        self.bound = self.rows[51].copy()
        self.scope_calls = 0
        self.frozen_calls = 0
        self.scope_hook = lambda: None
        self.stages = deque(stages)
        self.calls = []
        self.nonces = []
        self.store = DossierStore.__new__(DossierStore)
        self.store.receipt_key = b"synthetic-only-receipt-test"
        self.store.client = SimpleNamespace(bundle_manifest=self.manifest,
            library=SignedSourceLibrary(SignedOriginalsStorage("sb_publishable_fake")))
        self.store.rpc = self.rpc
        report = {"case_id": case, "brief_id": self.brief, "sources": self.rows}
        report["server_receipt"] = self.store.receipt(report)
        self.serialized = canonical(report)
        self.snapshot = hashlib.sha256(self.serialized.encode()).hexdigest()
        wire = self

        class Connection:
            def __init__(self, host, timeout):
                assert host.endswith(".supabase.co") and timeout == 12

            def request(self, method, path, headers, body=None):
                assert method == "GET" and body is None and headers["Authorization"] == "Bearer synthetic-actor"
                assert headers["Cache-Control"] == "no-store"
                url = urlsplit(path)
                q = parse_qs(url.query)
                kind, self.status = wire.stages.popleft()
                wire.calls.append(kind)
                if kind == "meta":
                    assert url.path == "/rest/v1/caseproof_private_source_versions"
                    assert q["case_id"] == ["eq." + case]
                    assert q["version_id"] == ["eq." + wire.version]
                    assert q["document_id"] == ["eq." + wire.bound["document_id"]]
                    self.body = json.dumps([{"org_id": org, "case_id": case, "document_id": wire.bound["document_id"],
                        "version_id": wire.version, "original_sha256_hex": wire.sha,
                        "byte_length": len(wire.data), "media_type": "text/plain"}]).encode()
                else:
                    expected = f"/storage/v1/object/authenticated/caseproof-originals-dev/{org}/{case}/"
                    assert url.path == expected + f"{wire.bound['document_id']}/{wire.version}/{wire.sha}"
                    wire.nonces.append(q["cacheNonce"][0])
                    self.body = bytes(len(wire.data)) if kind == "corrupt" else wire.data

            def getresponse(self):
                return self

            def read(self, size):
                assert self.status == 200  # Do not let an error-body timeout turn a refusal into a retry.
                return self.body[:size]

            def close(self):
                pass

        monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
        app = FastAPI()

        @app.exception_handler(AccessRejected)
        async def rejected(_: Request, error: AccessRejected):
            return JSONResponse({"error": error.code.value}, status_code=error.http_status)

        app.include_router(create_dossier_router(self.store))
        self.client = TestClient(app)

    def manifest(self, bearer, case):
        self.scope_calls += 1
        if (bearer, case) != ("synthetic-actor", self.case):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        self.scope_hook()
        return {"sources": self.rows}

    def rpc(self, bearer, case, action, data):
        self.frozen_calls += 1
        if (bearer, case) != ("synthetic-actor", self.case):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        assert action == "historical_read" and data == {"snapshot_hash": self.snapshot}
        self.scope_hook()
        return {"serialized": self.serialized}

    def get(self, historical, *, bearer="synthetic-actor", wanted=None):
        base = f"/v2/matters/{self.case}/briefs/{self.brief}/dossier"
        if historical:
            base += f"/history/{self.snapshot}"
        return self.client.get(base + f"/sources/{wanted or self.version}/original",
                               headers={"Authorization": "Bearer " + bearer})


_OK = [("meta", 200), ("object", 200), ("meta", 200)]


@pytest.mark.parametrize("historical", [False, True])
@pytest.mark.parametrize(("stages", "expected", "attempts"), [
    (_OK, 200, 1),
    ([("meta", 503), *_OK], 200, 2),
    ([("meta", 200), ("object", 504), *_OK], 200, 2),
    ([("meta", 200), ("object", 200), ("meta", 502), *_OK], 200, 2),
    ([("meta", 200), ("object", 503), ("meta", 200), ("object", 504)], 503, 2),
    ([("meta", 200), ("object", 403)], 404, 1),
    ([("meta", 200), ("object", 200), ("meta", 404)], 404, 1),
    ([("meta", 200), ("object", 500)], 503, 1),
    ([("meta", 200), ("corrupt", 200)], 503, 1),
    ([("meta", 200), ("object", 502), ("meta", 200), ("object", 401)], 404, 2),
    ([("meta", 200), ("object", 502), ("meta", 200), ("corrupt", 200)], 503, 2),
])
def test_only_typed_transient_get_is_recovered_in_same_signed_scope(monkeypatch, historical, stages,
                                                              expected, attempts):
    wire = Wire(monkeypatch, stages)
    response = wire.get(historical)
    assert response.status_code == expected
    assert not wire.stages
    assert len(set(wire.nonces)) == len(wire.nonces)
    assert (wire.scope_calls, wire.frozen_calls) == ((0, attempts) if historical else (attempts, 0))
    if expected == 200:
        assert response.content == wire.data
        assert response.headers["X-CaseProof-Original-SHA256"] == wire.sha
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers.get("X-CaseProof-Snapshot") == (wire.snapshot if historical else None)
    else:
        assert response.json() == {"error": "not_found" if expected == 404 else "service_unavailable"}
        assert "X-CaseProof-Original-SHA256" not in response.headers


@pytest.mark.parametrize("historical", [False, True])
def test_foreign_or_unlisted_original_never_enters_signed_storage(monkeypatch, historical):
    wire = Wire(monkeypatch, [])
    assert wire.get(historical, bearer="foreign").status_code == 404
    assert wire.get(historical, wanted=str(uuid4())).status_code == 404
    assert not wire.calls


@pytest.mark.parametrize(("change", "expected"), [("draft", 404), ("scope", 404), ("digest", 409)])
def test_current_scope_must_still_match_before_retry(monkeypatch, change, expected):
    wire = Wire(monkeypatch, [("meta", 200), ("object", 503)])

    def changed():
        if wire.scope_calls == 2:
            if change == "draft":
                wire.rows[0]["version_id"] = str(uuid4())
            elif change == "scope":
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            else:
                wire.rows[-1]["sha256"] = "a" * 64

    wire.scope_hook = changed
    assert wire.get(False).status_code == expected
    assert wire.scope_calls == 2 and wire.calls == ["meta", "object"]


def test_historical_scope_revoked_before_retry_no_second_object_read(monkeypatch):
    wire = Wire(monkeypatch, [("meta", 200), ("object", 503)])

    def revoked():
        if wire.frozen_calls == 2:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    wire.scope_hook = revoked
    assert wire.get(True).status_code == 404
    assert wire.frozen_calls == 2 and wire.calls == ["meta", "object"]
