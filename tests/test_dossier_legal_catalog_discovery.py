"""Broad read-only discovery integration; synthetic fixtures, no real dataset/rights."""

from __future__ import annotations

import hashlib
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.legal_discovery import SYNTHETIC_COMMIT, SYNTHETIC_SOURCE
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    CatalogQuery,
    CatalogResult,
    DatedTitleQuery,
    build_catalog,
)
from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import create_dossier_router
from tests.test_dossier_legal_discovery import HEADER, _Store


def rig(text, *, index=None, policy=lambda record: record.synthetic):
    store = _Store(text)
    if index is None:
        index = Mock()
        index.resolve.side_effect = lambda q: CatalogResult("NOT_FOUND", "document_not_indexed", article=q.article)
    app = FastAPI()
    app.include_router(create_dossier_router(
        store, legal_discovery_catalog=index, legal_discovery_catalog_may_display=policy,
    ))

    @app.exception_handler(AccessRejected)
    async def denied(req, err):
        return JSONResponse({"error": err.code.value}, status_code=err.http_status)

    path = f"/v2/matters/{store.case}/briefs/{store.brief}/dossier/snapshots/{store.snap}/legal-discovery"
    return store, index, TestClient(app), path


def find(cli, path):
    view = cli.get(path, headers=HEADER)
    assert view.status_code == 200 and view.json()["schema"] == "caseproof-legal-discovery-v2"
    assert len(view.json()["locations"]) == 1, view.text
    return {k: v for k, v in view.json()["locations"][0].items() if k != "language"}


@pytest.mark.parametrize(("draft", "query"), [
    ("Article 1er (NUMAC 1994021048)", CatalogQuery(language="fr", article="1", numac="1994021048")),
    ("Artikel 1:1, NUMAC: 2019A40586", CatalogQuery(language="nl", article="1:1", numac="2019A40586")),
    ("Artikel 1 van het decreet van 3 mei 1972",
     CatalogQuery(language="nl", article="1", document_type="decree", signature_date="1972-05-03")),
    ("Article 9 de la loi du 15 décembre 1980 sur l'accès au territoire, le séjour, l'établissement et l'éloignement des étrangers.",
     DatedTitleQuery(
         language="fr", article="9", document_type="act", signature_date="1980-12-15",
         title="loi du 15 décembre 1980 sur l'accès au territoire, le séjour, l'établissement et l'éloignement des étrangers.",
         dated_title_variants=(
             "loi sur l'accès au territoire, le séjour, l'établissement et l'éloignement des étrangers.",
             "loi sur l'accès au territoire, le séjour, l'établissement et l'éloignement des étrangers",
             "loi du 15 décembre 1980 sur l'accès au territoire, le séjour, l'établissement et l'éloignement des étrangers",
         ),
     )),
    ("Article 1 du décret flamand du 3 mai 1972",
     CatalogQuery(language="fr", article="1", document_type="decree", signature_date="1972-05-03", region="flandre")),
    ("Article 2 de la loi «Loi du 25 ventôse an XI contenant organisation du notariat.» NUMAC:1803031601",
     CatalogQuery(language="fr", article="2", numac="1803031601",
                  title="Loi du 25 ventôse an XI contenant organisation du notariat.")),
    ("Artikel 1 van «De gecoördineerde Grondwet.»",
     CatalogQuery(language="nl", article="1", title="De gecoördineerde Grondwet.")),
    ("Artikel 1:1 WVV", CatalogQuery(language="nl", article="1:1", act="belgium:code-societes-associations")),
    ("Article IV.1 CDE", CatalogQuery(language="fr", article="IV.1", act="belgium:code-economique")),
    ("Article 1 du Code pénal 2024", CatalogQuery(language="fr", article="1", act="belgium:code-penal-2024")),
    ("Article 1 du Code pénal", CatalogQuery(language="fr", article="1", act="belgium:code-penal-unspecified")),
    ("Article 3.1 du Code civil", CatalogQuery(language="fr", article="3.1", act="belgium:code-civil", subdivision="book-3")),
    ("Article 8.5 du Code civil (NUMAC:2019A12168)",
     CatalogQuery(language="fr", article="8.5", act="belgium:code-civil", subdivision="book-8", numac="2019A12168")),
    ("Artikel 1382 van het oude Burgerlijk Wetboek",
     CatalogQuery(language="nl", article="1382", act="belgium:old-code-civil")),
    ("Article 7 du Code pénal social", CatalogQuery(language="fr", article="7", act="belgium:code-penal-social")),
])
def test_exact_signed_word_generic_selectors(draft, query):
    store, index, cli, path = rig(draft)
    before = store.serialized
    anchor = find(cli, path)
    response = cli.post(path, headers=HEADER, json=anchor)
    assert response.status_code == 200, response.text
    index.resolve.assert_called_once_with(query)
    assert response.json()["verified"] is False
    assert response.json()["edition"] == "NOT_ESTABLISHED"
    assert response.json()["article"] == query.article
    assert store.serialized == before and draft not in response.text


@pytest.mark.parametrize("draft", [
    "Article 1 du Code pénal français",
    "Article 8.5 du Code civil (NUMAC:NOTVALID)",
    "Article 5 (NUMAC 1994021048) de la loi «Autre loi»",
])
def test_foreign_malformed_or_ignored_selector_cannot_promote_candidate(draft):
    _, index, cli, path = rig(draft)
    anchor = find(cli, path)
    response = cli.post(path, headers=HEADER, json=anchor)
    assert response.status_code == 200
    assert response.json()["status"] == "NOT_FOUND"
    assert response.json()["candidates"] == []
    index.resolve.assert_not_called()


def _doc(numac, title, *, language="fr", region=None, document_type="act", signature="1994-02-17"):
    return CatalogDocument(
        source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="b" * 64,
        path=f"{language}/fixture/{numac}-sample.md", numac=numac, eli=None,
        language=language, jurisdiction="be", document_type=document_type,
        signature_date=signature, title=title, snapshot_date="2026-10-15", region=region,
    )


def _index(tmp_path, entries):
    path = tmp_path / "catalog.sqlite"
    build_catalog(path, entries, synthetic=True)
    return CatalogIndex(path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), allow_synthetic=True)


@pytest.mark.parametrize(("language", "signature", "competing", "expected"), [
    ("fr", "1994-02-17", False, "CANDIDATE"),
    ("fr", "1994-02-17", True, "AMBIGUOUS"),
    ("nl", "1994-02-17", False, "NOT_FOUND"),
    ("fr", "1994-02-18", False, "NOT_FOUND"),
])
def test_signed_dated_title_variants_resolve_identity_before_article(
    tmp_path, language, signature, competing, expected,
):
    entries = [CatalogEntry(
        _doc("1994021048", "loi sur les archives", language=language, signature=signature), ("9",),
    )]
    if competing:
        # Only the short title contains article 9. That cannot break an identity tie.
        entries.append(CatalogEntry(_doc("1994021049", "loi du 17 février 1994 sur les archives"), ("2",)))
    store, _, cli, path = rig("Article 9 de la loi du 17 février 1994 sur les archives.", index=_index(tmp_path, entries))
    original = store.serialized
    response = cli.post(path, headers=HEADER, json=find(cli, path))
    assert response.status_code == 200
    view = response.json()
    assert view["status"] == expected
    assert view["verified"] is False
    assert [row["numac"] for row in view["candidates"]] == (["1994021048"] if expected == "CANDIDATE" else [])
    assert store.serialized == original


def test_two_dated_documents_ambiguous_even_if_only_one_article_present(tmp_path):
    actual = _index(tmp_path, [
        CatalogEntry(_doc("1994021048", "Fixture A"), ("1",)),
        CatalogEntry(_doc("1994021049", "Fixture B"), ("2",)),
    ])
    _, _, cli, path = rig("Article 1 de la loi du 17 février 1994", index=actual)
    response = cli.post(path, headers=HEADER, json=find(cli, path))
    assert response.status_code == 200
    assert response.json()["status"] == "AMBIGUOUS"
    assert response.json()["candidates"] == []


def test_conflicting_title_and_numac_never_pick_either_document(tmp_path):
    actual = _index(tmp_path, [
        CatalogEntry(_doc("1994021048", "Fixture A"), ("1",)),
        CatalogEntry(_doc("1994021049", "Fixture B"), ("1",)),
    ])
    _, _, cli, path = rig("Article 1 de «Fixture A» (NUMAC 1994021049)", index=actual)
    response = cli.post(path, headers=HEADER, json=find(cli, path))
    assert response.status_code == 200
    assert response.json()["reason"] == "identity_conflict"
    assert response.json()["candidates"] == []


def test_metadata_candidate_is_explicitly_unverified_and_rechecked_for_display(tmp_path):
    actual = _index(tmp_path, [CatalogEntry(_doc("1994021048", "La Constitution coordonnée."), ("1",))])
    store, _, cli, path = rig("Article 1 (NUMAC 1994021048)", index=actual)
    original_report = store.serialized
    response = cli.post(path, headers=HEADER, json=find(cli, path))
    assert response.status_code == 200
    view = response.json()
    assert view["status"] == "CANDIDATE" and view["verified"] is False
    assert view["candidates"][0]["source"] == SYNTHETIC_SOURCE
    assert view["candidates"][0]["title"] == "La Constitution coordonnée."
    assert view["candidates"][0]["eli"] is None
    assert "derived_text" not in view["candidates"][0]
    assert store.serialized == original_report

    _, _, denied, endpoint = rig("Article 1 (NUMAC 1994021048)", index=actual, policy=lambda record: False)
    response = denied.post(endpoint, headers=HEADER, json=find(denied, endpoint))
    assert response.status_code == 403
    assert "La Constitution coordonnée" not in response.text


def test_generic_route_requires_explicit_display_policy():
    _, index, cli, path = rig("Article 1 (NUMAC 1994021048)", policy=None)
    assert cli.get(path, headers=HEADER).status_code == 404
    index.resolve.assert_not_called()
