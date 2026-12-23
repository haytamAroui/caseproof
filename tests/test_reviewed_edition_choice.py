"""Signed HTTP behavior on two fictional bilingual source editions. No provider or remote database."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from apps.api.dossier_edition_choice import create_edition_choice_router, require_fresh_choices
from apps.api.dossier_journey import DossierStore, canonical
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_edition_resolution import attach, doc, fixture


@pytest.fixture
def rig(tmp_path):
    _, base = fixture(tmp_path)
    fr = next(r for r in base.records if r.language == "fr")
    nl = next(r for r in base.records if r.language == "nl")
    cfg = replace(base, records=(*base.records, replace(fr, version="v0")))
    catalog = doc(base)
    catalog["corpus_pack_sha256"] = cfg.pack_sha256
    hist = next(h for h in catalog["histories"] if h["language"] == "fr")
    hist["intervals"][0].update(edition_id="reviewed-old-fr", pack_version="v0")
    selected = attach(cfg, catalog)
    text = (f"Article 8.5 du Code civil : « {fr.derived_text} XYZ » (version au 2025-01-01).\n"
            f"Artikel 8.5 BW : « {nl.derived_text} » (versie van kracht op 2025-01-01).")
    raw = docx_without_custom_xml(text.splitlines())
    from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
    regions = {r.part: r.text for r in extract_docx_text_regions(raw, count_paragraphs=True).regions}
    checked = build_dossier_legal_check(regions, selected)
    findings = reviewable_legal_findings(checked, regions)
    case, brief, actor = (str(uuid4()) for _ in range(3))
    source = {"version_id": brief, "sha256": hashlib.sha256(raw).hexdigest(), "role": "draft"}
    parent = {"case_id": case, "brief_id": brief, "sources": [source], "findings": findings,
              "legal_check": checked, "schema": "caseproof-dossier-v1"}
    class Store(DossierStore):
        def __init__(self):
            self.receipt_key = b"test-only"
            self.legal_corpus_for = lambda _: selected
            self.write_authorizer = self
            self.active = True
            self.writes = []
            self.reports = {}
        def source_original(self, *args):
            return source, raw
        def current_draft_version(self, *args):
            return brief
        def rpc(self, bearer, case, action, data=None):
            assert action == "edition_authorize"
            if bearer != "signed-reviewer" or not self.active:
                raise HTTPException(403)
            return {"authorized": True}
        def release_actor(self, bearer):
            return {"actor_id": actor}
        def require_current_processing_scope(self, bearer, report):
            assert report["sources"] == [source]
        def frozen_report(self, bearer, case, brief, snapshot, **kwargs):
            return deepcopy(self.reports[snapshot])
        def edition_choose(self, *, bearer, payload):
            child = json.loads(payload["serialized"])
            assert child["legal_edition_choice"]["actor_id"] == actor
            receipt = {**child["legal_edition_choice"], "snapshot_hash": payload["snapshot_hash"]}
            if self.writes and self.writes[-1] != receipt:
                raise HTTPException(412, "snapshot is stale")
            if not self.writes:
                self.writes.append(receipt)
                self.reports[payload["snapshot_hash"]] = child
            return receipt
    store = Store()
    parent["server_receipt"] = store.receipt(parent)
    pin = hashlib.sha256(canonical(parent).encode()).hexdigest()
    parent["snapshot_hash"] = pin
    store.reports[pin] = parent
    app = FastAPI()
    app.include_router(create_edition_choice_router(store))
    return (TestClient(app), store, f"/v2/matters/{case}/briefs/{brief}/dossier/snapshots/{pin}/legal-edition-choices",
            {"authorization": "Bearer signed-reviewer", "If-Match": "snapshot_id:" + pin},
            {"request_id": str(uuid4()), "reference_id": findings[0]["reference_id"],
             "catalog_sha256": selected.edition_catalog.sha256, "edition_id": "reviewed-old-fr"})


def test_internal_authorizer_requirements_and_actor_are_independent(tmp_path):
    from tests.test_write_authorizer import _make_client_and_audit, _signed_post

    client, gateway, _, _ = _make_client_and_audit(tmp_path)
    path = "/v1/writes/reviewed-edition-choice"
    serial = '{"scope":"synthetic"}'
    child = hashlib.sha256(serial.encode()).hexdigest()
    payload = {"case_id": str(uuid4()), "brief_id": str(uuid4()), "request_id": str(uuid4()),
               "parent_snapshot_hash": "b" * 64, "snapshot_hash": child, "serialized": serial}
    assert client.post(path, json=payload).status_code != 200
    assert _signed_post(client, path, dict(payload, actor_id=str(uuid4()))).status_code == 422
    assert _signed_post(client, path, dict(payload, snapshot_hash="a" * 64)).status_code == 422
    assert not gateway.privileged_calls
    gateway.privileged_response = 200, {"actor_id": gateway.actor_id, "snapshot_hash": child}
    assert _signed_post(client, path, payload).status_code == 200
    name, args = gateway.privileged_calls[-1]
    assert name == "caseproof_reviewed_edition_commit" and args["p_actor"] == gateway.actor_id
    gateway.privileged_response = 409, {"code": "23505", "message": "stale snapshot"}
    assert _signed_post(client, path, payload).status_code == 412


def test_lawyer_selects_text_not_claim_or_quote_approval_and_only_for_one_row(rig):
    client, store, path, headers, body = rig
    before = deepcopy(next(iter(store.reports.values())))
    first = client.post(path, headers=headers, json=body)
    assert first.status_code == 200, first.text
    receipt = first.json()
    assert receipt["snapshot_hash"] != before["snapshot_hash"]
    assert store.reports[before["snapshot_hash"]] == before
    new = store.reports[receipt["snapshot_hash"]]
    fr = new["legal_check"]["rows"][0]
    assert fr["status"] == "FAIL" and fr["edition_resolution"]["selected_version"] == "v0"
    assert fr["edition_resolution"]["applicability"] == "human_review_required"
    assert new["legal_check"]["rows"][1:] == before["legal_check"]["rows"][1:]
    assert new["findings"][1:] == before["findings"][1:]
    assert new["sources"] == before["sources"]
    assert store.verify_receipt({k: v for k, v in new.items() if k != "server_receipt"}, new["server_receipt"])
    second = client.post(path, headers=headers, json=body)
    assert second.json() == receipt and len(store.writes) == 1
    assert client.post(path, headers=headers, json=dict(body, request_id=str(uuid4()))).status_code == 412
    store.active = False
    assert client.post(path, headers=headers, json=body).status_code == 403
    with pytest.raises(HTTPException):
        require_fresh_choices(new, None)


@pytest.mark.parametrize(("which", "status"), [
    ("actor", 403), ("precondition", 412), ("edition", 409), ("catalog", 409),
    ("source_path", 422), ("actor_id", 422), ("withdrawn", 409),
])
def test_unapproved_or_stale_never_dispatches_a_write(rig, which, status):
    client, store, path, headers, body = rig
    if which == "actor":
        headers["authorization"] = "Bearer signed-reader"
    elif which == "precondition":
        headers.pop("If-Match")
    elif which == "edition":
        body["edition_id"] = "not-registered"
    elif which == "catalog":
        body["catalog_sha256"] = "f"*64
    elif which == "withdrawn":
        store.legal_corpus_for = lambda _: None
    else:
        body[which] = "untrusted"
    reply = client.post(path, headers=headers, json=body)
    assert reply.status_code == status, reply.text
    assert store.writes == []

def test_frozen_explicit_choice_projects_only_its_exact_child_source_and_actor(rig):
    from application.litigation.statutory_release import statutory_evidence

    client, store, path, headers, body = rig
    receipt = client.post(path, headers=headers, json=body)
    assert receipt.status_code == 200
    data = receipt.json()
    child = store.reports[data["snapshot_hash"]]
    selected = next(row for row in statutory_evidence(child)["rows"] if row["reference_id"] == body["reference_id"])
    choice = selected["lawyer_edition_choice"]
    assert choice == {k: v for k, v in data.items() if k != "snapshot_hash"}
    assert selected["edition_resolution"]["selected_edition_id"] == choice["edition_id"]
    assert selected["edition_resolution"]["applicability"] == "human_review_required"
    assert all("lawyer_edition_choice" not in other for other in statutory_evidence(store.reports[choice["parent_snapshot_hash"]])["rows"])
    bad = deepcopy(child)
    bad["legal_edition_bindings"][body["reference_id"]]["edition_id"] = "different"
    with pytest.raises(ValueError, match="frozen lawyer edition"):
        statutory_evidence(bad)
    # Altering release governance without changing a single article byte must invalidate current selection.
    current = store.legal_corpus_for("ignored")
    with pytest.raises(HTTPException) as changed:
        require_fresh_choices(child, replace(current, reviewed_manifest_sha256="f" * 64))
    assert changed.value.status_code == 412
