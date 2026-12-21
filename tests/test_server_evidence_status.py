"""Real dossier routes with synthetic storage, PDF text and receipt keys."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.litigation.dossier_evidence_status import evidence_status
from application.litigation.evidence_status_guards import RULES
from apps.api.dossier_journey import DossierStore, create_dossier_router
from tests.test_f6_reviewed_exports import SNAPSHOT, base, client, header, sha
from tests.test_phase4_headless_api import docx

CASES = json.loads(
    Path("tests/fixtures/evidence_status_reconciliation_parity.json").read_text(encoding="utf-8")
)["cases"]


def finding(case):
    return {
        "reference_id": "ref-1", "source_id": "doc", "version_id": "pdf",
        "source_sha256": "a" * 64, "identity": "resolved", "page_mapping": "mapped",
        "pdf_page": 1, "source_text_context": "\n\n".join(case["passages"]),
        "source_text_context_partial": False, "paraphrase_guard": {"draft_excerpt": case["claim"]},
    }


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_server_projection(case):
    row = finding(case)
    before = json.dumps(row)
    result = evidence_status(row)
    assert result["resolution"] == case["expected_resolution"]
    assert result["kind"] == case["expected_kind"]
    assert json.dumps(row) == before
    for ref in result["passages"].values():
        assert ref["pdf_page"] == 1 and ref["version_id"] == "pdf"
        assert row["source_text_context"][ref["start"]:ref["end"]] in case["passages"]


def test_abstain_on_uncertain_source():
    for change in ({"source_text_context_partial": True}, {"identity": "ambiguous"},
                   {"fidelity": "ocr_unreliable"}, {"translation_review_required": True},
                   {"pdf_page": None}, {"source_text_context": "a\n" * 129}):
        assert evidence_status({**finding(CASES[0]), **change})["resolution"] == "not_assessed"


class Store(DossierStore):
    def __init__(self, case):
        self.receipt_key = b"synthetic-api-test-only"
        self.claim = case["claim"]
        self.text = "\n".join(case["passages"])
        self.version = "pdf"
        self.client = SimpleNamespace(
            read_geometry=lambda *a: (SimpleNamespace(original_sha256=sha(self.text.encode())), {})
        )
        self.visual = SimpleNamespace(inspect=lambda *a, **kw: {"regions": [], "layer_text": self.text})

    def rpc(self, token, case, action, data=None):
        return {"bundle_signature": "c" * 64, "confirmation": {
            "request_id": "revision", "payload": {"inventory_complete": True, "entries": [
                {"label": "piece", "number": "2", "source_version_id": self.version, "pages": []}]}}}

    def sources(self, token, case, *, inspect_pdf=True):
        return ([{"role": "draft", "version_id": "draft"}, {"role": "inventory", "version_id": "inv"},
                 {"role": "exhibit", "version_id": self.version, "document_id": "doc",
                  "sha256": sha(self.text.encode()), "page_count": 1, "image_only": False}],
                {"draft": docx(self.claim + " Pièce 2, PDF p. 1."), "inv": b"Piece 2 scan",
                 self.version: self.text.encode()})


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_current_api_rechecks_after_correction_and_replacement(case):
    store = Store(case)
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    api = TestClient(app)

    def read():
        response = api.get("/v2/matters/case/briefs/draft/dossier", headers=header())
        assert response.status_code == 200
        report = response.json()
        row = report["findings"][0]
        assert row["support"] == "not_assessed"
        return report["snapshot_hash"], row["evidence_status"]

    first, status = read()
    assert status["resolution"] == case["expected_resolution"]
    store.version = "replacement"
    store.text = "Unrelated text"
    second, replacement = read()
    assert first != second and replacement["resolution"] == "no_guard"
    store.text = "\n".join(case["passages"])
    store.claim = "Document."
    third, corrected = read()
    assert third not in (first, second) and corrected["resolution"] == "no_guard"


def test_release_binds_frozen_advisory_to_human_review():
    api, store = client()
    row = store.report["findings"][0]
    row["evidence_status"] = evidence_status(finding(CASES[0]))
    operation = str(uuid4())
    receipt = api.post(base(), json={"release_id": operation, "snapshot_hash": SNAPSHOT}, headers=header())
    assert receipt.status_code == 200
    manifest = receipt.json()["manifest"]
    assert manifest["review_count"] == 1
    for kind in ("json", "markdown", "docx"):
        data = api.get(base() + f"/{operation}/artifacts/{kind}", headers=header()).content
        assert hashlib.sha256(data).hexdigest() == manifest["artifacts"][kind]["sha256"]
        if kind == "docx":
            assert any(RULES in p.text for p in Document(io.BytesIO(data)).paragraphs)
        else:
            assert RULES in data.decode()
        if kind == "json":
            exported = json.loads(data)
            assert exported["findings"][0]["evidence_status"] == row["evidence_status"]
            assert exported["human_decisions"][0]["reference_id"] == row["reference_id"]
