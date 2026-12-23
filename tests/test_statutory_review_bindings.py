"""Synthetic fixtures. No official law, application date, or legal support is certified."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from application.litigation.belgian_corpus_reference import build_belgian_reference_pack
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.statutory_release import statutory_evidence

REGION = "word/document.xml"
QUOTES = {
    "fr": ("Article 8.8 du Code civil", "Admissibilité des modes de preuve. Hormis les cas où la loi en dispose autrement, la preuve peut être rapportée par tous modes de preuve."),
    "nl": ("Artikel 8.8 BW", "Toelaatbaarheid van bewijsmiddelen. Behoudens de gevallen waarin de wet anders bepaalt, kan het bewijs worden geleverd door alle bewijsmiddelen."),
}


def _frozen(lang: str, suffix: str = "", *, wrong_word: bool = False) -> dict[str, Any]:
    cite, text = QUOTES[lang]
    if wrong_word:
        text = text.replace("preuve.", "argent.") if lang == "fr" else text.replace("bewijsmiddelen.", "bedragen.")
    regions = {REGION: f"{cite} : «{text}»{suffix}"}
    check = build_dossier_legal_check(regions, build_belgian_reference_pack().config)
    return {"legal_check": check, "findings": reviewable_legal_findings(check, regions)}


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_locator_attached_to_long_quote_not_certified(lang: str) -> None:
    report = _frozen(lang, " (§ 99).")
    row = report["legal_check"]["rows"][0]
    assert (row["status"], row["reason"]) == ("UNDETERMINED", "sub_article_locator_not_checked_in_corpus")
    assert row["edition_source"]["language"] == lang
    assert row["edition_source"]["source_kind"] == "synthetic"
    assert row["quote"] == QUOTES[lang][1]
    assert _frozen(lang, " (§ 99).", wrong_word=True)["legal_check"]["rows"][0]["status"] == "FAIL"
    for other in (". (§ 99).", "\n(§ 99).", "; art. 8.5, § 2."):
        assert _frozen(lang, other)["legal_check"]["rows"][0]["status"] == "PASS"


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_statutory_release_binds_exact_frozen_rows_and_no_raw_contents(lang: str) -> None:
    report = _frozen(lang)
    law = statutory_evidence(report)
    assert law is not None
    assert law["claim_support"] == "not_assessed"
    assert law["corpus_pack_sha256"] == report["legal_check"]["corpus_pack_sha256"]
    bound = law["rows"][0]
    row = report["legal_check"]["rows"][0]
    assert (bound["edition_source"], bound["finding_basis_sha256"]) == (
        row["edition_source"], report["findings"][0]["legal_basis_sha256"],
    )
    assert bound["edition_source"]["derived_sha256"] == row["source_sha256"]
    assert row["draft_context"] not in str(law) and row["quote"] not in str(law)
    changed = deepcopy(report)
    changed["legal_check"]["rows"][0]["edition_source"]["original_sha256"] = "0"*64
    with pytest.raises(ValueError, match="frozen finding"):
        statutory_evidence(changed)
    assert statutory_evidence({"legal_check": {"rows": []}}) is None


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_signed_docx_checks_frozen_statute_independently_of_manifest(lang: str) -> None:
    from apps.api.dossier_export_release import verify_signed_export_artifact
    from tests.test_signed_export_integrity import _build_signed_fixture, _verifier

    manifest, artifact, meta = _build_signed_fixture(lang=lang)
    expected = statutory_evidence(_frozen(lang))
    verifier = {
        "kind": "docx", "verify_receipt": _verifier(meta["secret"]),
        **{"expected_" + k: meta[k] for k in ("case_id", "brief_id", "release_id", "snapshot_hash")},
    }
    assert manifest["statutory_evidence"] == expected
    assert verify_signed_export_artifact(manifest, artifact, expected_statutory_evidence=expected, **verifier)["verified"]
    other = statutory_evidence(_frozen("nl" if lang == "fr" else "fr"))
    with pytest.raises(ValueError, match="STATUTORY_EVIDENCE_BINDING_MISMATCH"):
        verify_signed_export_artifact(manifest, artifact, expected_statutory_evidence=other, **verifier)


def test_real_source_routes_bind_each_snapshot_before_comparing_and_never_serve_text() -> None:
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from apps.api.dossier_journey import DossierStore, create_dossier_router

    fr, nl = _frozen("fr"), _frozen("nl")
    a, b, c = ("a" * 64, "b" * 64, "c" * 64)
    refs = {a: fr, b: fr, c: nl}
    reads: list[str] = []

    class Reader(DossierStore):
        def __init__(self) -> None:
            pass

        def frozen_report(self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False) -> dict[str, Any]:
            assert historical
            reads.append(snapshot)
            if case != "own" or bearer != "signed" or snapshot not in refs or brief != snapshot[:1]:
                raise HTTPException(404)
            return {**refs[snapshot], "case_id": case, "brief_id": brief, "snapshot_hash": snapshot}

    app = FastAPI()
    app.include_router(create_dossier_router(Reader()))
    client = TestClient(app)
    auth = {"Authorization": "Bearer signed"}
    ref = fr["findings"][0]["reference_id"]
    base = f"/v2/matters/own/briefs/a/dossier/snapshots/{a}/legal/{ref}"
    meta = client.get(base + "/source", headers=auth)
    assert meta.status_code == 200 and "no-store" in meta.headers["cache-control"]
    assert meta.json()["edition_source"]["derived_sha256"] == fr["legal_check"]["rows"][0]["source_sha256"]
    assert QUOTES["fr"][1] not in meta.text and meta.json()["mode"] == "metadata_only"
    params = {"other_brief_id": "b", "other_snapshot_hash": b, "other_reference_id": ref}
    compare = client.get(base + "/compare", params=params, headers=auth)
    assert reads[-2:] == [a, b]
    assert compare.status_code == 200 and compare.json()["same_text"] and not compare.json()["pin_changed"]
    assert client.get(base + "/compare", params={**params, "other_brief_id": "not-granted"}, headers=auth).status_code == 404
    assert client.get(base.replace("/own/", "/foreign/") + "/source", headers=auth).status_code == 404
    other = {**params, "other_brief_id": "c", "other_snapshot_hash": c, "other_reference_id": nl["findings"][0]["reference_id"]}
    assert client.get(base + "/compare", params=other, headers=auth).status_code == 409


def test_pack_changed_during_verification_does_not_save_snapshot() -> None:
    import hashlib

    from fastapi import HTTPException

    from apps.api.dossier_journey import DossierStore
    from tests.signed_composed_rig import docx_without_custom_xml

    draft = docx_without_custom_xml(["Article 8.8 du Code civil."])
    cfg = build_belgian_reference_pack().config
    reads = iter((cfg, None))
    writes: list[str] = []

    class ChangingStore(DossierStore):
        def __init__(self) -> None:
            self.receipt_key = b"fixture-secret"
            self.legal_corpus_for = lambda _: next(reads)

        def rpc(self, bearer, case, action, data=None):  # type: ignore[no-untyped-def]
            if action == "context":
                return {"bundle_signature": "fixture"}
            writes.append(action)
            return {}

        def sources(self, bearer, case, *, inspect_pdf=True):  # type: ignore[no-untyped-def]
            return [{"role": "draft", "version_id": "draft", "sha256": hashlib.sha256(draft).hexdigest()}], {"draft": draft}

    with pytest.raises(HTTPException, match="statutory sources changed") as exc:
        ChangingStore().load("signed", "case", "draft")
    assert exc.value.status_code == 412 and writes == []


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_exports_do_not_copy_publisher_text_and_do_not_mutate_historical_report(language: str) -> None:
    import io
    import json
    from zipfile import ZipFile

    from application.litigation.report_projection import render_dossier_export
    from infrastructure.parsers.dossier_docx_export import annotated_docx
    from tests.test_signed_export_integrity import _minimal_docx

    report = _frozen(language)
    report.update(case_id="synthetic", brief_id="fixture", snapshot_hash="0"*64,
                  coverage={}, human_decisions=[], abstentions=[])
    draft = _minimal_docx("Synthetic Word paragraph.")
    before = deepcopy(report)
    projected = json.loads(render_dossier_export(report, "json"))
    assert projected["legal_check"]["rows"][0]["article_excerpt"] is None
    assert QUOTES[language][1] not in json.dumps(projected, ensure_ascii=False)
    assert QUOTES[language][1] not in render_dossier_export(report, "markdown")
    with ZipFile(io.BytesIO(annotated_docx(draft, report))) as archive:
        text = archive.read("word/document.xml").decode("utf-8")
    assert QUOTES[language][1] not in text
    assert report["legal_check"]["rows"][0]["edition_source"]["original_sha256"] in text
    assert report == before

@pytest.mark.parametrize("language", ["fr", "nl"])
def test_signed_statutory_projection_preserves_synthetic_label_and_independent_manifest(language: str) -> None:
    from io import BytesIO
    from zipfile import ZipFile

    from infrastructure.parsers.dossier_docx_export import annotated_docx
    from tests.test_signed_export_integrity import _minimal_docx

    report = _frozen(language)
    report["legal_check"].update(dataset_scope="synthetic_fixture_not_authority", reviewed_manifest_sha256="b" * 64)
    report.update(case_id="synthetic", brief_id="fixture", snapshot_hash="0" * 64,
                  coverage={}, human_decisions=[], abstentions=[])
    law = statutory_evidence(report)
    assert law and law["dataset_scope"] == "synthetic_fixture_not_authority" and law["reviewed_manifest_sha256"] == "b" * 64
    with ZipFile(BytesIO(annotated_docx(_minimal_docx("Synthetic only."), report))) as word:
        xml = word.read("word/document.xml")
    assert b"not legal authority" in xml and (b"b" * 64) in xml
    report["legal_check"]["dataset_scope"] = "official"
    with pytest.raises(ValueError, match="dataset scope"):
        statutory_evidence(report)
