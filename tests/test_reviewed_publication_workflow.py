"""Authentic app routes over disposable synthetic sources and a local release DB. No live permissions."""

from __future__ import annotations

import io
import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from pypdf import PdfWriter

from application.litigation.corpus_release import ReleaseLedger, bind_reviewed_manifest
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.legal_source_registry import DEFAULT_REGISTRY, SourceRegistry
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
)
from application.litigation.reviewed_corpus_pack import build_reviewed_candidate, canonical, digest
from application.litigation.reviewed_selection import PublicationBinding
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


_TEST_SIGNER = Ed25519PrivateKey.generate()  # test-only. Application holds no signing key.


def trust_path(root):
    return root.with_name(root.name + ".test-operator-current")


def approve(root, policy):
    raw = canonical(policy)
    (root / "law-policy.json").write_bytes(raw)
    (root / "law-policy.ed25519").write_bytes(_TEST_SIGNER.sign(raw))
    trust_path(root).write_text(digest(raw), encoding="ascii")


def install(root, lang, *, dated=False, multi_era=False, case=CASE):
    resource, pub_id = (f"be.civil.book8.{lang}.justel", f"be.civil.book8.{lang}.enactment")
    db = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    langs = ("fr", "nl") if multi_era else (lang,)
    permitted = {f"be.civil.book8.{lng}.{rep}" for lng in langs for rep in ("justel", "enactment")}
    for entry in db["resources"]:
        if entry["resource_id"] in permitted:
            entry.update(
                allowed_operations=["store", "extract", "display", "export_original", "export_citation"],
                denied_operations=[],
                reviewed_on="2000-01-01",
                expires_on="2099-12-31",
                rights_evidence="disposable synthetic permissions, not publisher rights",
            )
    (root / "source-registry.json").write_bytes(canonical(db))
    registry = SourceRegistry.from_file(root / "source-registry.json")

    def component(year, lang):
        resource, pub_id = f"be.civil.book8.{lang}.justel", f"be.civil.book8.{lang}.enactment"
        r, pub = registry.require(resource), registry.require(pub_id)
        body = "TEST: le cercle est bleu." if lang == "fr" else "TEST: de cirkel is blauw."
        if year == "2020":
            body = "TEST: le cercle est rouge." if lang == "fr" else "TEST: de cirkel is rood."
        b, plan, obj = setup_case([("book-8", lang, "8.5", body)], source_year=year)
        objdir = root / "objects"
        objdir.mkdir(exist_ok=True)

        def save(v):
            raw = v if isinstance(v, bytes) else canonical(v)
            d = digest(raw)
            obj[d] = raw
            (objdir / d).write_bytes(raw)
            return d

        writer, stream = PdfWriter(), io.BytesIO()
        writer.add_blank_page(width=200, height=200)
        writer.add_metadata({"/Title": f"TEST ONLY {year} {lang} - not official legislation"})
        writer.write(stream)
        pdf = stream.getvalue()
        pdf_sha = save(pdf)
        issue = {
            "publisher_record_id": pub.document_id,
            "publication_date": f"{year}-01-01",
            "issue_id": "synthetic-not-an-official-issue",
            "language": lang,
        }
        artifact = TypeAdapter(PublicationArtifact).validate_json(
            canonical(
                {
                    "sha256": pdf_sha,
                    "representation": "original_issue",
                    "issue": issue,
                    "physical_page_count": 1,
                }
            )
        )
        link = TypeAdapter(PublicationEvidence).validate_json(
            canonical(
                {
                    "resource_id": resource,
                    "article": "8.5",
                    "expected_issue": issue,
                    "relation": "enacted_by",
                    "original_sha256": pdf_sha,
                    "physical_pdf_page": 1,
                    "printed_page": "T-1",
                }
            )
        )
        checks = frozenset(
            {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"}
        )
        publication = PublicationBinding(
            link,
            artifact,
            ProvenanceApproval("test-reviewer", link, "synthetic-provenance", checks),
            EditionRightsRegistry(()),
            lambda _: pdf,
        )
        receipt = save(publication.receipt_bytes())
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
        return b, plan, obj, pdf, pdf_sha, receipt, body

    b, plan, obj, pdf, pdf_sha, receipt, body = component("2024", lang)
    c = plan["components"][0]
    entries = [(c, pdf_sha, receipt, pub_id, "2024")]
    if multi_era:
        assert dated
        c["record_version"] = "era-2024"
        plan.update(schema="caseproof-reviewed-input-v2", chosen_versions={c["act"]: "era-2024"})
        for lng, year in (
            (lng, yr) for lng in langs for yr in ("2020", "2024") if (lng, yr) != (lang, "2024")
        ):
            bs, another, objects, _, orig, ev, _ = component(year, lng)
            other = another["components"][0]
            other["record_version"] = "era-" + year
            plan["components"].append(other)
            b += bs
            obj.update(objects)
            entries.append((other, orig, ev, f"be.civil.book8.{lng}.enactment", year))

    def save(value):
        raw = value if isinstance(value, bytes) else canonical(value)
        key = digest(raw)
        (root / "objects" / key).write_bytes(raw)
        return key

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
        rights_versions={e[0]["resource_id"]: 1 for e in entries},
        registry_contains=lambda key: registry.require(key).resource_id == key,
    )
    meta = json.loads(candidate.manifest_bytes)
    catalog = None
    if dated:
        histories = []
        for lng in langs:
            intervals = []
            for item, _, ev, _, year in sorted(entries, key=lambda e: e[-1]):
                if item["language"] != lng:
                    continue
                intervals.append(
                    {
                        "edition_id": item["edition_id"],
                        "pack_version": item.get("record_version", plan["pack_version"]),
                        "source_sha256": item["original_sha256"],
                        "article_sha256": item["provisions"][0]["article_sha256"],
                        "source_evidence_sha256": ev,
                        "effective_from": f"{year}-01-01",
                        "effective_to_exclusive": "2024-01-01" if year == "2020" else None,
                        "reviewed_open_end": year != "2020",
                    }
                )
            histories.append(
                {
                    "act": c["act"],
                    "subdivision": c["subdivision"],
                    "language": lng,
                    "article": "8.5",
                    "coverage_from": intervals[0]["effective_from"],
                    "coverage_until_exclusive": "2025-01-01",
                    "intervals": intervals,
                }
            )
        cat = {
            "schema_version": 1,
            "purpose": "reviewed_publication_history",
            "reviewed_as_of": "2024-12-31T12:00:00Z",
            "corpus_pack_sha256": meta["logical_pack_sha256"],
            "histories": histories,
        }
        catalog = save(cat)
    policy = {
        "schema_version": 1,
        "registry_sha256": digest((root / "source-registry.json").read_bytes()),
        "enabled_reviewers": ["test-reviewer"],
        "releases": {
            release.digest: {
                "dataset_scope": "synthetic_rehearsal",
                "catalog_sha256": catalog,
                "manifest_sha256": m,
                "serialized_pack_sha256": transport,
                "review_basis": "synthetic-receipt",
            }
        },
        "approvals": {
            receipt: {
                "publication_resource_id": pub_id,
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
                "scope": case,
                "version": 1,
                "basis": "disposable",
                "starts_at": (NOW - timedelta(days=1)).isoformat(),
                "expires_at": LATER.isoformat(),
                "permitted": ["display", "export_original"],
            }
        ],
    }
    policy["rights"].append(
        dict(
            policy["rights"][0],
            artifact_sha256=c["original_sha256"],
            permitted=["store", "extract", "export_citation"],
        )
    )
    for item, orig, ev, pub_ref, year in entries[1:]:
        policy["approvals"][ev] = dict(policy["approvals"][receipt], publication_resource_id=pub_ref)
        policy["rights"] += [
            dict(policy["rights"][0], artifact_sha256=orig),
            dict(policy["rights"][1], artifact_sha256=item["original_sha256"]),
        ]
    approve(root, policy)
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
        verify_reviewed_candidate=lambda c, basis, n: (
            c.digest == release.digest and basis == "synthetic-receipt"
        ),
    )
    for key in {entry[0]["resource_id"] for entry in entries}:
        ledger.record_rights(
            key, 1, allowed=True, expires=LATER, actor="test-operator", reason="synthetic", now=NOW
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
        "CASEPROOF_REVIEWED_LAW_POLICY_PUBLIC_KEY": _TEST_SIGNER.public_key().public_bytes_raw().hex(),
        "CASEPROOF_REVIEWED_LAW_POLICY_PIN_FILE": str(trust_path(root)),
        "CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE": "YES",
        **({"CASEPROOF_EDITION_CATALOG_PINS": json.dumps({case: catalog})} if dated else {}),
        "CASEPROOF_REVIEWED_LAW_MATTER_PINS": json.dumps({case: d}),
    }
    return env, policy, ledger, receipt, pdf, body


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_signed_frozen_view_to_reviewed_pdf_revocation_and_history(tmp_path, lang):
    env, policy, ledger, receipt, original, body = install(tmp_path, lang, dated=True)
    selected = legal_corpus_provider(env)(CASE)
    text = "Article 8.5 du Code civil" if lang == "fr" else "Artikel 8.5 BW"
    text += " version au 2024-06-01" if lang == "fr" else " versie van kracht op 01/06/2024"
    assert selected.synthetic_test_dataset is True and selected.edition_catalog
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
    assert check["dataset_scope"] == "synthetic_fixture_not_authority"
    assert check["rows"][0]["edition_resolution"]["source_evidence_sha256"] == receipt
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
            permitted=["store", "extract", "display"],
            version=2,
        )
    )
    approve(tmp_path, can_read)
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
    approve(tmp_path, edited)
    assert client.get(base + "/consolidation", headers=h).status_code == 404
    assert client.get(url + "/original", headers=h).status_code == 404
    edited = deepcopy(policy)
    edited["approvals"] = {}
    approve(tmp_path, edited)
    assert client.get(url + "/metadata", headers=h).status_code == 404
    approve(tmp_path, policy)
    assert client.get(url + "/original", headers=h).status_code == 200
    rel = json.loads(env["CASEPROOF_REVIEWED_LAW_MATTER_PINS"])[CASE]
    ledger.withdraw(rel, actor="test-operator", reason="synthetic", now=NOW)
    assert client.get(url + "/original", headers=h).status_code == 404
    with pytest.raises(ValueError, match="unavailable"):
        legal_corpus_provider(env)(CASE)
    assert client.get(base + "/source", headers=h).json()["reviewed_provenance"] == row["reviewed_provenance"]
    assert report == frozen


@pytest.mark.parametrize(
    "attack",
    [
        "unsigned",
        "wrong_signer",
        "rolled_back",
        "wrong_registry",
        "forged_approval",
        "missing_acquisition_right",
        "foreign_scope",
        "wrong_catalog",
        "wrong_pack",
        "unexpected_synthetic",
        "cross_dossier",
    ],
)
def test_operator_load_refuses_untrusted_inputs_without_injected_approval(tmp_path, attack):
    env, policy, _, receipt, _, _ = install(tmp_path, "fr", dated=True)
    if attack == "unsigned":
        (tmp_path / "law-policy.ed25519").unlink()
    elif attack == "wrong_signer":
        (tmp_path / "law-policy.ed25519").write_bytes(Ed25519PrivateKey.generate().sign(canonical(policy)))
    elif attack == "rolled_back":
        older = (tmp_path / "law-policy.json").read_bytes()
        older_sig = (tmp_path / "law-policy.ed25519").read_bytes()
        policy["approvals"] = {}
        approve(tmp_path, policy)
        (tmp_path / "law-policy.json").write_bytes(older)
        (tmp_path / "law-policy.ed25519").write_bytes(older_sig)
    elif attack == "wrong_registry":
        with (tmp_path / "source-registry.json").open("ab") as f:
            f.write(b" ")
    elif attack == "forged_approval":
        policy["approvals"][receipt]["receipt_reference"] = "different-review"
        approve(tmp_path, policy)
    elif attack in ("missing_acquisition_right", "foreign_scope"):
        if attack == "foreign_scope":
            policy["rights"][1]["scope"] = "different-matter"
        else:
            policy["rights"][1]["permitted"] = ["display"]
        approve(tmp_path, policy)
    elif attack == "wrong_catalog":
        env["CASEPROOF_EDITION_CATALOG_PINS"] = json.dumps({CASE: "c" * 64})
    elif attack == "wrong_pack":
        next(iter(policy["releases"].values()))["serialized_pack_sha256"] = "c" * 64
        approve(tmp_path, policy)
    elif attack == "unexpected_synthetic":
        env.pop("CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE")
    elif attack == "cross_dossier":
        env["CASEPROOF_REVIEWED_LAW_MATTER_PINS"] = json.dumps(
            {"different-matter": next(iter(policy["releases"]))}
        )
    with pytest.raises(ValueError):
        legal_corpus_provider(env)(CASE if attack != "cross_dossier" else "different-matter")


def test_citation_only_rechecks_rights_without_opening_source_or_original(tmp_path, monkeypatch):
    env, policy, _, _, _, _ = install(tmp_path, "nl", dated=True)
    lib = from_environ(env)
    m = next(iter(policy["releases"].values()))["manifest_sha256"]
    original = lib._object

    def read_only_citation(key, *args):
        assert key == m
        return original(key, *args)

    monkeypatch.setattr(lib, "_object", read_only_citation)
    assert lib.require_citation_export(CASE, manifest_sha256=m) is None
    with pytest.raises(ValueError):
        lib.require_citation_export(CASE, manifest_sha256="b" * 64)
    with pytest.raises(ValueError):
        lib.require_citation_export("other-case", manifest_sha256=m)
    policy["rights"][1]["permitted"] = ["store", "extract", "display"]
    approve(tmp_path, policy)
    with pytest.raises(ValueError):
        lib.require_citation_export(CASE, manifest_sha256=m)
