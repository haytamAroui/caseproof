"""Local DOCX/auth-fixture route tests. The external rights decisions below are fixtures only."""
from __future__ import annotations

import hashlib
import io
import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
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
    build_catalog,
)
from application.litigation.legal_discovery_locators import LocatorDisplayPolicy
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_legal_discovery import bind_legal_discovery
from infrastructure.legal_sources.discovery_research_locators import load_research_locators
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

PROPOSAL = Path(__file__).resolve().parents[1] / "docs/legal-sources/research-locators.proposed.v1.json"
FR_REPEALED = "En vertu de l’article 1134 de l’ancien Code civil."
FR_TAX = "La demanderesse invoque l’article 49 du CIR 92."
NL_TAX = "Voor de toepassing van artikel 344, §1 WIB’92."
BASE = "/v2/matters/{case_id}/briefs/{brief_id}/dossier"
AUTH = {"Authorization": "Bearer synthetic-test-only"}


def _pin(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, data: object) -> str:
    path.write_text(json.dumps(data), encoding="utf-8")
    return _pin(path)


@pytest.fixture()
def installed(tmp_path: Path) -> tuple[CatalogIndex, Path]:
    spec = json.loads(PROPOSAL.read_bytes())
    original = spec["records"][0]
    doc = CatalogDocument(source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT,
                          blob_sha256=original["catalog_document_sha256"], path="fr/old-part.md",
                          numac=original["target_numac"], eli=None, language="fr", jurisdiction="be",
                          document_type="act", signature_date="1804-03-21", title="Synthetic Old Code part",
                          snapshot_date="2020-03-04", act="belgium:old-code-civil")
    storage = tmp_path / "synthetic.sqlite"
    build_catalog(storage, [
        CatalogEntry(doc, ("1133",)), CatalogEntry(replace(doc, numac="1804032154", blob_sha256="b"*64,
                                                          path="fr/other-part.md"), ("1135",)),
    ], synthetic=True)
    spec["catalog_sha256"] = _pin(storage)
    manifest = tmp_path / "locators.json"
    _write(manifest, spec)
    return CatalogIndex(storage, expected_sha256=spec["catalog_sha256"], allow_synthetic=True), manifest


class Store:
    rights_gate = object()

    def __init__(self, draft: str) -> None:
        doc = Document()
        doc.add_paragraph(draft)
        buf = io.BytesIO()
        doc.save(buf)
        self.original = buf.getvalue()
        self.snapshot = hashlib.sha256(self.original).hexdigest()
        self.allowed = True
        regions = {r.part: r.text for r in extract_docx_text_regions(self.original, count_paragraphs=True).regions}
        self.report = {"case_id": "test", "brief_id": "rev-1", "snapshot_hash": self.snapshot,
                       "legal_check": build_dossier_legal_check(regions, None)}

    def frozen_report(self, bearer: str, case: str, brief: str, snapshot: str, *,
                      historical: bool = False) -> dict[str, Any]:
        if (bearer, case, brief, snapshot) != ("synthetic-test-only", "test", "rev-1", self.snapshot):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return self.report

    def current_draft_version(self, bearer: str, case: str) -> str:
        return "rev-1"

    def require_current_processing_scope(self, bearer: str, report: dict[str, Any]) -> None:
        if not self.allowed or report is not self.report:
            raise AccessRejected(AccessFailure.PERMISSION_DENIED)


def _responses(
    store: Store, catalog: CatalogIndex, manifest: Path | None,
    *, policy: LocatorDisplayPolicy | None, catalog_allowed: bool = True,
) -> list[tuple[int, dict[str, Any]]]:
    index = None if manifest is None else load_research_locators(manifest, expected_sha256=_pin(manifest))
    before = deepcopy(store.report)
    app = FastAPI()
    router = APIRouter()

    def active(header: str | None) -> tuple[Store, str]:
        if header != AUTH["Authorization"]:
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        return store, "synthetic-test-only"

    bind_legal_discovery(router, BASE, active, lambda s, *_: s.original, None, None, catalog_index=catalog,
                         may_display_catalog=lambda _: catalog_allowed,
                         research_locators=index, may_display_locator=policy)

    @app.exception_handler(AccessRejected)
    async def denied(_request: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(router)
    path = "/v2/matters/test/briefs/rev-1/dossier/snapshots/" + store.snapshot + "/legal-discovery"
    out = []
    with TestClient(app) as cli:
        assert cli.get(path).status_code == 401
        listing = cli.get(path, headers=AUTH)
        assert listing.status_code == 200 and "research_handoff" not in listing.text
        for anchor in listing.json()["locations"] + listing.json()["unexamined_locations"]:
            selector = {k: anchor[k] for k in ("region", "start", "end", "article")}
            got = cli.post(path, headers=AUTH, json=selector)
            if got.status_code == 200:
                assert got.headers["cache-control"] == "private, no-store"
                assert got.headers["referrer-policy"] == "no-referrer"
            out.append((got.status_code, got.json()))
    assert store.report == before
    return out


@pytest.mark.parametrize(("draft", "kind", "number", "paragraph"), [
    (FR_REPEALED, "repeal_archive", "1804032153", None),
    (FR_TAX, "tax_year_publication", "1992041050", None),
    (NL_TAX, "amending_publication", "1992041050", 1),
])
def test_exact_research_addition_preserves_primary_and_revision(
    installed: tuple[CatalogIndex, Path], draft: str, kind: str, number: str, paragraph: int | None,
) -> None:
    catalog, manifest = installed
    store = Store(draft)
    [(plain_code, plain)] = _responses(store, catalog, None, policy=None)
    [(code, got)] = _responses(store, catalog, manifest, policy=lambda record, link: link in record.links)
    assert plain_code == code == 200
    handoff = got.pop("research_handoff")
    assert plain == got and plain["status"] == "NOT_FOUND" and not got["verified"] and not got["candidates"]
    assert got["requested_date"] is None
    assert (handoff["kind"], handoff["target_numac"], handoff["paragraph"]) == (kind, number, paragraph)
    assert handoff["status"] == "RESEARCH_ONLY" and handoff["edition"] == "NOT_ESTABLISHED"
    assert handoff["verified"] is False and "text" not in handoff and got["historical_research"]["lead"] is None
    if kind == "tax_year_publication":
        assert (handoff["scope"]["income_year"], handoff["scope"]["assessment_year"]) == (2025, 2026)
    if kind == "amending_publication":
        assert handoff["scope"]["assessment_year"] is None and handoff["scope"]["application_article"] == "169"


@pytest.mark.parametrize("draft", [
    "article 1134 du Code civil", "artikel 1134 van het oud Burgerlijk Wetboek",
    "article 1134 de l’ancien Code civil français", "article 1134, §1 de l’ancien Code civil",
    "article 50 du CIR 92", "artikel 49 WIB’92", "artikel 344 WIB’92", "artikel 344, §2 WIB’92",
    "artikel 344, §1, tweede lid WIB’92", "artikel 344, §§1 en 2 WIB’92", "article 344 du CIR 92",
    "article 1133 de l’ancien Code civil", "article 49 du CIR 92 (NUMAC 1992041051)",
])
def test_no_fallback_or_sibling_disclosure(installed: tuple[CatalogIndex, Path], draft: str) -> None:
    catalog, manifest = installed
    rows = _responses(Store(draft), catalog, manifest, policy=lambda *_: True)
    assert rows and all(code == 200 and "research_handoff" not in row for code, row in rows)


def test_refused_rights_and_midflight_revocation(installed: tuple[CatalogIndex, Path]) -> None:
    catalog, manifest = installed
    store = Store(FR_REPEALED)
    for policy, cat in ((lambda record, link: link.role == "archive", True), (lambda *_: True, False)):
        [(code, row)] = _responses(store, catalog, manifest, policy=policy, catalog_allowed=cat)
        assert code == 200 and "research_handoff" not in row and "ejustice" not in json.dumps(row)

    def revoke(*_: Any) -> bool:
        store.allowed = False
        return True

    [(code, row)] = _responses(store, catalog, manifest, policy=revoke)
    assert code == 403 and row == {"error": "permission_denied"}


def test_wrong_catalog_or_document_pin(installed: tuple[CatalogIndex, Path]) -> None:
    catalog, manifest = installed
    spec = json.loads(manifest.read_bytes())
    for field in ("document", "catalog"):
        wrong = deepcopy(spec)
        if field == "document":
            wrong["records"][0]["catalog_document_sha256"] = "0"*64
        else:
            wrong["catalog_sha256"] = "0"*64
        _write(manifest, wrong)
        [(code, row)] = _responses(Store(FR_REPEALED), catalog, manifest, policy=lambda *_: True)
        assert code == 200 and "research_handoff" not in row


def test_manifest_closed_and_not_authority(installed: tuple[CatalogIndex, Path]) -> None:
    _, path = installed
    data = json.loads(path.read_bytes())
    for fault in ("body", "verified", "extra-scope", "duplicate-identity", "foreign", "language", "empty",
                  "bool-para", "wrong-numac", "invalid-date", "url-query", "wrong-article", "dot-path",
                  "unknown-role", "numbered-edition", "duplicate-key", "oversize"):
        spec = deepcopy(data)
        r = spec["records"][0]
        if fault in ("body", "verified"):
            r[fault] = "forbidden"
        elif fault == "extra-scope":
            r["scope"]["operative_text"] = True
        elif fault == "duplicate-identity":
            spec["records"].append(r)
        elif fault == "foreign":
            r["links"][1]["url"] = r["links"][1]["url"].replace("just.fgov.be", "example.com")
        elif fault == "language":
            r["selector"]["language"] = "nl"
        elif fault == "empty":
            r["links"] = []
        elif fault == "bool-para":
            r["selector"]["paragraph"] = True
        elif fault == "wrong-numac":
            r["target_numac"] = "1804032150"
        elif fault == "invalid-date":
            r["scope"]["repeal_date"] = "2024-02-31"
        elif fault == "url-query":
            r["links"][1]["url"] += "?q=private"
        elif fault == "wrong-article":
            r["selector"]["article"] = "1134."
        elif fault == "dot-path":
            r["links"][1]["url"] = r["links"][1]["url"].replace("/2022", "/../2022")
        elif fault == "unknown-role":
            r["links"][1]["role"] = "official_consolidation"
        elif fault == "numbered-edition":
            r["edition"] = "2026"
        _write(path, spec)
        if fault == "duplicate-key":
            path.write_bytes(path.read_bytes().replace(b'"archive_number":', b'"archive_number": null, "archive_number":', 1))
        if fault == "oversize":
            path.write_bytes(path.read_bytes() + b' ' * (2 * 1024**2))
        with pytest.raises(ValueError, match="unavailable or invalid"):
            load_research_locators(path, expected_sha256=_pin(path))

    _write(path, data)
    with pytest.raises(ValueError):
        load_research_locators(path, expected_sha256="0"*64)
    link = path.with_suffix(".symlink")
    link.symlink_to(path)
    with pytest.raises(ValueError):
        load_research_locators(link, expected_sha256=_pin(path))


def test_split_act_never_chooses_between_competing_representations(
    installed: tuple[CatalogIndex, Path], tmp_path: Path,
) -> None:
    catalog, path = installed
    spec = json.loads(path.read_bytes())
    doc = catalog.research_document("1804032153", "fr", spec["catalog_sha256"])
    assert doc is not None
    other = tmp_path / "duplicate-part.sqlite"
    build_catalog(other, [CatalogEntry(doc, ()), CatalogEntry(replace(doc, path="fr/competing.md"), ())],
                  synthetic=True)
    spec["catalog_sha256"] = _pin(other)
    _write(path, spec)
    duplicate = CatalogIndex(other, expected_sha256=spec["catalog_sha256"], allow_synthetic=True)
    [(code, row)] = _responses(Store(FR_REPEALED), duplicate, path, policy=lambda *_: True)
    assert code == 200 and "research_handoff" not in row
    assert duplicate.research_document("1804032153", "fr", spec["catalog_sha256"]) is None


def test_requested_date_does_not_select_an_edition(installed: tuple[CatalogIndex, Path]) -> None:
    catalog, manifest = installed
    rows = _responses(Store("article 49 du CIR 92, dans sa version au 2 mars 1999."), catalog, manifest,
                      policy=lambda *_: True)
    [(code, row)] = rows
    assert code == 200 and row["requested_date"] == "1999-03-02"
    assert row["research_handoff"]["scope"]["assessment_year"] == 2026
    assert row["research_handoff"]["edition"] == row["edition"] == "NOT_ESTABLISHED"
    assert not row["verified"] and not row["research_handoff"]["verified"]


def test_manifest_and_grant_must_both_be_injected(installed: tuple[CatalogIndex, Path]) -> None:
    catalog, manifest = installed
    for m, p in ((manifest, None), (None, lambda *_: True)):
        with pytest.raises(ValueError, match="independent metadata display policy"):
            _responses(Store(FR_TAX), catalog, m, policy=p)


def test_policy_outage_never_discloses_resource_or_exception(installed: tuple[CatalogIndex, Path]) -> None:
    catalog, manifest = installed

    def unavailable(*_: Any) -> bool:
        raise RuntimeError("private-policy-diagnostic")

    [(code, row)] = _responses(Store(FR_REPEALED), catalog, manifest, policy=unavailable)
    wire = json.dumps(row)
    assert code == 200 and row["status"] == "NOT_FOUND" and not row["verified"]
    assert not any(token in wire for token in ("research_handoff", "ejustice", "private-policy-diagnostic"))


@pytest.mark.parametrize(("record", "fault"), [
    (0, "partial_repeal"), (0, "wrong_kind_reason"), (0, "target_is_amendment"), (0, "trailer"),
    (1, "partial_tax"), (1, "implausible_year"), (2, "whole_article"), (2, "scope_identifier"),
])
def test_one_supported_wire_shape_per_edition_kind(
    installed: tuple[CatalogIndex, Path], record: int, fault: str,
) -> None:
    _, path = installed
    spec = json.loads(path.read_bytes())
    r = spec["records"][record]
    if fault in ("partial_tax", "partial_repeal"):
        r["selector"]["paragraph"] = 2
    elif fault == "wrong_kind_reason":
        r.update(primary_reason="document_not_indexed", catalog_document_sha256=None)
        r["selector"]["numac"] = r["target_numac"]
    elif fault == "target_is_amendment":
        r["scope"]["amending_numac"] = r["target_numac"]
    elif fault == "trailer":
        r["links"][0]["url"] += "1804032153nl"
    elif fault == "whole_article":
        r["selector"]["paragraph"] = None
    elif fault == "implausible_year":
        r["scope"]["income_year"] = 999
    elif fault == "scope_identifier":
        r["scope"]["application_article"] = "not-a-provision"
    _write(path, spec)
    with pytest.raises(ValueError):
        load_research_locators(path, expected_sha256=_pin(path))


def test_whole_link_bundle_rechecked_at_release(installed: tuple[CatalogIndex, Path]) -> None:
    catalog, manifest = installed
    seen: set[str] = set()

    def one_shot(record: Any, link: Any) -> bool:
        if link.url in seen:
            return False
        seen.add(link.url)
        return True

    [(code, row)] = _responses(Store(FR_REPEALED), catalog, manifest, policy=one_shot)
    assert len(seen) == 2 and code == 200 and row["status"] == "NOT_FOUND"
    assert "research_handoff" not in row and "ejustice" not in json.dumps(row)
