"""Exercise the actual correction-anchor handler against 52 signed source-port reads."""
from __future__ import annotations

import hashlib
from collections import Counter
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import DossierStore, canonical, create_dossier_router
from apps.api.signed_supabase_originals import (
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
)
from tests.test_f5_correction_routes import fixture


@pytest.mark.parametrize(("faults", "expected", "additional_reads"), [
    ({}, 200, 0),
    ({19: ["temporarily_unavailable"]}, 200, 1),
    ({19: ["temporarily_unavailable", "temporarily_unavailable"]}, 503, 1),
    ({19: ["temporarily_unavailable", "denied"]}, 404, 1),
    ({19: ["temporarily_unavailable", "bad_bytes"]}, 503, 1),
    ({19: ["temporarily_unavailable"], 22: ["temporarily_unavailable"]}, 200, 2),
    ({19: ["temporarily_unavailable"], 22: ["denied"]}, 404, 0),
    ({19: ["denied"]}, 404, 0),
    ({19: ["bad_bytes"]}, 503, 0),
    ({19: ["integrity"]}, 503, 0),
    ({19: ["unknown"]}, 503, 0),
])
def test_maximum_bundle_correction_anchor_is_fail_closed_and_bounds_reads(faults, expected, additional_reads):
    _, word = fixture()
    case = str(uuid4())
    rows, contents = [], {}
    for i in range(52):
        version = str(uuid4())
        contents[version] = raw = word if i == 0 else f"source-{i}".encode()
        rows.append(dict(role="draft" if i == 0 else "inventory" if i == 1 else "exhibit",
                         document_id=str(uuid4()), version_id=version, sha256=hashlib.sha256(raw).hexdigest(),
                         byte_length=len(raw), media_type="application/octet-stream"))
    brief = rows[0]["version_id"]
    counts = Counter()

    def read(*, bearer, case_id, document_id, version_id):
        assert bearer == "synthetic-actor" and case_id == case
        index = next(i for i, row in enumerate(rows)
                     if (document_id, version_id) == (row["document_id"], row["version_id"]))
        before = counts[index]
        counts[index] += 1
        effects = faults.get(index, [])
        if before < len(effects):
            item = effects[before]
            if item == "bad_bytes":
                return b"mismatch"
            raise {"temporarily_unavailable": PrivateReadTemporarilyUnavailable, "denied": PrivateStorageDenied,
                   "integrity": PrivateStorageIntegrityError, "unknown": PrivateStorageOutcomeUnknown}[item]("private")
        return contents[version_id]

    def manifest(bearer, case_id):
        assert bearer == "synthetic-actor" and case_id == case
        return {"sources": rows}

    class SyntheticStore(DossierStore):
        def __init__(self):
            self.receipt_key = b"synthetic-test-secret"
            self.client = SimpleNamespace(bundle_manifest=manifest, library=SimpleNamespace(read=read))

        def rpc(self, bearer, case_id, action, data=None):
            assert (bearer, case_id, action, data) == ("synthetic-actor", case, "read", {"snapshot_hash": snapshot})
            return {"serialized": serialized}

    store = SyntheticStore()
    report = {"case_id": case, "brief_id": brief, "sources": rows, "findings": [
        {"reference_id": "ref-1", "region": "word/document.xml", "literal": "Stuk 1",
         "offsets": {"start": 20, "end": 26}},
    ]}
    report["server_receipt"] = store.receipt(report)
    serialized = canonical(report)
    snapshot = hashlib.sha256(serialized.encode()).hexdigest()
    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def rejected(_: Request, error: AccessRejected):
        return JSONResponse({"error": error.code.value}, status_code=error.http_status)

    app.include_router(create_dossier_router(store))
    response = TestClient(app).get(
        f"/v2/matters/{case}/briefs/{brief}/dossier/snapshots/{snapshot}/references/ref-1/correction-anchor",
        headers={"Authorization": "Bearer synthetic-actor"},
    )
    assert response.status_code == expected
    assert sum(counts.values()) == 52 + additional_reads and len(counts) == 52
    if expected == 200:
        assert (response.json()["paragraph_index"], response.json()["original_sha256"]) == (1, rows[0]["sha256"])
    else:
        assert response.json() == {"error": "not_found" if expected == 404 else "service_unavailable"}


def test_scale_correction_markers_exclude_values_and_count_bounds(capsys):
    from scripts.dev_scale_evidence import emit

    safe = ["DEV_SCALE_STEP WORD_ANCHOR BEGIN 0/52 0", "DEV_SCALE_LOAD SNAP_BOUND 200",
            "DEV_SCALE_LOAD BYTES_RETRY 12", "DEV_SCALE_LOAD BYTES_MASKED 45"]
    unsafe = ["DEV_SCALE_LOAD BYTES_MASKED <private-id>", "DEV_SCALE_STEP WORD_ANCHOR BEGIN 0/52 0 <private-id>"]
    assert emit([*safe, *unsafe]) == 1
    assert capsys.readouterr().out.splitlines() == safe
