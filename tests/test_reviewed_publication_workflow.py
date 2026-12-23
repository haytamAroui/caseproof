"""Authentic app routes over disposable synthetic sources and a local release DB. No live permissions."""

from __future__ import annotations

import io
import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from application.litigation.corpus_release import ReleaseLedger, bind_reviewed_manifest
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.legal_source_registry import DEFAULT_REGISTRY, SourceRegistry
from application.litigation.reviewed_corpus_pack import build_reviewed_candidate, canonical, digest
from application.litigation.statutory_release import statutory_evidence
from apps.api.dossier_journey import DossierStore, create_dossier_router
from apps.api.signed_live_composition import legal_corpus_provider
from infrastructure.legal_sources.reviewed_access import from_environ
from tests.test_reviewed_corpus_pack import setup_case

NOW = datetime.now(UTC)
LATER = NOW + timedelta(days=7)
CASE = "test-matter"
BRIEF = "word-v1"
SNAP = "e" * 64


def install(root, lang):
    resource, pub_id = (f"be.civil.book8.{lang}.justel", f"be.civil.book8.{lang}.enactment")
    db = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    for entry in db["resources"]:
        if entry["resource_id"] in (resource, pub_id):
            entry.update(
                allowed_operations=["store", "extract", "display", "export_original"],
                denied_operations=[],
                reviewed_on="2000-01-01",
                expires_on="2099-12-31",
                rights_evidence="disposable synthetic permissions, not publisher rights",
            )
    (root / "source-registry.json").write_bytes(canonical(db))
    registry = SourceRegistry.from_file(root / "source-registry.json")
    r, pub = registry.require(resource), registry.require(pub_id)
    body = "TEST: le cercle est bleu." if lang == "fr" else "TEST: de cirkel is blauw."
    b, plan, obj = setup_case([("book-8", lang, "8.5", body)])
    objdir = root / "objects"
    objdir.mkdir()

    def save(v):
        raw = v if isinstance(v, bytes) else canonical(v)
        d = digest(raw)
        obj[d] = raw
        (objdir / d).write_bytes(raw)
        return d

    writer, stream = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.add_metadata({"/Title": "TEST ONLY - not official legislation"})
    writer.write(stream)
    pdf = stream.getvalue()
    pdf_sha = save(pdf)
    issue = {
        "publisher_record_id": pub.document_id,
        "publication_date": "2024-01-01",
        "issue_id": "synthetic-not-an-official-issue",
        "language": lang,
    }
    receipt = save(
        {
            "schema_version": 1,
            "publication_resource_id": pub_id,
            "artifact": {
                "sha256": pdf_sha,
                "representation": "original_issue",
                "issue": issue,
                "physical_page_count": 1,
            },
            "link": {
                "resource_id": resource,
                "article": "8.5",
                "expected_issue": issue,
                "relation": "enacted_by",
                "original_sha256": pdf_sha,
                "physical_pdf_page": 1,
                "printed_page": "T-1",
            },
        }
    )
    c = plan["components"][0]
    c.update(resource_id=resource, source_uri=r.url)
    for k in ("inventory_sha256", "rights_receipt_sha256", "acquisition_receipt_sha256"):
        rec = json.loads(obj[c[k]])
        rec["resource_id"] = resource
        if k != "inventory_sha256":
            rec["source_uri"] = r.url
        if k == "acquisition_receipt_sha256":
            cap = json.loads(obj[rec["capture_receipt_sha256"]])
            cap.update(resource_id=resource, source_uri=r.url, document_id=r.document_id)
            rec["capture_receipt_sha256"] = save(cap)
        c[k] = save(rec)
    row = c["provisions"][0]
    reviewed = json.loads(obj[row["review_receipt_sha256"]])
    reviewed.update(resource_id=resource, source_uri=r.url, publication_digests=[receipt])
    row.update(review_receipt_sha256=save(reviewed), publication_digests=[receipt])
    b[0] = replace(b[0], source_uri=r.url, eli_uri=r.url)
    candidate = build_reviewed_candidate(
        b,
        plan_bytes=canonical(plan),
        expected_plan_sha256=digest(canonical(plan)),
        read_evidence=obj.__getitem__,
        resolve_resource=registry.require,
    )
    m, transport = save(candidate.manifest_bytes), save(candidate.pack_bytes)
    release = bind_reviewed_manifest(
        manifest_bytes=candidate.manifest_bytes,
        trusted_manifest_sha256=m,
        pack_sha256=transport,
        parser_build="test",
        acquired_by="test-acquirer",
        rights_versions={resource: 1},
        registry_contains=lambda key: registry.require(key).resource_id == key,
    )
    policy = {
        "schema_version": 1,
        "enabled_reviewers": ["test-reviewer"],
        "releases": {
            release.digest: {
                "manifest_sha256": m,
                "serialized_pack_sha256": transport,
                "review_basis": "synthetic-receipt",
            }
        },
        "approvals": {
            receipt: {
                "reviewer_id": "test-reviewer",
                "receipt_reference": "synthetic-provenance",
                "checks": [
                    "publisher",
                    "issue",
                    "language",
                    "title",
                    "page",
                    "boundaries",
                    "footnotes",
                    "corrections",
                ],
            }
        },
        "rights": [
            {
                "artifact_sha256": pdf_sha,
                "scope": CASE,
                "version": 1,
                "basis": "disposable",
                "starts_at": (NOW - timedelta(days=1)).isoformat(),
                "expires_at": LATER.isoformat(),
                "permitted": ["display", "export_original"],
            }
        ],
    }
    (root / "law-policy.json").write_bytes(canonical(policy))
    ledger = ReleaseLedger(
        root / "releases.sqlite3",
        authorize=lambda a, k: (
            (a, k)
            in {
                ("test-acquirer", "acquire"),
                ("test-reviewer", "review"),
                ("test-publisher", "publish"),
                ("test-operator", "rights"),
                ("test-operator", "withdraw"),
            }
        ),
        verify_reviewed_candidate=lambda c, basis, n: c == release and basis == "synthetic-receipt",
    )
    ledger.record_rights(
        resource, 1, allowed=True, expires=LATER, actor="test-operator", reason="synthetic", now=NOW
    )
    d = ledger.stage(release, now=NOW)
    ledger.review(
        d,
        review_version=1,
        reviewer="test-reviewer",
        approved=True,
        basis="synthetic-receipt",
        expires=LATER,
        now=NOW,
    )
    ledger.publish(d, expected=(None, 0), publisher="test-publisher", reason="synthetic", now=NOW)
    env = {
        "CASEPROOF_REVIEWED_LAW_ROOT": str(root),
        "CASEPROOF_REVIEWED_LAW_MATTER_PINS": json.dumps({CASE: d}),
    }
    return env, policy, ledger, receipt, pdf, body


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_signed_frozen_view_to_reviewed_pdf_revocation_and_history(tmp_path, lang):
    env, policy, ledger, receipt, original, body = install(tmp_path, lang)
    selected = legal_corpus_provider(env)(CASE)
    text = "Article 8.5 du Code civil" if lang == "fr" else "Artikel 8.5 BW"
    regions = {"word/document.xml": text}
    check = build_dossier_legal_check(regions, selected)
    findings = reviewable_legal_findings(check, regions)
    report = {
        "case_id": CASE,
        "brief_id": BRIEF,
        "snapshot_hash": SNAP,
        "legal_check": check,
        "findings": findings,
    }
    frozen = deepcopy(report)
    projected = statutory_evidence(report)
    row = projected["rows"][0]
    assert row["reviewed_provenance"]["publication_digests"] == [receipt]
    assert check["rows"][0]["article_excerpt"] is None and body not in json.dumps(
        projected, ensure_ascii=False
    )

    class Store(DossierStore):
        def __init__(self):
            self.reviewed_law_library = from_environ(env)

        def frozen_report(self, bearer, case, brief, snapshot, *, historical=False):
            if (bearer, case, brief, snapshot, historical) != ("reviewer", CASE, BRIEF, SNAP, True):
                raise HTTPException(404)
            return deepcopy(report)

    app = FastAPI()
    app.include_router(create_dossier_router(Store()))
    client = TestClient(app)
    h = {"Authorization": "Bearer reviewer"}
    base = f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/snapshots/{SNAP}/legal/{findings[0]['reference_id']}"
    url = f"{base}/publications/{receipt}"
    assert client.get(url + "/original", headers={"Authorization": "Bearer other"}).status_code == 404
    assert client.get(url.replace(receipt, "1" * 64) + "/original", headers=h).status_code == 404
    meta = client.get(url + "/metadata", headers=h)
    assert meta.status_code == 200, meta.text
    assert (meta.json()["physical_page"], meta.json()["original_sha256"]) == (1, digest(original))
    file = client.get(url + "/original", headers=h)
    assert file.content == original and file.headers["x-caseproof-snapshot"] == SNAP
    assert client.get(base + "/consolidation", headers=h).status_code == 404
    can_read = deepcopy(policy)
    can_read["rights"].append(
        dict(
            policy["rights"][0],
            artifact_sha256=row["edition_source"]["original_sha256"],
            permitted=["display"],
        )
    )
    (tmp_path / "law-policy.json").write_bytes(canonical(can_read))
    view = client.get(base + "/consolidation", headers=h)
    assert view.status_code == 200 and body in view.json()["text"]
    assert (
        view.json()["basis"] == "consolidation_only"
        and view.json()["article_sha256"] == row["edition_source"]["derived_sha256"]
    )

    assert (
        file.headers["content-disposition"].startswith("attachment")
        and "no-store" in file.headers["cache-control"]
    )
    # Subsequent rights or provenance revocation must fail, including direct original URL after preview.
    edited = deepcopy(policy)
    edited["rights"][0]["permitted"] = ["display"]
    (tmp_path / "law-policy.json").write_bytes(canonical(edited))
    assert client.get(base + "/consolidation", headers=h).status_code == 404
    assert client.get(url + "/original", headers=h).status_code == 404
    edited = deepcopy(policy)
    edited["approvals"] = {}
    (tmp_path / "law-policy.json").write_bytes(canonical(edited))
    assert client.get(url + "/metadata", headers=h).status_code == 404
    (tmp_path / "law-policy.json").write_bytes(canonical(policy))
    assert client.get(url + "/original", headers=h).status_code == 200
    rel = json.loads(env["CASEPROOF_REVIEWED_LAW_MATTER_PINS"])[CASE]
    ledger.withdraw(rel, actor="test-operator", reason="synthetic", now=NOW)
    assert client.get(url + "/original", headers=h).status_code == 404
    with pytest.raises(ValueError, match="unavailable"):
        legal_corpus_provider(env)(CASE)
    assert client.get(base + "/source", headers=h).json()["reviewed_provenance"] == row["reviewed_provenance"]
    assert report == frozen
