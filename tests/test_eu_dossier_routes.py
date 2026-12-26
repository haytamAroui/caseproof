import hashlib
from dataclasses import replace
from io import BytesIO
from unittest.mock import Mock
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from application.litigation.eu_dossier_citations import anchored_eu_quotes
from application.litigation.eu_reviewed_handoff import EUOperatorScope, EUQuoteResult
from apps.api.dossier_journey import DossierStore
from apps.api.eu_dossier_routes import EUReviewedDossierService, create_eu_dossier_router

CASE, BRIEF = "case", "brief"
HASH = "a" * 64
PATH = f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/snapshots/{HASH}/eu-legal-check"
ALLOWED = {"Authorization": "Bearer synthetic-test"}
FR = "Article 5, paragraphe 1 [CELEX:32016R0679; fr; 2020-01-01; 32016R0679] : «Texte exact.»"
NL = "Bijlage III, punt 5 [CELEX:32016R0679; nl; 2020-01-01; 02016R0679-20160504] : «Exacte tekst.»"
SCOPE = EUOperatorScope("32016R0679", "staging", "b" * 64, "c" * 64, "d" * 64, "e" * 64)


def _docx(*lines):
    mem = BytesIO()
    with ZipFile(mem, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body>' + "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines)
            + "</w:body></w:document>",
        )
    return mem.getvalue()


def _bind_draft(store, raw):
    row = {
        "document_id": "draft-document", "version_id": BRIEF, "role": "draft",
        "sha256": hashlib.sha256(raw).hexdigest(), "byte_length": len(raw),
        "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    store.frozen_report.return_value = {
        "case_id": CASE, "brief_id": BRIEF, "snapshot_hash": HASH,
        "sources": [row, {"role": "exhibit", "version_id": "unrelated-exhibit"}],
    }
    store.source_original.return_value = (row, raw)


def _client(operator=lambda _case, _now: SCOPE, *, rights=True, enabled=True):
    store = Mock(spec=DossierStore)
    store.rights_gate = object() if rights else None
    signer = DossierStore.__new__(DossierStore)
    signer.receipt_key = b"disposable test receipt key"
    store.receipt.side_effect = signer.receipt
    _bind_draft(store, _docx(
        "Article 5 du Code civil : «Texte exact.»",
        FR, NL, FR.replace("32016R0679", "32024R1689"),
    ))
    run = Mock(side_effect=lambda scope, anchor, now: EUQuoteResult(
        "PASS", "quotation_found_verbatim_in_corpus_article", source_basis="reviewed_publication",
    ))
    service = EUReviewedDossierService(operator, run) if enabled else None
    app = FastAPI()
    app.include_router(create_eu_dossier_router(store, service))
    return TestClient(app), store, run, signer


def test_strict_anchor_distinguishes_language_date_and_belgian_citations():
    anchors = anchored_eu_quotes(FR + "\n" + NL)
    assert [a.language for a in anchors] == ["fr", "nl"]
    assert anchors[1].literal == NL
    assert anchors[0].reference_id != anchors[1].reference_id
    assert not anchored_eu_quotes(FR.replace("2020-01-01", "2020-01-37"))
    assert not anchored_eu_quotes(FR.replace("32016R0679] :", "32024R1689] :"))
    assert not anchored_eu_quotes("Article 5 du Code civil " + FR.split(" [", 1)[1])


def test_signed_route_reads_only_frozen_draft_and_signs_exact_scope():
    client, store, run, signer = _client()
    response = client.get(PATH, headers=ALLOWED)
    assert response.status_code == 200, response.text
    data = response.json()
    attestation = data.pop("server_receipt")
    assert signer.verify_receipt(data, attestation)
    for field in ("snapshot_hash", "release_sha256", "reviewed_manifest_sha256", "edition_catalog_sha256"):
        assert field in data
        assert not signer.verify_receipt({**data, field: "9" * 64}, attestation)
    assert data["release_sha256"] == SCOPE.release_sha256
    assert response.headers["cache-control"] == "no-store"
    assert [r["status"] for r in data["rows"]] == ["PASS", "PASS", "UNDETERMINED"]
    assert "Texte exact" not in response.text
    store.reopen.assert_not_called()
    store.source_original.assert_called_once_with("synthetic-test", CASE, BRIEF, BRIEF)
    assert store.require_current_processing_scope.call_count == 2
    assert run.call_count == 2


def test_route_disabled_without_explicit_composition_or_rights():
    assert _client(enabled=False)[0].get(PATH, headers=ALLOWED).status_code == 404
    assert _client(rights=False)[0].get(PATH, headers=ALLOWED).status_code == 404
    client, store, check, _ = _client()
    store.frozen_report.side_effect = HTTPException(404)
    assert client.get(PATH, headers=ALLOWED).status_code == 404
    check.assert_not_called()


def test_stale_matter_authorization_stops_the_result():
    client, store, _, _ = _client()
    store.require_current_processing_scope.side_effect = [None, HTTPException(412, "scope changed")]
    assert client.get(PATH, headers=ALLOWED).status_code == 412
    store.receipt.assert_not_called()


def test_release_move_stops_new_attestation():
    operator = Mock(side_effect=[SCOPE, replace(SCOPE, release_sha256="7" * 64)])
    client, store, _, _ = _client(operator)
    # This router delegates AccessRejected rendering to the common host app.
    from apps.api.access_control import AccessRejected

    try:
        client.get(PATH, headers=ALLOWED)
    except AccessRejected:
        pass
    else:
        raise AssertionError("release move was not masked")
    store.receipt.assert_not_called()


def test_denied_processing_or_operator_scope_never_reads_source_bytes():
    from apps.api.access_control import AccessRejected

    client, store, check, _ = _client()
    store.require_current_processing_scope.side_effect = HTTPException(412, "scope changed")
    assert client.get(PATH, headers=ALLOWED).status_code == 412
    store.source_original.assert_not_called()
    check.assert_not_called()
    client, store, check, _ = _client(lambda *_: None)
    try:
        client.get(PATH, headers=ALLOWED)
    except AccessRejected:
        pass
    else:
        raise AssertionError("unapproved operator scope accepted")
    store.source_original.assert_not_called()
    check.assert_not_called()


def test_signed_source_drift_never_evaluates_or_attests():
    from apps.api.access_control import AccessRejected

    client, store, check, _ = _client()
    row, body = store.source_original.return_value
    store.source_original.return_value = (row, b"x" + body[1:])
    try:
        client.get(PATH, headers=ALLOWED)
    except AccessRejected:
        pass
    else:
        raise AssertionError("changed Word bytes accepted")
    check.assert_not_called()
    store.receipt.assert_not_called()
