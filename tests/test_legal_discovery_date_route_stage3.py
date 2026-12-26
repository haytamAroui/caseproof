"""Actual signed-read route projection, with synthetic store/index only."""
from __future__ import annotations

import copy
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from typing import Any

from docx import Document
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.legal_discovery import SYNTHETIC_COMMIT, SYNTHETIC_SOURCE
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    CatalogIndex,
    CatalogQuery,
    CatalogResult,
    build_catalog,
)
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_legal_discovery import bind_legal_discovery
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

_CASE = "test-case"
_BRIEF = "test-brief"
_SNAPSHOT = "a" * 64
_ROOT = "/cases/{case_id}/briefs/{brief_id}"
_PATH = f"/cases/{_CASE}/briefs/{_BRIEF}/snapshots/{_SNAPSHOT}/legal-discovery"


class _Store:
    def __init__(self, original: bytes) -> None:
        self.current = _BRIEF
        self.revoked = False
        self.rights_gate = object()
        self.regions = {r.part: r.text for r in extract_docx_text_regions(original).regions}
        self.report = {"case_id": _CASE, "brief_id": _BRIEF, "snapshot_hash": _SNAPSHOT,
                       "legal_check": build_dossier_legal_check(self.regions, None)}

    def frozen_report(
        self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False,
    ) -> dict[str, Any]:
        if (bearer, case, brief, snapshot) != ("test-token", _CASE, _BRIEF, _SNAPSHOT):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return self.report

    def current_draft_version(self, bearer: str, case: str) -> str:
        return self.current

    def require_current_processing_scope(self, bearer: str, report: dict[str, Any]) -> None:
        if self.revoked:
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)


class _Index(CatalogIndex):
    def __init__(self, path: Path) -> None:
        entries = [
            CatalogEntry(CatalogDocument(
                source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="0" * 64,
                path=f"{lang}/judicial.md", numac="1967101055", language=lang,
                jurisdiction="be", document_type="code", signature_date="1967-10-10",
                eli=f"https://www.ejustice.just.fgov.be/eli/{kind}/1967/10/10/1967101055/justel",
                title=title, snapshot_date="2026-10-15", act="belgium:code-judiciaire", subdivision="part-4",
            ), ("848", "870")) for lang, title, kind in (
                ("fr", "Code judiciaire", "loi"), ("nl", "Gerechtelijk Wetboek", "wet"))
        ]
        build_catalog(path, entries, synthetic=True)
        super().__init__(path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         allow_synthetic=True)
        self.calls: list[CatalogQuery] = []

    def resolve(self, query: CatalogQuery) -> CatalogResult:
        self.calls.append(query)
        return super().resolve(query)


def _route(index: _Index, *paragraphs: str) -> tuple[TestClient, _Store]:
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = io.BytesIO()
    document.save(buffer)
    original = buffer.getvalue()
    store = _Store(original)
    app = FastAPI()
    router = APIRouter()

    @app.exception_handler(AccessRejected)
    async def handled(_request: Request, rejected: AccessRejected) -> JSONResponse:
        return JSONResponse({"detail": rejected.code.value}, status_code=rejected.http_status)

    bind_legal_discovery(router, _ROOT, lambda _auth: (store, "test-token"),
                         lambda *_args: original, None, None,
                         catalog_index=index, may_display_catalog=lambda _row: True)
    app.include_router(router)
    return TestClient(app), store


def _anchor(location: dict[str, Any]) -> dict[str, Any]:
    return {key: location[key] for key in ("region", "start", "end", "article")}


class TestDiscoveryDateRouteStage3(unittest.TestCase):
    def test_exact_signed_word_projection_is_read_only_post_and_revision_bound(self) -> None:
        date_fr = "29\u202ffe\u0301vrier\u202f2024"
        date_nl = "1ste september 2025"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.sqlite"
            index = _Index(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            client, store = _route(index,
                f"La rédaction de l’article applicable au {date_fr} (art. 848 C. jud.)",
                f"Artikel 870 Ger.W. zoals die gold op {date_nl}.",
                "art. 848 Code judiciaire au 20 juin 2024.",
                "art. 848 Code judiciaire applicable au 31 février 2024.",
                "article 42 du Code QZX, applicable au 20 août 2024.",
                "art. 848 Code judiciaire.",
                "Applicable au 2 août 2024.")  # date in separate paragraph
            before = copy.deepcopy(store.report)
            with client:
                listed = client.get(_PATH)
                self.assertEqual(listed.status_code, 200)
                rows = listed.json()["locations"]
                coverage = listed.json()["unexamined_locations"]
                self.assertEqual(len(rows), 5)
                self.assertEqual(len(coverage), 1)
                self.assertTrue(all("date_capture" not in row for row in rows + coverage))
                self.assertEqual(index.calls, [])
                expected = (
                    ("ATTACHED", "2024-02-29", None, [date_fr]),
                    ("ATTACHED", "2025-09-01", None, [date_nl]),
                    ("NO_DATE", None, "no_version_date_cue", []),
                    ("UNRESOLVED", None, "invalid_date", ["31 février 2024"]),
                    ("NO_DATE", None, "no_version_date_cue", []),
                )
                for row, (state, day, reason, raw_spans) in zip(rows, expected, strict=True):
                    with self.subTest(row=row):
                        anchor = _anchor(row)
                        response = client.post(_PATH, json=anchor)
                        self.assertEqual(response.status_code, 200, response.text)
                        payload = response.json()
                        self.assertEqual(payload["status"], "CANDIDATE")
                        self.assertEqual(payload["anchor"], anchor)
                        self.assertEqual(payload["requested_date"], day)
                        self.assertEqual(payload["edition"], "NOT_ESTABLISHED")
                        self.assertIs(payload["verified"], False)
                        self.assertEqual(payload["date_capture"]["state"], state)
                        self.assertEqual(payload["date_capture"]["requested_date"], day)
                        self.assertEqual(payload["date_capture"]["reason"], reason)
                        text = store.regions[anchor["region"]]
                        spans = payload["date_capture"]["spans"]
                        self.assertEqual([text[x["start"]:x["end"]] for x in spans], raw_spans)
                        self.assertTrue(all(s["end"] <= anchor["start"] or s["start"] >= anchor["end"]
                                            for s in spans))
                        self.assertEqual(index.calls[-1].requested_date, day)
                        self.assertNotIn("raw", payload["date_capture"])
                        forged = client.post(_PATH, json={**anchor, "requested_date": "2020-01-01"})
                        self.assertEqual(forged.status_code, 422)
                        forged = client.post(_PATH, json={**anchor, "end": anchor["end"] + 1})
                        self.assertEqual(forged.status_code, 404)
                response = client.post(_PATH, json=_anchor(coverage[0]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "NOT_EXAMINED")
                self.assertNotIn("date_capture", response.json())
                self.assertIsNone(response.json()["requested_date"])
                self.assertEqual(len(index.calls), 5)
                self.assertEqual(store.report, before)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
                last = _anchor(rows[-1])
                store.current = "superseded"
                self.assertEqual(client.post(_PATH, json=last).status_code, 412)
                store.current = _BRIEF
                store.revoked = True
                self.assertEqual(client.post(_PATH, json=last).status_code, 403)
                self.assertEqual(len(index.calls), 5)

    def test_signature_is_identity_only_and_date_belongs_to_temporal_cue(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            index = _Index(Path(temp) / "catalog.sqlite")
            client, _store = _route(index,
                "article 4 de la loi du 10 octobre 1967, applicable au 2 septembre 2024.",
                "article 4 de la loi du 10 octobre 1967.",
                "art. 848 C. jud., version applicable au 2 septembre 2024 (art. 870 C. jud.).")
            with client:
                rows = sorted(client.get(_PATH).json()["locations"], key=lambda row: row["start"])
                self.assertEqual(len(rows), 4)
                payloads = [client.post(_PATH, json=_anchor(row)).json() for row in rows]
                self.assertEqual([x["requested_date"] for x in payloads], ["2024-09-02", None, None, None])
                self.assertEqual([x["date_capture"]["state"] for x in payloads],
                                 ["ATTACHED", "NO_DATE", "UNRESOLVED", "UNRESOLVED"])
                self.assertEqual([q.signature_date for q in index.calls],
                                 ["1967-10-10", "1967-10-10", None, None])
                self.assertEqual([q.requested_date for q in index.calls], ["2024-09-02", None, None, None])
                self.assertTrue(all(x["verified"] is False and x["edition"] == "NOT_ESTABLISHED"
                                    for x in payloads))


if __name__ == "__main__":
    unittest.main()
