"""Drive the intake HTTP routes through the signed library, with only external IO simulated.

All files and credentials below are synthetic. A 400 missing object is expected on
the first read; it is not evidence that a later failed write should be replayed.
"""
from __future__ import annotations

import hashlib
import http.client
import json
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from threading import RLock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from tests.test_multi_exhibit_intake import (
    CASE_ID,
    ORG_ID,
    _checks,
    _in_memory_intake,
    _make_docx,
    _make_pdf,
    _meta,
)

ROOT = f"/v2/workspace/intake/matters/{CASE_ID}"
AUTH = {"Authorization": "Bearer synthetic"}


class PreserveWire:
    def __init__(self, monkeypatch, pdfs=1):
        self.files = [
            ("draft", "draft.docx", _make_docx(["Voir PiÃ¨ce 1, PDF p. 1."])),
            ("inventory", "inventory.txt", "\n".join(f"PiÃ¨ce {i} - Annexe {i}" for i in range(1, pdfs + 1)).encode()),
            *(("exhibit", f"exhibit-{i}.pdf", _make_pdf(1, f"Exhibit {i}")) for i in range(1, pdfs + 1)),
        ]
        self.app, rows, _, _ = _in_memory_intake(monkeypatch, self.files)
        self.rows = rows
        self.registry = {r["version_id"]: r for r in rows}
        self.objects = {}
        self.posts = Counter()
        self.statuses = defaultdict(list)
        self.faults = defaultdict(deque)
        self.nonces = set()
        self.revoked = set()
        self.lock = RLock()
        service = self.app.app.state.intake_fixture
        service.client.library = SignedSourceLibrary(SignedOriginalsStorage("sb_publishable_synthetic"))
        service.client._key = "sb_publishable_synthetic"
        wire = self

        class Connection:
            def __init__(self, host, timeout):
                assert host.endswith(".supabase.co") and timeout > 0

            def request(self, method, url, headers, body=None):
                assert headers["Authorization"] == AUTH["Authorization"]
                assert headers["apikey"] == "sb_publishable_synthetic"
                assert headers["Cache-Control"] == "no-store"
                parsed = urlsplit(url)
                with wire.lock:
                    self.status, self.body = wire.respond(method, parsed, headers, body)

            def getresponse(self):
                return self

            def read(self, size):
                return self.body[:size]

            def close(self):
                pass

        monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
        self.payload = {
            "checks": _checks(self.app, self.files),
            "request_id": str(uuid4()),
            "files": [_meta(*item) for item in self.files],
        }
        receipt = self.manifest()
        assert not receipt["readback_complete"]
        assert all(row["readback"] == "unknown" for row in receipt["sources"])
        self.proof = receipt["capacity_proof"]
        self.service = service

    def metadata(self, r):
        return dict(org_id=ORG_ID, case_id=CASE_ID, document_id=r["document_id"],
                    version_id=r["version_id"], original_sha256_hex=r["sha256"],
                    byte_length=r["byte_length"], media_type=r["media_type"])

    def respond(self, method, url, headers, data):
        params = parse_qs(url.query)
        if url.path == "/rest/v1/caseproof_private_source_versions":
            assert method == "GET" and params["case_id"] == ["eq." + CASE_ID]
            target = params.get("version_id", [""])[0]
            if not target:
                assert params["select"] == ["version_id"] and params["limit"] == ["1"]
                return 200, json.dumps([{"version_id": self.rows[0]["version_id"]}]).encode()
            if target.startswith("in.("):
                ids = target[4:-1].split(",")
                assert len(ids) == len(set(ids)) and set(ids) <= self.registry.keys()
                return 200, json.dumps([self.metadata(self.registry[v]) for v in ids if v not in self.revoked]).encode()
            vid = target.removeprefix("eq.")
            r = self.registry[vid]
            assert params["document_id"] == ["eq." + r["document_id"]]
            stage = "meta"
            default = (200, json.dumps([] if vid in self.revoked else [self.metadata(r)]).encode())
        else:
            _, _, version, obj, *parts = url.path.split("/")
            assert (version, obj) == ("v1", "object")
            if method == "GET":
                assert parts.pop(0) == "authenticated" and data is None
                nonce, = params["cacheNonce"]
                assert nonce not in self.nonces
                self.nonces.add(nonce)
            bucket, org, case, doc, vid, digest = parts
            r = self.registry[vid]
            assert (bucket, org, case, doc, digest) == (
                "caseproof-originals-dev", ORG_ID, CASE_ID, r["document_id"], r["sha256"])
            if method == "POST":
                assert headers["x-upsert"] == "false" and not params and headers["Content-Type"] == r["media_type"]
                assert hashlib.sha256(data).hexdigest() == digest
                self.posts[vid] += 1
                stage = "post"
                default = (409, b"") if vid in self.objects else (200, b"{}")
            else:
                assert method == "GET"
                stage = "readback" if vid in self.objects else "prewrite"
                default = ((200, self.objects[vid]) if stage == "readback" else
                           (400, b'{"code":"NoSuchKey","message":"The specified key does not exist."}'))
        queue = self.faults[(vid, stage)]
        fault = queue.popleft() if queue else None
        if stage == "post" and default[0] == 200 and fault != "lost-before-store":
            self.objects[vid] = data
        if fault in ("lost-after-store", "lost-before-store"):
            self.statuses[vid].append((stage, "transport_lost"))
            raise http.client.RemoteDisconnected("simulated lost response")
        if fault == "duplicate":
            # Other request created exactly this immutable key after our pre-read.
            default = (400, b'{"statusCode":"409","error":"Duplicate","message":"The resource already exists"}')
        if fault == "legacy_missing":
            default = (400, b'{"statusCode":"404","error":"not_found","message":"Object not found"}')
        if fault == "unexpected400":
            default = (400, b'{"statusCode":"400","error":"InvalidRequest"}')
        if fault == "corrupt":
            default = (200, b"?" * len(self.objects[vid]))
        if fault == "revoke":
            self.revoked.add(vid)
            default = (403, b"")
        if isinstance(fault, int):
            default = (fault, b"")
        self.statuses[vid].append((stage, default[0]))
        return default

    def manifest(self):
        response = self.app.post(ROOT + "/manifests", headers=AUTH, json=self.payload)
        assert response.status_code == 200, response.text
        return response.json()

    def send(self, index):
        r = self.rows[index]
        return self.app.post(
            ROOT + f"/sources/{r['document_id']}/{r['version_id']}/bytes",
            headers={**AUTH, "Content-Type": r["media_type"], "X-CaseProof-SHA256": r["sha256"],
                     "X-CaseProof-Page-Proofs": self.proof}, content=self.files[index][2],
        )


@pytest.mark.parametrize(("stage", "outcomes", "expected", "post_count"), [
    ("meta", [503], 200, 1),
    ("meta", [503, 503], 503, 0),
    ("prewrite", [504], 200, 1),
    ("prewrite", ["legacy_missing"], 200, 1),
    ("prewrite", ["unexpected400"], None, 0),
    ("prewrite", [401], None, 0),
    ("prewrite", [403], None, 0),
    ("meta", [403], None, 0),
    ("prewrite", [504, 503], 503, 0),
    ("post", ["lost-after-store"], 200, 1),
    ("post", ["lost-before-store"], 503, 1),
    ("post", ["duplicate"], 200, 1),
    ("post", ["unexpected400"], None, 1),
    ("post", [403], None, 1),
    ("readback", [502], 200, 1),
    ("readback", ["corrupt"], 503, 1),
    ("readback", ["revoke"], None, 1),
])
def test_signed_preserve_reconciles_bytes_not_write_responses(monkeypatch, stage, outcomes, expected, post_count):
    wire = PreserveWire(monkeypatch)
    vid = wire.rows[2]["version_id"]
    assert ("prewrite", 400) in wire.statuses[vid]
    wire.faults[(vid, stage)].extend(outcomes)
    response = wire.send(2)
    if expected is None:
        assert response.status_code in {403, 404, 503}  # A denial must not be reconciled into a successful receipt.
    else:
        assert response.status_code == expected, response.text
    assert wire.posts[vid] == post_count
    assert not wire.faults[(vid, stage)]
    if stage == "post" and expected is None:
        assert not any(step == "readback" for step, _ in wire.statuses[vid])
    if expected == 200:
        assert response.json()["source"]["readback"] == "verified"
        assert ("readback", 200) in wire.statuses[vid]
    else:
        assert "verified" not in response.text and "NoSuchKey" not in response.text


def test_process_right_revoked_before_receipt_does_not_confirm_existing_bytes(monkeypatch):
    wire = PreserveWire(monkeypatch)
    vid = wire.rows[2]["version_id"]

    class Gate:
        def require(self, **kw):
            assert (kw["case_id"], kw["version_id"], kw["bearer"]) == (CASE_ID, vid, "synthetic")
            if vid in wire.objects:
                raise AccessRejected(AccessFailure.PERMISSION_DENIED)

    wire.service.store.rights_gate = Gate()
    assert wire.send(2).status_code == 403
    assert wire.posts[vid] == 1
    assert wire.send(2).status_code == 403
    assert wire.posts[vid] == 1


def test_52_source_partial_receipts_resume_exact_missing_original_with_no_overwrite(monkeypatch):
    wire = PreserveWire(monkeypatch, pdfs=50)
    bad = wire.rows[27]["version_id"]
    wire.faults[(bad, "post")].append("lost-before-store")
    assert wire.send(0).status_code == 200  # The first browser probe runs alone.
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(wire.send, range(1, 52)))
    failed = [i for i, result in enumerate(results, 1) if result.status_code != 200]
    assert failed == [27]
    assert results[26].status_code == 503
    assert all(not result.json()["readback_complete"] for result in results if result.status_code == 200)
    assert len(wire.objects) == 51 and set(wire.posts.values()) == {1}
    resume = wire.manifest()
    assert not resume["readback_complete"]
    assert [r["version_id"] for r in resume["sources"] if r["readback"] != "verified"] == [bad]
    assert len(resume["sources"]) == 52
    before = wire.posts.copy()
    # A caller also replaying a previously successful HTTP request receives fresh proof, not another write.
    assert wire.send(0).json()["source"]["readback"] == "verified"
    assert wire.posts == before
    wire.proof = resume["capacity_proof"]
    assert wire.send(27).json()["source"]["readback"] == "verified"
    assert wire.posts == before + Counter({bad: 1})
    reopened = wire.app.get(ROOT, headers=AUTH)
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["readback_complete"] and len(reopened.json()["sources"]) == 52
    assert all(r["readback"] == "verified" for r in reopened.json()["sources"])
    assert reopened.json()["total_pdf_pages"] == 50

@pytest.mark.parametrize(("change", "code"), [("permission", 403), ("version", 409)])
def test_transient_prewrite_rechecks_current_scope_before_creating(monkeypatch, change, code):
    wire = PreserveWire(monkeypatch)
    vid = wire.rows[2]["version_id"]
    wire.faults[(vid, "prewrite")].append(504)

    def after_transient():
        return ("prewrite", 504) in wire.statuses[vid]

    class Gate:
        def require(self, **kw):
            assert (kw["case_id"], kw["version_id"], kw["bearer"]) == (CASE_ID, vid, "synthetic")
            if change == "permission" and after_transient():
                raise AccessRejected(AccessFailure.PERMISSION_DENIED)

    def manifest(bearer, case):
        assert (bearer, case) == ("synthetic", CASE_ID)
        rows = [r.copy() for r in wire.rows]
        if change == "version" and after_transient():
            rows[0]["version_id"] = str(uuid4())
        return {"sources": rows}

    wire.service.store.rights_gate = Gate()
    wire.service.client.bundle_manifest.side_effect = manifest
    response = wire.send(2)
    assert response.status_code == code, response.text
    assert wire.posts[vid] == 0 and not wire.objects
    assert [s for kind, s in wire.statuses[vid] if kind == "prewrite"] == [400, 504]
