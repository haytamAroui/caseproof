"""Exercise both dossier GET paths at the maximum synthetic envelope, without DEV or OCR."""
from __future__ import annotations

import hashlib
from threading import Lock
from time import perf_counter, sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest

from apps.api import dossier_journey
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.signed_document_parse import parse_verified_original
from infrastructure.parsers.engines import parse_pdf
from infrastructure.parsers.pdf_ocr import OCRUnavailable
from scripts.synthetic_scale_fixture import check_scale_report, complete_bindings, make_bundle
from tests.fixtures.dossier_journey import confirmation


class TimedGeometry:
    def __init__(self, rows, *, fatal=None):
        self.by_version = {r["version_id"]: r for r in rows}
        self.lock = Lock()
        self.pending = self.maximum = 0
        self.requested = []
        self.fatal = fatal

    def read_geometry(self, bearer, version, page):
        assert bearer == "synthetic-actor"
        with self.lock:
            self.pending += 1
            self.maximum = max(self.maximum, self.pending)
            self.requested.append((version, page))
        try:
            sleep(0.018)
            if version == self.fatal:
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            # Ordinary documents have no stored OCR sidecar. Reject mismatched hash.
            if page != 1:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            return (
                SimpleNamespace(
                    original_sha256=self.by_version[version]["sha256"], geometry_sha256="b" * 64
                ),
                {"words": [{"left": 1, "top": 2, "width": 3, "height": 4}]},
            )
        finally:
            with self.lock:
                self.pending -= 1


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_limit_dossier_keeps_all_signed_checks_and_bounds_geometry_latency(monkeypatch, language, capsys):
    fixture, bundle = make_bundle(language, "limit")
    rows = [
        {
            "role": s.role, "version_id": str(uuid4()), "document_id": str(uuid4()),
            "byte_length": len(s.content), "sha256": hashlib.sha256(s.content).hexdigest(),
            "media_type": s.media_type,
        }
        for s in bundle
    ]
    signature = "a" * 64
    pending = []
    objects = {(row["document_id"], row["version_id"]): s.content for row, s in zip(rows, bundle, strict=True)}

    class SignedPorts(TimedGeometry):
        library = property(lambda self: self)

        def bundle_manifest(self, bearer, case):
            assert (bearer, case) == ("synthetic-actor", "synthetic-case")
            return {"sources": rows}

        def read(self, *, bearer, case_id, document_id, version_id):
            assert (bearer, case_id) == ("synthetic-actor", "synthetic-case")
            sleep(0.005)
            return objects[document_id, version_id]

    class Parser:
        def parse(self, source):
            return parse_pdf(source.content)  # owned fixture bytes only; test-only Windows adapter

    def read_policy(**kwargs):
        # Record each independently checked signed source and use the real gate's evaluator.
        sleep(0.005)
        pending.append((kwargs["bearer"], kwargs["case_id"], kwargs["version_id"]))
        return SimpleNamespace(
            status="active", version=1, classification="client_provided",
            processing_allowed=True, source_type="client_provided",
        )

    def unavailable(*args, **kwargs):
        raise OCRUnavailable("synthetic_visual_port_excluded")

    class Store(dossier_journey.DossierStore):
        def __init__(self):
            self.client = SignedPorts(rows)
            self.visual = SimpleNamespace(inspect=unavailable)
            self.receipt_key = b"synthetic-scale-geometry-only"
            self.rights_gate = SignedRightsGate(SimpleNamespace(read=read_policy))
            self.confirmation = None
            self.writes = 0

        def rpc(self, bearer, case, action, data=None):
            if action == "context":
                return {"bundle_signature": signature, "confirmation": self.confirmation}
            assert action == "snapshot"
            assert hashlib.sha256(data["serialized"].encode()).hexdigest() == data["snapshot_hash"]
            self.writes += 1
            return {}

    monkeypatch.setattr(dossier_journey, "parse_verified_original", lambda **args: parse_verified_original(**args, parser=Parser()))
    # Keep real fresh gate calls and deterministically allow the known PRIVATE fixture rows.
    from application.data_rights import Decision, Evaluation
    monkeypatch.setattr(
        "apps.api.data_rights_enforcement.evaluate_detail",
        lambda policy, operation, *, same_matter: Evaluation(Decision.ALLOW, "synthetic", 1),
    )
    store = Store()
    t = perf_counter()
    before = store.load("synthetic-actor", "synthetic-case", rows[0]["version_id"])[0]
    pre_s = perf_counter() - t
    assert len(before["sources"]) == 52 and store.client.requested == []
    request_id = str(uuid4())
    body = complete_bindings(
        confirmation(signature, request_id, rows[2]["version_id"], rows[3]["version_id"], fixture=fixture),
        rows, fixture,
    )
    store.confirmation = {"request_id": request_id, "payload": body}
    t = perf_counter()
    after = store.load("synthetic-actor", "synthetic-case", rows[0]["version_id"])[0]
    post_s = perf_counter() - t
    check_scale_report(after, rows, "limit")
    assert len(store.client.requested) == len(set(store.client.requested))
    assert len(store.client.requested) >= 50
    assert 1 < store.client.maximum <= dossier_journey.MAX_GEOMETRY_READ_WORKERS
    assert store.writes == 2
    for row in rows:
        assert pending.count(("synthetic-actor", "synthetic-case", row["version_id"])) == 4
    with capsys.disabled():
        print(f"synthetic limit {language}: pre={pre_s:.3f}s post={post_s:.3f}s geometry_calls={len(store.client.requested)} concurrency={store.client.maximum}")


def test_geometry_masks_missing_wrong_digest_but_keeps_service_failure_terminal():
    rows = [{"version_id": "expected", "sha256": "a" * 64}, {"version_id": "missing", "sha256": "f" * 64}]
    client = TimedGeometry(rows)
    assert dossier_journey._load_signed_geometry(
        client, "synthetic-actor", [("expected", "a" * 64, 1), ("missing", "a" * 64, 1), ("missing", "f" * 64, 2)],
    ) == {"expected": {"1": {"crop": {
        "page_number": 1, "left": 1, "top": 2, "width": 3, "height": 4,
        "geometry_sha256": "b" * 64,
    }}}}
    with pytest.raises(AccessRejected) as failure:
        dossier_journey._load_signed_geometry(
            TimedGeometry(rows, fatal="missing"), "synthetic-actor",
            [("expected", "a" * 64, 1), ("missing", "f" * 64, 1)],
        )
    assert failure.value.http_status == 503
