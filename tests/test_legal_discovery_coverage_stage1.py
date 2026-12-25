"""Discovery coverage regression: never turn unexamined citations into authority.

The fixture freezes the naturally worded 120-citation audit and its pre-change
anchors/queries. It is not a legal corpus and is never passed into resolution.
Tests make ordinary DOCX bytes, run the real text extractor, legal inventory,
and discovery route; the HTTP rig injects a synthetic signed reader only, not
an authenticated live account or external source.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import tempfile
import unittest
from dataclasses import asdict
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
from application.litigation.statutory_occurrence import MAX_CHARS, MAX_ROWS
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_legal_discovery import _locations, bind_legal_discovery
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions


_BASE = Path(__file__).parent
_FROZEN = json.loads((_BASE / "fixtures/legal_discovery_frozen_coverage.json").read_bytes())
_CASE = "test-case"
_BRIEF = "test-brief"
_SNAPSHOT = "a" * 64
_ROOT = "/cases/{case_id}/briefs/{brief_id}"
_PATH = f"/cases/{_CASE}/briefs/{_BRIEF}/snapshots/{_SNAPSHOT}/legal-discovery"
_HEADER = {"Authorization": "Bearer synthetic-reviewer"}
_REASONS = {
    "unsupported_citation_format", "unrecognized_act_alias", "identity_unbound", "range_unresolved",
}


def _docx(*paragraphs: str) -> bytes:
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _extract(original: bytes) -> dict[str, str]:
    extraction = extract_docx_text_regions(original, count_paragraphs=True)
    return {region.part: region.text for region in extraction.regions}


def _report(original: bytes) -> dict[str, Any]:
    return {
        "case_id": _CASE, "brief_id": _BRIEF, "snapshot_hash": _SNAPSHOT,
        "legal_check": build_dossier_legal_check(_extract(original), None),
    }


def _anchor_key(anchor: dict[str, Any]) -> tuple[str, int, int, str]:
    return anchor["region"], anchor["start"], anchor["end"], anchor["article"]


def _request_anchor(anchor: dict[str, Any]) -> dict[str, Any]:
    return {key: anchor[key] for key in ("region", "start", "end", "article")}


class _SignedReader:
    """Minimal deterministic injection of the route's signed-read protocol."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        self.rights_gate: object | None = object()
        self.current = _BRIEF
        self.revoked = False
        self.scope_calls = 0

    def frozen_report(
        self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False,
    ) -> dict[str, Any]:
        if bearer != "synthetic-reviewer" or (case, brief, snapshot) != (_CASE, _BRIEF, _SNAPSHOT):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return self.report

    def current_draft_version(self, bearer: str, case: str) -> str:
        return self.current

    def require_current_processing_scope(self, bearer: str, report: dict[str, Any]) -> None:
        self.scope_calls += 1
        if self.revoked:
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)


class _CountingIndex(CatalogIndex):
    calls: list[CatalogQuery]

    def __init__(self, path: Path) -> None:
        super().__init__(path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         allow_synthetic=True)
        self.calls = []

    def resolve(self, query: CatalogQuery) -> CatalogResult:
        self.calls.append(query)
        return super().resolve(query)


def _index(path: Path) -> _CountingIndex:
    fixture_docs = []
    for language, kind, title in (
        ("fr", "loi", "Code judiciaire"), ("nl", "wet", "Gerechtelijk Wetboek"),
    ):
        fixture_docs.append(CatalogEntry(CatalogDocument(
            source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT, blob_sha256="0" * 64,
            path=f"{language}/synthetic-judicial.md", numac="1967101055", language=language,
            jurisdiction="be", document_type="code", signature_date="1967-10-10",
            eli=f"https://www.ejustice.just.fgov.be/eli/{kind}/1967/10/10/1967101055/justel",
            title=title, snapshot_date="2026-10-15", act="belgium:code-judiciaire", subdivision="part-4",
        ), ("848",)))
    build_catalog(path, fixture_docs, synthetic=True)
    return _CountingIndex(path)


def _route(original: bytes, index: _CountingIndex, *, display: bool = True) -> tuple[TestClient, _SignedReader]:
    reader = _SignedReader(_report(original))
    app = FastAPI()
    router = APIRouter()

    def active(header: str | None) -> tuple[_SignedReader, str]:
        if header != _HEADER["Authorization"]:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        return reader, "synthetic-reviewer"

    def read_draft(store: _SignedReader, bearer: str, case: str, brief: str, report: dict[str, Any]) -> bytes:
        assert store is reader and report is reader.report and (case, brief) == (_CASE, _BRIEF)
        return original

    @app.exception_handler(AccessRejected)
    async def handled(_request: Request, rejected: AccessRejected) -> JSONResponse:
        return JSONResponse({"detail": rejected.code.value}, status_code=rejected.http_status)

    bind_legal_discovery(router, _ROOT, active, read_draft, None, None,
                         catalog_index=index, may_display_catalog=lambda _record: display)
    app.include_router(router)
    return TestClient(app), reader


class TestDiscoveryCoverageStage1(unittest.TestCase):
    def test_all_120_frozen_drafts_have_a_real_location_without_relabeling_baseline_queries(self) -> None:
        self.assertEqual(len(_FROZEN["cases"]), 120)
        self.assertEqual(_FROZEN["manifest_sha256"],
                         "22a93e7946bf7628b42cb9d85496c8716d132292ffedb0ed247c2c1ac52f1d63")
        for case in _FROZEN["cases"]:
            with self.subTest(case=case["id"]):
                original = _docx(case["text"])
                report = _report(original)
                before = copy.deepcopy(report)
                regions = _extract(original)
                locations, partial = _locations(report, original, catalog=True)
                self.assertEqual(report, before)  # Discovery must not modify the signed engine report.
                self.assertTrue(locations, "No silent empty result for a recognizable citation cue")
                keys = [_anchor_key(loc.anchor.model_dump()) for loc in locations]
                self.assertEqual(len(keys), len(set(keys)))
                self.assertEqual(len({(region, start) for region, start, _, _ in keys}), len(keys))
                for loc in locations:
                    anchor = loc.anchor.model_dump()
                    span = regions[anchor["region"]][anchor["start"]:anchor["end"]]
                    self.assertTrue(span and len(span) == anchor["end"] - anchor["start"])
                    self.assertRegex(span, r"(?i)^(?:art\.|article|artikel)")
                    if getattr(loc, "coverage_reason", None):
                        self.assertIn(loc.coverage_reason, _REASONS)
                        self.assertIsNone(loc.query)
                        self.assertTrue(partial)

                # The prior successfully parsed rows retain the exact approved
                # anchors and metadata selectors. Allow a future date-only
                # enhancement to set the actual frozen date, never another.
                old_anchor = case["anchor"]
                if old_anchor is not None:
                    matching = [loc for loc in locations if _anchor_key(loc.anchor.model_dump()) == _anchor_key(old_anchor)]
                    self.assertEqual(len(matching), 1)
                    loc = matching[0]
                    self.assertEqual(loc.anchor.model_dump(), old_anchor)
                    old_query = case["query"]
                    if old_query is None:
                        self.assertIsNone(loc.query)  # Explicit foreign rejection remains an abstention.
                    else:
                        actual = asdict(loc.query)
                        day = actual.pop("requested_date")
                        self.assertIn(day, (None, case["requested_date"]))
                        self.assertEqual(actual, {k: v for k, v in old_query.items() if k != "requested_date"})
                else:
                    # No oracle fields are provided to the resolver. The
                    # previously invisible rows must become explicit coverage,
                    # or eventually genuine parser support in a later PR.
                    expected_article = case["article"]
                    if expected_article is not None:
                        self.assertTrue(any(loc.anchor.article == expected_article for loc in locations))
                    for loc in locations:
                        if loc.query is None:
                            self.assertIn(getattr(loc, "coverage_reason", None), _REASONS)
                self.assertEqual(report["legal_check"]["claim_support"], "not_assessed")
                self.assertEqual(report["legal_check"]["rows"], [])
                self.assertIsNone(report["legal_check"]["corpus_pack_sha256"])

    def test_exact_offsets_across_multiple_visible_paragraphs_and_repeated_occurrences(self) -> None:
        parts = ("Éléments d’exposé – article 42 du Code QZX.",
                 "Vervolgens artikel 17 WZZ en artikel 17 WZZ.",
                 "Enfin art. 848 C. jud.")
        original = _docx(*parts)
        region = _extract(original)["word/document.xml"]
        self.assertEqual(region, "\n".join(parts))
        locations, _ = _locations(_report(original), original, catalog=True)
        starts = {loc.anchor.start for loc in locations}
        expected = {region.index("article 42"), region.index("artikel 17"),
                    region.rindex("artikel 17"), region.index("art. 848")}
        self.assertEqual(starts, expected)
        self.assertEqual(len(locations), 4)
        for loc in locations:
            text = region[loc.anchor.start:loc.anchor.end]
            self.assertTrue(text.startswith(("article 42", "artikel 17", "art. 848")))
            self.assertNotIn("\n", text)
            if loc.anchor.article != "848":
                self.assertIsNone(loc.query)
                self.assertIn(loc.coverage_reason, _REASONS)

    def test_unexamined_unknown_alias_and_bare_article_are_never_resolved(self) -> None:
        for text in ("article 42 du Code QZX", "artikel 17 WZZ", "art. 45 XZQ", "Article 42"):
            with self.subTest(text=text):
                original = _docx(text)
                locations, partial = _locations(_report(original), original, catalog=True)
                self.assertTrue(partial)
                self.assertEqual(len(locations), 1)
                self.assertIsNone(locations[0].query)
                self.assertIn(locations[0].coverage_reason, _REASONS)
                self.assertEqual(locations[0].anchor.start, 0)

    def test_reversed_and_malformed_cues_are_exact_unexamined_spans(self) -> None:
        for text, raw in (("C. jud., art. 848", "C. jud., art. 848"),
                          ("art12 Gw.", "art12 Gw."),
                          ("article 7..2 Constitution", "article 7..2"),
                          ("art. 8/ Code QZX", "art. 8/")):
            with self.subTest(text=text):
                original = _docx(text)
                locations, partial = _locations(_report(original), original, catalog=True)
                self.assertTrue(partial)
                self.assertEqual(len(locations), 1)
                loc = locations[0]
                self.assertIsNone(loc.query)
                self.assertEqual(loc.coverage_reason, "unsupported_citation_format")
                self.assertIn(raw, text[loc.anchor.start:loc.anchor.end])

    def test_unknown_alias_repeated_after_comma_keeps_both_nonoverlapping_anchors(self) -> None:
        text = "art. 36 QZX, art. 37 QZX"
        original = _docx(text)
        locations, partial = _locations(_report(original), original, catalog=True)
        self.assertTrue(partial)
        self.assertEqual(len(locations), 2)
        self.assertEqual([text[x.anchor.start:x.anchor.end] for x in locations],
                         ["art. 36 QZX", "art. 37 QZX"])
        self.assertTrue(all(loc.query is None for loc in locations))

    def test_unresolved_ranges_cannot_silently_become_first_article_candidates(self) -> None:
        for text in ("articles 36 à 38 Constitution", "artikelen 36 tot 38 Grondwet",
                     "art. 36 Constitution et suivants", "artikel 36 Grondwet en volgende"):
            with self.subTest(text=text):
                original = _docx(text)
                locations, partial = _locations(_report(original), original, catalog=True)
                self.assertTrue(partial)
                self.assertTrue(locations)
                self.assertTrue(all(loc.query is None for loc in locations))
                self.assertTrue(any(loc.coverage_reason == "range_unresolved" for loc in locations))

    def test_named_contract_and_signed_bound_engine_rows_do_not_enter_discovery(self) -> None:
        original = _docx("article 12 du contrat", "artikel 8 van het arbeidsreglement")
        report = _report(original)
        self.assertEqual(len(report["legal_check"]["document_article_routes"]["locations"]), 2)
        locations, _ = _locations(report, original, catalog=True)
        self.assertEqual(locations, [])
        for status in ("PASS", "FAIL"):
            with self.subTest(status=status):
                original = _docx("article 42 du Code QZX")
                report = _report(original)
                report["legal_check"].pop("unassessed_article_inventory", None)
                report["legal_check"]["rows"] = [{"status": status, "region": "word/document.xml",
                    "start": 0, "end": len("article 42 du Code QZX"), "article": "42", "edition_source": {}}]
                locations, _ = _locations(report, original, catalog=True)
                self.assertEqual(locations, [])

    def test_row_and_character_bounds_preserve_partial_instead_of_claiming_coverage(self) -> None:
        original = _docx(*("article 42 du Code QZX" for _ in range(MAX_ROWS + 1)))
        locations, partial = _locations(_report(original), original, catalog=True)
        self.assertTrue(partial)
        self.assertGreater(len(locations), 0)
        self.assertLessEqual(len(locations), MAX_ROWS)
        original = _docx("a" * MAX_CHARS + " article 42 du Code QZX")
        locations, partial = _locations(_report(original), original, catalog=True)
        self.assertTrue(partial)
        self.assertEqual(locations, [])

    def test_read_only_route_reports_unexamined_and_exact_post_never_calls_index(self) -> None:
        original = _docx("Privé: article 42 du Code QZX", "art. 848 C. jud.")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.sqlite"
            index = _index(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            client, reader = _route(original, index)
            with client:
                before = copy.deepcopy(reader.report)
                listed = client.get(_PATH, headers=_HEADER)
                self.assertEqual(listed.status_code, 200)
                self.assertEqual(listed.headers["cache-control"], "private, no-store")
                payload = listed.json()
                self.assertEqual(payload["schema"], "caseproof-legal-discovery-v2")
                self.assertTrue(payload["partial"])
                self.assertEqual(len(payload["locations"]), 1)
                row, = payload["unexamined_locations"]
                self.assertEqual(row["status"], "NOT_EXAMINED")
                self.assertIn(row["reason"], _REASONS)
                self.assertNotIn("Privé", listed.text)
                self.assertNotIn("QZX", listed.text)
                self.assertEqual(index.calls, [])
                anchor = _request_anchor(row)
                unresolved = client.post(_PATH, json=anchor, headers=_HEADER)
                self.assertEqual(unresolved.status_code, 200, unresolved.text)
                state = unresolved.json()
                self.assertEqual(state["status"], "NOT_EXAMINED")
                self.assertEqual(state["reason"], row["reason"])
                self.assertEqual(state["anchor"], anchor)
                self.assertEqual(state["candidates"], [])
                self.assertEqual(state["edition"], "NOT_ESTABLISHED")
                self.assertIs(state["verified"], False)
                self.assertEqual(index.calls, [])
                tampered = client.post(_PATH, json={**anchor, "end": anchor["end"] + 1}, headers=_HEADER)
                self.assertEqual(tampered.status_code, 404)
                self.assertEqual(index.calls, [])
                selected = client.post(_PATH, json=_request_anchor(payload["locations"][0]), headers=_HEADER)
                self.assertEqual(selected.status_code, 200, selected.text)
                result = selected.json()
                self.assertEqual(result["status"], "CANDIDATE")
                self.assertEqual(len(result["candidates"]), 1)
                self.assertEqual(result["candidates"][0]["numac"], "1967101055")
                self.assertEqual(result["candidates"][0]["language"], "fr")
                self.assertIs(result["verified"], False)
                self.assertEqual(result["edition"], "NOT_ESTABLISHED")
                self.assertEqual(len(index.calls), 1)
                self.assertEqual(reader.report, before)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
                reader.revoked = True
                self.assertEqual(client.get(_PATH, headers=_HEADER).status_code, 403)
                self.assertEqual(client.post(_PATH, json=anchor, headers=_HEADER).status_code, 403)
                self.assertEqual(len(index.calls), 1)

    def test_existing_ambiguity_foreign_rejection_and_language_separation(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            index = _index(Path(temp) / "catalog.sqlite")
            for text in ("art. 10 Code civil", "art. 10 Burgerlijk Wetboek", "art. 37 Code pénal",
                         "art. 37 Strafwetboek", "art. 848 Code judiciaire français", "art. 848 Gerechtelijk Wetboek Frans"):
                with self.subTest(text=text):
                    client, _ = _route(_docx(text), index)
                    with client:
                        listed = client.get(_PATH, headers=_HEADER).json()
                        self.assertEqual(len(listed["locations"]), 1)
                        response = client.post(_PATH, json=_request_anchor(listed["locations"][0]), headers=_HEADER)
                        self.assertEqual(response.status_code, 200)
                        result = response.json()
                        self.assertEqual(result["status"], "NOT_FOUND" if re.search(r"français|Frans", text) else "AMBIGUOUS")
                        self.assertTrue(result["reason"])
                        self.assertEqual(result["candidates"], [])
                        self.assertEqual(result["edition"], "NOT_ESTABLISHED")
                        self.assertIs(result["verified"], False)
            client, _ = _route(_docx("art. 848 Ger.W."), index, display=False)
            with client:
                anchor = client.get(_PATH, headers=_HEADER).json()["locations"][0]
                self.assertEqual(client.post(_PATH, json=_request_anchor(anchor), headers=_HEADER).status_code, 403)
            client, reader = _route(_docx("article 42 du Code QZX"), index)
            with client:
                self.assertEqual(client.get(_PATH).status_code, 401)
                reader.rights_gate = None
                self.assertEqual(client.get(_PATH, headers=_HEADER).status_code, 503)
                reader.rights_gate = object()
                reader.current = "new-brief"
                self.assertEqual(client.get(_PATH, headers=_HEADER).status_code, 412)
