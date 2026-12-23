"""Signed router integration. Only the identity, private Storage and SQL transports are disposable.

No synthetic texts, signatures or review receipts are represented as legal sources or human approvals.
The publication library, local release DB, edition selection, citation check, human review boundary,
signed Word renderer and artifact verifier are the same code used by the composed API.
"""

from __future__ import annotations

import io
import json
from copy import deepcopy
from uuid import uuid4

import pytest
from docx import Document
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.reviewed_corpus_pack import digest
from application.litigation.statutory_release import statutory_evidence
from apps.api.access_control import AccessRejected
from apps.api.dossier_export_release import verify_signed_export_artifact
from apps.api.dossier_journey import DossierStore, create_dossier_router
from apps.api.signed_live_composition import legal_corpus_provider
from infrastructure.legal_sources.reviewed_access import from_environ
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_reviewed_publication_workflow import approve, install


@pytest.mark.parametrize(
    ("lang", "label", "when"),
    [
        ("fr", "Article 8.5 du Code civil", "version au 2022-01-01"),
        ("nl", "Artikel 8.5 BW", "versie van kracht op 01/01/2022"),
    ],
)
def test_reviewed_old_edition_real_word_review_and_signed_export(tmp_path, lang, label, when):
    case, brief, actor, doc = (str(uuid4()) for _ in range(4))
    env, policy, _, _, _, _ = install(tmp_path, lang, dated=True, multi_era=True, case=case)
    # No injected resolver or policy callback. Read signed operator policy, edition catalogue, capture/issue
    # bytes and promotion receipts from the same disposable installation for every access.
    config = legal_corpus_provider(env)(case)
    assert config.synthetic_test_dataset and len(config.records) == 4
    old = next(r for r in config.records if r.language == lang and r.version == "era-2020")
    newer = next(r for r in config.records if r.language == lang and r.version == "era-2024")
    assert old.derived_sha256 != newer.derived_sha256
    draft = docx_without_custom_xml([f"{label} : « {old.derived_text} » ({when})."])
    source = {
        "role": "draft",
        "filename": "fictif.docx",
        "document_id": doc,
        "version_id": brief,
        "sha256": digest(draft),
    }

    class Store(DossierStore):
        def __init__(self):
            self.legal_corpus_for = legal_corpus_provider(env)
            self.reviewed_law_library = from_environ(env)
            self.receipt_key = b"disposable signed Word fixture only"
            self.write_authorizer = self
            self.records, self.reviews, self.releases = {}, {}, {}
            self.head = ""

        def rpc(self, bearer, target, action, data=None):
            if (bearer, target) != ("reviewer", case):
                raise HTTPException(404)
            if action == "context":
                return {"bundle_signature": "b" * 64}
            if action == "edition_authorize":
                return {"authorized": True}
            pin = data["snapshot_hash"]
            if action == "snapshot":
                assert pin == digest(data["serialized"].encode())
                self.records[pin] = data["serialized"]
                self.head = pin
                return {}
            if action in ("historical_read", "read"):
                if pin not in self.records or action == "read" and pin != self.head:
                    raise HTTPException(412)
                return {"serialized": self.records[pin]}
            if action == "decisions":
                return {"decisions": self.reviews.get(pin, [])}
            if action == "review":
                assert pin == self.head and not self.reviews.get(pin)
                row = {**data, "reviewer_id": actor, "timestamp": "2026-01-01T10:00:00Z"}
                self.reviews[pin] = [row]
                return row
            raise AssertionError(action)

        def sources(self, bearer, target, *, inspect_pdf=True):
            assert (bearer, target) == ("reviewer", case)
            return [dict(source)], {brief: draft}

        def source_original(self, bearer, target, version, wanted):
            assert (bearer, target, version, wanted) == ("reviewer", case, brief, brief)
            return dict(source), draft

        def current_draft_version(self, bearer, target):
            assert (bearer, target) == ("reviewer", case)
            return brief

        def require_current_processing_scope(self, bearer, report):
            assert bearer == "reviewer" and report["sources"] == [source]

        def release_actor(self, bearer):
            assert bearer == "reviewer"
            return {
                "actor_id": actor,
                "actor_label": "test@example.test",
                "actor_label_type": "confirmed_email",
            }

        def edition_choose(self, *, bearer, payload):
            assert (bearer, payload["case_id"], payload["brief_id"], payload["parent_snapshot_hash"]) == (
                "reviewer",
                case,
                brief,
                self.head,
            )
            serialized = payload["serialized"]
            key = payload["snapshot_hash"]
            assert key == digest(serialized.encode())
            self.records[key] = serialized
            self.head = key
            return {**json.loads(serialized)["legal_edition_choice"], "snapshot_hash": key}

        def export_rpc(self, bearer, target, action, release_id, data):
            assert (bearer, target) == ("reviewer", case)
            if action == "authorize":
                return {"authorized": True}
            if action == "status":
                return self.releases[release_id][0] if release_id in self.releases else {"state": "absent"}
            if action == "release":
                manifest = data["manifest"]
                assert data["human_decisions"] == self.reviews[self.head]
                assert self.verify_receipt(
                    {k: v for k, v in manifest.items() if k != "server_receipt"}, manifest["server_receipt"]
                )
                status = {
                    "state": "released",
                    "release_id": release_id,
                    "brief_id": brief,
                    "snapshot_hash": self.head,
                    "manifest": manifest,
                }
                self.releases[release_id] = (status, data["contents"])
                return status
            if action == "artifact":
                status, contents = self.releases[release_id]
                return {"manifest": status["manifest"], "content_base64": contents[data["format"]]}
            raise AssertionError(action)

    store = Store()
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    @app.exception_handler(AccessRejected)
    async def masked(_, exc):
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)
    api = TestClient(app)
    h = {"Authorization": "Bearer reviewer"}
    root = f"/v2/matters/{case}/briefs/{brief}/dossier"
    parent, _ = store.load("reviewer", case, brief)
    parent_pin = parent["snapshot_hash"]
    row = parent["legal_check"]["rows"][0]
    assert row["reason"] == "edition_choice_required"
    ref = row["reference_id"]
    choice = str(uuid4())
    post = api.post(
        f"{root}/snapshots/{parent_pin}/legal-edition-choices",
        headers={**h, "If-Match": "snapshot_id:" + parent_pin},
        json={
            "request_id": choice,
            "reference_id": ref,
            "catalog_sha256": config.edition_catalog.sha256,
            "edition_id": "book-8-only-2020",
        },
    )
    assert post.status_code == 200, post.text
    child = post.json()["snapshot_hash"]
    frozen = store.frozen_report("reviewer", case, brief, child)
    selected = frozen["legal_check"]["rows"][0]
    assert selected["status"] == "PASS" and selected["source_sha256"] == old.derived_sha256
    assert selected["edition_resolution"]["applicability"] == "human_review_required"
    receipt = selected["reviewed_provenance"]["publication_digests"][0]
    viewer = f"{root}/snapshots/{child}/legal/{ref}/publications/{receipt}"
    meta = api.get(viewer + "/metadata", headers=h)
    original = api.get(viewer + "/original", headers=h)
    assert original.status_code == meta.status_code == 200, (meta.text, original.status_code)
    assert (
        original.headers["x-caseproof-original-sha256"]
        == digest(original.content)
        == meta.json()["original_sha256"]
    )
    assert store.frozen_report("reviewer", case, brief, parent_pin, historical=True) == parent
    request = str(uuid4())
    review = api.post(
        root + "/reviews",
        headers={**h, "If-Match": "snapshot_id:" + child, "Idempotency-Key": request},
        json={
            "snapshot_hash": child,
            "reference_id": ref,
            "request_id": request,
            "decision": "CONFIRMED_QUALIFIED",
            "rationale": "Reviewed synthetic archived source; applicability reserved.",
            "reviewed_region_ids": [],
        },
    )
    assert review.status_code == 200, review.text
    release = str(uuid4())
    result = api.post(
        root + "/releases",
        headers=h,
        json={
            "release_id": release,
            "snapshot_hash": child,
            "release_acknowledged": True,
            "acknowledgement_version": "caseproof-release-ack-v1",
        },
    )
    assert result.status_code == 200, result.text
    path = f"{root}/releases/{release}/artifacts/docx"
    download = api.get(path, headers=h)
    assert download.status_code == 200, download.text[:200] if download.status_code != 200 else ""
    manifest = result.json()["manifest"]
    projection = statutory_evidence(frozen)
    assert projection["dataset_scope"] == "synthetic_fixture_not_authority"
    assert projection["reviewed_manifest_sha256"] == config.reviewed_manifest_sha256
    assert choice in json.dumps(projection) and parent_pin in json.dumps(projection)
    verify_signed_export_artifact(
        manifest,
        download.content,
        kind="docx",
        verify_receipt=store.verify_receipt,
        expected_case_id=case,
        expected_brief_id=brief,
        expected_release_id=release,
        expected_snapshot_hash=child,
        expected_source_sha256=digest(draft),
        expected_review_request_ids=[request],
        expected_statutory_evidence=projection,
    )
    word = " ".join(p.text for p in Document(io.BytesIO(download.content)).paragraphs)
    assert "book-8-only-2020" in word and "not legal authority" in word
    revoked = deepcopy(policy)
    for grant in revoked["rights"]:
        if grant["artifact_sha256"] == old.original_sha256:
            grant["permitted"].remove("export_citation")
    approve(tmp_path, revoked)
    assert api.get(path, headers=h).status_code == 404
    assert store.frozen_report("reviewer", case, brief, child) == frozen
