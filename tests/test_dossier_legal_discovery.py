"""Private snapshot discovery contract, no live data or external services."""

from __future__ import annotations

import hashlib
import io
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.legal_discovery import (
    LAWCODEX_SNAPSHOT_DATE,
    SYNTHETIC_COMMIT,
    SYNTHETIC_SOURCE,
    DiscoveryIndex,
    DiscoveryQuery,
    DiscoveryRecord,
    DiscoveryResult,
    build_index,
)
from application.litigation.statutory_occurrence import scan_without_source
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, canonical, create_dossier_router
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

HEADER = {"Authorization": "Bearer fixture-token"}


class _Store(DossierStore):
    def __init__(self, text: str, *, row_status=None, edition_source=None, incomplete=False):
        self.case = "signed-case"
        self.brief = "signed-draft"
        self.head = self.brief
        self.receipt_key = b"fixture-signing-material"
        self.previous_receipt_keys = ()
        self.denied = False
        self.process = True
        self.read_count = 0
        self.legal_corpus_for = None
        self.rights_gate = SimpleNamespace(require_bundle=self.require_rights)
        buf = io.BytesIO()
        doc = Document()
        doc.add_paragraph(text)
        doc.save(buf)
        if incomplete:
            with ZipFile(buf, "a") as archive:
                archive.writestr("word/customStory.xml", "<unsupported/>")
        self.raw = buf.getvalue()
        self.rows = [{
            "role": "draft", "version_id": self.brief,
            "document_id": "doc", "byte_length": len(self.raw),
            "sha256": hashlib.sha256(self.raw).hexdigest(),
        }]
        regions = {r.part: r.text for r in extract_docx_text_regions(self.raw, count_paragraphs=True).regions}
        inventory = scan_without_source(regions)
        self.anchor = (inventory.locations[0].model_dump(exclude={"language"})
                       if inventory.locations else None)
        legal_check = {"status": "not_configured", "claim_support": "not_assessed",
                       "rows": [], "unassessed_article_inventory": inventory.model_dump()}
        if row_status is not None:
            legal_check = {
                "status": "checked_scope", "claim_support": "not_assessed",
                "rows": [{**self.anchor, "status": row_status, "edition_source": edition_source}],
            }
        report = {"case_id": self.case, "brief_id": self.brief, "sources": self.rows,
                  "legal_check": legal_check}
        report["server_receipt"] = self.receipt(report)
        self.serialized = canonical(report)
        self.snap = hashlib.sha256(self.serialized.encode()).hexdigest()
        self.client = SimpleNamespace(
            bundle_manifest=lambda token, case: {"sources": self.rows},
            library=SimpleNamespace(read=self.read),
        )

    def rpc(self, bearer, case, action, data=None):
        if (bearer, case, action, data) != (
            "fixture-token", self.case, "read", {"snapshot_hash": self.snap},
        ) or self.denied:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return {"serialized": self.serialized}

    def current_draft_version(self, bearer, case):
        assert (bearer, case) == ("fixture-token", self.case)
        return self.head

    def require_rights(self, **kwargs):
        if not self.process:
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)

    def read(self, **kwargs):
        self.read_count += 1
        return self.raw


def rig(text, *, enabled=True, actual_index=None, policy=lambda record: record.synthetic, **row_options):
    store = _Store(text, **row_options)
    index = Mock()
    index.resolve.return_value = DiscoveryResult("NOT_FOUND", "article_not_indexed", ())
    app = FastAPI()
    app.include_router(create_dossier_router(store, legal_discovery_index=(actual_index or index) if enabled else None,
                                             legal_discovery_may_display=policy))

    @app.exception_handler(AccessRejected)
    async def denied(req, err):
        return JSONResponse({"error": err.code.value}, status_code=err.http_status)

    path = f"/v2/matters/{store.case}/briefs/{store.brief}/dossier/snapshots/{store.snap}/legal-discovery"
    return store, index, TestClient(app), path


@pytest.mark.parametrize(("draft", "query"), [
    ("Article 8.5 du Code civil", DiscoveryQuery("belgium:code-civil", "book-8", "8.5", "fr")),
    ("Artikel 870 van het Gerechtelijk Wetboek",
     DiscoveryQuery("belgium:code-judiciaire", None, "870", "nl")),
    ("Article 1382 du Code civil",
     DiscoveryQuery("belgium:civil-code-unspecified", None, "1382", "fr")),
    ("Article 5.3 du Code civil version au 01/02/2025",
     DiscoveryQuery("belgium:code-civil", "book-5", "5.3", "fr", "2025-02-01")),
])
def test_query_comes_from_exact_authorized_word_anchor(draft, query):
    store, index, cli, path = rig(draft)
    before = store.serialized
    capability = cli.get(path, headers=HEADER)
    assert capability.status_code == 200 and capability.json()["available"] is True
    assert store.read_count == 1
    assert len(capability.json()['locations']) == 1
    response = cli.post(path, headers=HEADER, json=store.anchor)
    assert response.status_code == 200, response.text
    index.resolve.assert_called_once_with(query)
    body = response.json()
    assert body["status"] == "NOT_FOUND"
    assert body["edition"] == "NOT_ESTABLISHED" and body["verified"] is False
    assert body["snapshot_hash"] == store.snap
    assert body["anchor"] == store.anchor
    assert response.headers["cache-control"] == "private, no-store"
    assert store.serialized == before and draft not in response.text
    assert store.read_count == 2


def test_default_disabled_no_read_and_no_resolution():
    store, index, cli, path = rig("Article 8.5 du Code civil", enabled=False)
    assert cli.get(path, headers=HEADER).status_code == 404
    assert cli.post(path, headers=HEADER, json=store.anchor).status_code == 404
    assert store.read_count == 0
    index.resolve.assert_not_called()


@pytest.mark.parametrize("failure", ["wrong_anchor", "foreign", "withdrawn", "stale", "tampered", "ungated"])
def test_failed_boundary_never_resolves(failure):
    store, index, cli, path = rig("Article 8.5 du Code civil")
    body = dict(store.anchor)
    if failure == "wrong_anchor":
        body["start"] += 1
    elif failure == "foreign":
        path = path.replace(store.case, "foreign")
    elif failure == "withdrawn":
        store.process = False
    elif failure == "stale":
        store.head = "superseded"
    elif failure == "tampered":
        store.raw = b"other document"
    else:
        store.rights_gate = None
    response = cli.post(path, headers=HEADER, json=body)
    assert response.status_code in {403, 404, 412, 503}, response.text
    index.resolve.assert_not_called()


def test_contract_article_cannot_be_treated_as_statute():
    store, index, cli, path = rig("Article 8.5 du contrat")
    assert store.anchor is None
    response = cli.post(path, headers=HEADER,
                        json={"region": "word/document.xml", "start": 0, "end": 21, "article": "8.5"})
    assert response.status_code == 404
    index.resolve.assert_not_called()


def test_revocation_after_resolve_never_returns_result():
    store, index, cli, path = rig("Article 8.5 du Code civil")

    def revoke(*args):
        store.denied = True
        return DiscoveryResult("NOT_FOUND", "article_not_indexed", ())

    index.resolve.side_effect = revoke
    response = cli.post(path, headers=HEADER, json=store.anchor)
    assert response.status_code == 404
    assert response.json().get("status") is None


def test_no_fallback_to_caller_supplied_law_or_language():
    store, index, cli, path = rig("Article 8.5 du Code civil")
    response = cli.post(path, headers=HEADER, json={
        **store.anchor, "language": "nl", "act": "belgium:code-judiciaire",
        "requested_date": "2023-01-02",
    })
    assert response.status_code == 422
    index.resolve.assert_not_called()

def test_metadata_only_candidate_through_actual_local_index(tmp_path):
    record = DiscoveryRecord(
        SYNTHETIC_SOURCE, SYNTHETIC_COMMIT, "1" * 64, "belgium:code-civil",
        "book-8", "8.5", "fr", "2019A12168",
        "https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel",
        LAWCODEX_SNAPSHOT_DATE,
    )
    path = tmp_path / "discovery.sqlite"
    build_index(path, [record], synthetic=True)
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    store, _, cli, endpoint = rig("Article 8.5 du Code civil", actual_index=DiscoveryIndex(path, expected_sha256=pin, allow_synthetic=True))
    report = store.serialized
    response = cli.post(endpoint, headers=HEADER, json=store.anchor)
    assert response.status_code == 200
    view = response.json()
    assert view["status"] == "CANDIDATE" and view["reason"] is None
    assert view["edition"] == "NOT_ESTABLISHED" and view["verified"] is False
    assert view["candidates"][0]["source"] == SYNTHETIC_SOURCE
    assert view["candidates"][0]["numac"] == "2019A12168"
    assert set(view["candidates"][0]) == {
        "source", "commit", "blob_sha256", "act", "subdivision",
        "article", "language", "numac", "eli", "snapshot_date", "last_amended",
    }
    assert store.serialized == report and hashlib.sha256(path.read_bytes()).hexdigest() == pin

@pytest.mark.parametrize(("draft", "lang"), [
    ("Article 1382 de l’ancien Code civil", "fr"),
    ("Artikel 1382 van het oude Burgerlijk Wetboek", "nl"),
])
def test_explicit_old_act_has_own_signed_anchor(draft, lang):
    store, index, cli, path = rig(draft)
    before = store.serialized
    capability = cli.get(path, headers=HEADER)
    assert capability.status_code == 200
    locations = capability.json()["locations"]
    assert len(locations) == 1 and locations[0]["language"] == lang
    location = dict(locations[0])
    del location["language"]
    response = cli.post(path, headers=HEADER, json=location)
    assert response.status_code == 200
    index.resolve.assert_called_once_with(DiscoveryQuery("belgium:old-code-civil", None, "1382", lang))
    assert store.serialized == before


@pytest.mark.parametrize(("status", "edition", "available"), [
    ("UNVERIFIED", None, True), ("UNDETERMINED", None, True),
    ("PASS", None, False), ("FAIL", None, False), ("UNDETERMINED", {"edition": "known"}, False),
])
def test_only_unresolved_unbound_canonical_corpus_rows_are_discovered(status, edition, available):
    store, index, cli, path = rig(
        "Artikel 870 van het Gerechtelijk Wetboek", row_status=status, edition_source=edition,
    )
    before = store.serialized
    response = cli.get(path, headers=HEADER)
    assert response.status_code == 200
    assert bool(response.json()["locations"]) is available
    found = cli.post(path, headers=HEADER, json=store.anchor)
    assert found.status_code == (200 if available else 404)
    assert index.resolve.call_count == int(available)
    assert store.serialized == before


def test_index_without_explicit_metadata_display_policy_not_mounted():
    store, index, cli, path = rig("Article 8.5 du Code civil", policy=None)
    assert cli.get(path, headers=HEADER).status_code == 404
    assert cli.post(path, headers=HEADER, json=store.anchor).status_code == 404
    index.resolve.assert_not_called()


def test_candidate_display_revoked_does_not_return_metadata():
    store, index, cli, path = rig("Article 8.5 du Code civil", policy=lambda record: False)
    record = DiscoveryRecord(
        SYNTHETIC_SOURCE, SYNTHETIC_COMMIT, "1" * 64, "belgium:code-civil",
        "book-8", "8.5", "fr", "2019A12168",
        "https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel",
        LAWCODEX_SNAPSHOT_DATE,
    )
    index.resolve.return_value = DiscoveryResult("CANDIDATE", candidates=(record,))
    response = cli.post(path, headers=HEADER, json=store.anchor)
    assert response.status_code == 403
    assert record.numac not in response.text and record.eli not in response.text


@pytest.mark.parametrize("draft", [
    "Article 8.5 du Code civil français",
    "Article 8.5 du Code civil luxembourgeois",
    "Artikel 8.5 van het Burgerlijk Wetboek van Nederland",
    "Artikel 8.5 van het Burgerlijk Wetboek (Nederland)",
    "Article 1382 de l’ancien Code civil de France",
    "Artikel 1382 van het oude Burgerlijk Wetboek van Nederland",
])
def test_explicit_foreign_qualifier_never_uses_belgian_index(draft):
    store, index, cli, path = rig(draft)
    view = cli.get(path, headers=HEADER).json()
    assert len(view["locations"]) == 1
    anchor = {k: v for k, v in view["locations"][0].items() if k != "language"}
    response = cli.post(path, headers=HEADER, json=anchor)
    assert response.status_code == 200
    assert response.json()["status"] == "NOT_FOUND"
    assert response.json()["reason"] == "unsupported_act"
    assert response.json()["candidates"] == []
    index.resolve.assert_not_called()

def test_declared_unscanned_word_parts_keep_discovery_partial():
    store, index, cli, path = rig("Article 8.5 du Code civil", incomplete=True)
    view = cli.get(path, headers=HEADER).json()
    assert view["partial"] is True
    assert len(view["locations"]) == 1
    assert cli.post(path, headers=HEADER, json=store.anchor).status_code == 200
    index.resolve.assert_called_once()
