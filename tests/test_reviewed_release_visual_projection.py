"""Large, valid synthetic PNG payloads and genuine snapshot/release integrity checks."""

from __future__ import annotations

import base64
import copy
import io
import json
import random
from collections import Counter
from types import MethodType, SimpleNamespace
from uuid import uuid4

import pytest
from docx import Document
from PIL import Image

from application.litigation.report_projection import render_dossier_export
from application.litigation.reviewed_release_projection import (
    PROJECTION_NOTICE,
    PROJECTION_SCHEMA,
    project_reviewed_release,
)
from apps.api.dossier_export_release import LIMITS, _checked_artifacts, verify_signed_export_artifact
from apps.api.dossier_journey import DossierStore, _budget_snapshot_crops, canonical
from tests import test_f6_reviewed_exports as f6
from tests.test_filing_pdf_parity import _pdf_bytes


def png_payload(seed: int) -> dict[str, str]:
    # Actual bounded RGB PNG, rather than fictitious repeated base64 characters.
    image = Image.frombytes("RGB", (256, 192), random.Random(seed).randbytes(256 * 192 * 3))
    out = io.BytesIO()
    image.save(out, format="PNG")
    raw = out.getvalue()
    Image.open(io.BytesIO(raw)).verify()
    assert 0 < len(raw) < 200_000
    return {"crop_sha256": f6.sha(raw), "crop_base64": base64.b64encode(raw).decode()}


def large_frozen_store(monkeypatch):
    api, store = f6.client()
    report = copy.deepcopy(store.report)
    sources = []
    data = {}
    reads = Counter()
    for i, raw in enumerate([store.original, b"Pieces 1-50"] + [_pdf_bytes([f"Synthetic exhibit {n}"]) for n in range(50)]):
        version = f6.BRIEF if i == 0 else str(uuid4())
        role = "draft" if i == 0 else "inventory" if i == 1 else "exhibit"
        row = dict(version_id=version, document_id=str(uuid4()), role=role, sha256=f6.sha(raw),
                   byte_length=len(raw), media_type=("application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                   if i == 0 else "text/plain" if i == 1 else "application/pdf"), filename=f"synthetic-{i}",
                   version_number=1)
        sources.append(row)
        data[version] = raw
    report["sources"] = sources
    report["visual_pages"] = {}
    for i, source in enumerate(sources[2:14]):
        region = {**png_payload(i), "region_id": f6.sha(f"region-{i}".encode()),
                  "original_sha256": source["sha256"], "page_number": 1,
                  "bbox": [0, 0, 256, 192], "representation_id": f"synthetic-raster-{i}",
                  "state": "ocr_unreliable", "reason": "synthetic uncertainty"}
        if i == 0:
            region["reread"] = {**png_payload(99), "dpi": 300, "status": "unresolved", "token_text": "dû"}
            report["findings"][0].update(version_id=source["version_id"], pdf_page=1, page_mapping="mapped",
                                         fidelity="representation_conflict", support="not_assessed",
                                         technical_check="unresolved",
                                         visual_assessment={"state": "ocr_unreliable", "regions": [copy.deepcopy(region)]})
            store.decisions[0]["reviewed_region_ids"] = [region["region_id"]]
        report["visual_pages"][f'{source["version_id"]}:1'] = {"regions": [region], "page_number": 1}
    report["findings"].append({"reference_id": "ref-2", "technical_check": "unresolved",
                               "support": "not_assessed", "visual_assessment": {"regions": []}})
    report.pop("snapshot_hash")
    _budget_snapshot_crops(report)
    report["server_receipt"] = store.receipt(report)
    serialized = canonical(report)
    assert LIMITS["json"] < len(serialized.encode()) < 4_500_000
    snapshot = f6.sha(serialized.encode())
    monkeypatch.setattr(f6, "SNAPSHOT", snapshot)
    store.report = {**report, "snapshot_hash": snapshot}

    def read(bearer, case, document_id, version_id):
        assert bearer == "signed" and case == f6.CASE
        assert any(row["version_id"] == version_id and row["document_id"] == document_id for row in sources)
        reads[version_id] += 1
        return data[version_id]

    # Use the actual signed report HMAC, source binding and raw byte verifier;
    # only replace the private remote transport with synthetic in-memory data.
    store.client = SimpleNamespace(bundle_manifest=lambda bearer, case: {"sources": sources},
                                   library=SimpleNamespace(read=lambda **kwargs: read(
                                       kwargs["bearer"], kwargs["case_id"], kwargs["document_id"], kwargs["version_id"])))
    store.receipt_key = b"synthetic-release-test-key"
    original_rpc = store.rpc
    store.rpc = lambda bearer, case, action, args: ({"serialized": serialized} if action == "read"
                                                   else original_rpc(bearer, case, action, args))
    store.verify_receipt = MethodType(DossierStore.verify_receipt, store)
    store.frozen_report = MethodType(DossierStore.frozen_report, store)
    store.reopen_originals = MethodType(DossierStore.reopen_originals, store)
    store.reopen = MethodType(DossierStore.reopen, store)
    store.sources = MethodType(DossierStore.sources, store)
    store._fetch_sources = DossierStore._fetch_sources
    store._snapshot_sources_match = DossierStore._snapshot_sources_match
    return api, store, serialized, reads


def test_large_signed_release_projects_binary_only_preserves_snapshot_and_all_artifacts(monkeypatch):
    api, store, serialized, reads = large_frozen_store(monkeypatch)
    snapshot = f6.SNAPSHOT
    preview = api.get(f6.base() + "/preview?snapshot_hash=" + snapshot, headers=f6.header())
    assert preview.status_code == 200 and PROJECTION_NOTICE in preview.json()["limitations"]
    assert preview.json()["review_completeness"]["can_release_partial"] is True
    release_id = str(uuid4())
    command = {"release_id": release_id, "snapshot_hash": snapshot, "release_type": "partial_review",
               "partial_acknowledged": True}
    result = api.post(f6.base(), headers=f6.header(), json=command)
    assert result.status_code == 200, result.text
    manifest = result.json()["manifest"]
    projection = manifest["visual_export_projection"]
    assert projection["schema"] == PROJECTION_SCHEMA and projection["snapshot_hash"] == snapshot
    assert projection["inline_crop_payloads_included"] is False
    assert projection["crop_payload_occurrences_omitted"] == 15
    assert PROJECTION_NOTICE in manifest["limitations"]
    assert manifest["review_completeness"]["release_type"] == "partial_review"
    assert manifest["review_completeness"]["review_complete"] is False
    assert len(manifest["sources"]) == 52
    assert reads == Counter({row["version_id"]: 2 for row in store.report["sources"]})

    downloaded = {}
    for kind in ("json", "markdown", "docx"):
        path = f6.base() + f"/{release_id}/artifacts/{kind}"
        response = api.get(path, headers=f6.header())
        assert response.status_code == 200
        assert 0 < len(response.content) <= LIMITS[kind]
        assert response.headers["X-CaseProof-Export-SHA256"] == manifest["artifacts"][kind]["sha256"]
        verified = verify_signed_export_artifact(
            manifest, response.content, kind=kind, verify_receipt=store.verify_receipt,
            expected_case_id=f6.CASE, expected_brief_id=f6.BRIEF,
            expected_release_id=release_id, expected_snapshot_hash=snapshot,
            expected_source_sha256=f6.sha(store.original),
            expected_review_request_ids=[store.decisions[0]["request_id"]],
            expected_review_sha256=f6.sha(canonical(store.decisions).encode()),
        )
        assert verified["verified"] is True
        downloaded[kind] = response.content

    exported = json.loads(downloaded["json"])
    assert exported["visual_export_projection"] == projection
    assert exported["findings"][0]["support"] == "not_assessed"
    assert exported["findings"][0]["fidelity"] == "representation_conflict"
    assert exported["findings"][1]["technical_check"] == "unresolved"
    assert exported["human_decisions"] == store.decisions
    assert exported["sources"] == store.report["sources"]
    frozen_region = store.report["findings"][0]["visual_assessment"]["regions"][0]
    exported_region = exported["findings"][0]["visual_assessment"]["regions"][0]
    assert exported_region["crop_sha256"] == frozen_region["crop_sha256"]
    assert exported_region["bbox"] == frozen_region["bbox"] and exported_region["region_id"] == frozen_region["region_id"]
    assert exported_region["reread"]["crop_sha256"] == frozen_region["reread"]["crop_sha256"]
    assert exported_region["reread"]["token_text"] == "dû"
    assert exported_region["reread"]["crop_payload_omitted_from_reviewed_release"] is True
    assert b'"crop_base64"' not in downloaded["json"] and b'"crop_base64"' not in downloaded["markdown"]
    assert PROJECTION_NOTICE in downloaded["markdown"].decode()
    assert any("partial_review" in para.text for para in Document(io.BytesIO(downloaded["docx"])).paragraphs)
    assert f6.sha(serialized.encode()) == snapshot
    assert canonical({k: v for k, v in store.report.items() if k != "snapshot_hash"}) == serialized
    # The canonical REST/MCP serializer is untouched: only the signed new
    # release derivative has the binary omission policy.
    full_json = render_dossier_export({**store.report, "human_decisions": store.decisions}, "json")
    assert '"crop_base64"' in full_json and '"visual_export_projection"' not in full_json
    # Historical reopening serves exact released bytes; no regeneration from
    # the current document or projection even after a later draft is active.
    store.active = str(uuid4())
    for kind, original in downloaded.items():
        assert api.get(f6.base() + f"/{release_id}/artifacts/{kind}", headers=f6.header()).content == original


def test_compaction_never_truncates_other_oversized_metadata_or_blindly_drops_invalid_crop():
    _, store = f6.client()
    report = {**store.report, "human_decisions": store.decisions, "abstentions": ["X" * LIMITS["json"]]}
    from fastapi import HTTPException

    with pytest.raises(HTTPException, match="export exceeds supported size") as exc:
        _checked_artifacts(report, store.original)
    assert exc.value.status_code == 422
    report["visual_pages"] = {"p": {"regions": [{**png_payload(123), "crop_sha256": "0" * 64}]}}
    with pytest.raises(ValueError, match="frozen crop digest mismatch"):
        project_reviewed_release(report)
