"""PR #288: Multi-exhibit intake (1-50 PDFs, 300p/PDF, 1,000 total pages),
staged per-file recovery, inventory matching/anomalies, multi-PDF and sub-PDF
exhibit mappings, rights fences, and SQL contract checks. Zero paid AI calls.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from docx import Document
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from reportlab.pdfgen import canvas

from application.capacity_envelope import (
    MAX_EXHIBITS,
    MAX_INTAKE_BYTES,
    MAX_PDF_PAGES,
    MAX_SOURCE_BYTES,
    MAX_SOURCE_COUNT,
    MAX_TOTAL_DOSSIER_PAGES,
    refusal_reason,
)
from application.litigation.exhibit_reconciliation import build_exhibit_reconciliation
from application.litigation.inventory_matching import build_intake_matching
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_export_release import LIMITS, _checked_artifacts
from apps.api.dossier_journey import (
    DossierStore,
    ExhibitSourceBinding,
    IdentityConfirmation,
    PageConfirmation,
    create_dossier_router,
)
from apps.api.signed_supabase_originals import (
    OriginalRef,
    PrivateObjectNotVisible,
    PrivateStorageDenied,
    PrivateStorageOutcomeUnknown,
)
from apps.api.workspace_intake import (
    ManifestReservationCommand,
    WorkspaceIntake,
    create_workspace_intake_router,
)
from domains.disputes.dossier_verification import build_findings
from domains.disputes.exhibit_identity import InventoryStatus
from infrastructure.parsers.docx_reference_discovery import discover_docx_references
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from tests.test_f6_reviewed_exports import SignedReleaseStore

ORG_ID = "11111111-1111-4111-8111-111111111111"
CASE_ID = "22222222-2222-4222-8222-222222222222"


def _make_pdf(pages: int, label: str = "Page") -> bytes:
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, invariant=1)
    for number in range(1, pages + 1):
        pdf.drawString(40, 750, f"{label} {number}")
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _make_docx(lines: list[str]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _meta(role: str, filename: str, data: bytes) -> dict[str, object]:
    media = {
        "draft": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "inventory": "text/plain",
        "exhibit": "application/pdf",
    }[role]
    return {
        "role": role,
        "filename": filename,
        "media_type": media,
        "sha256": hashlib.sha256(data).hexdigest(),
        "byte_length": len(data),
    }


def _in_memory_intake(
    monkeypatch: pytest.MonkeyPatch,
    files: list[tuple[str, str, bytes]],
    *,
    fail_once_filename: str | None = None,
    rights_gate: object | None = None,
    can_read: Callable[[str, str], bool] | None = None,
) -> tuple[TestClient, list[dict[str, object]], dict[str, bytes], dict[str, int]]:
    import apps.api.workspace_intake as module

    rows = [
        {**_meta(role, name, raw), "document_id": str(uuid4()), "version_id": str(uuid4())}
        for role, name, raw in files
    ]
    storage: dict[str, bytes] = {}
    calls = {"put": 0, "read": 0}
    fail_state = {"armed": fail_once_filename}

    client = Mock()
    client.bundle_manifest.return_value = {"case_id": CASE_ID, "sources": rows}
    client.library.source.side_effect = lambda **kw: next(
        (
            OriginalRef(
                UUID(ORG_ID),
                UUID(CASE_ID),
                UUID(str(r["document_id"])),
                UUID(str(r["version_id"])),
                str(r["sha256"]),
                str(r["media_type"]),
            ),
            int(str(r["byte_length"])),
        )
        for r in rows
        if r["version_id"] == kw["version_id"]
    )

    def put_once(**kw: object) -> None:
        calls["put"] += 1
        vid = str(kw["version_id"])
        row = next(r for r in rows if r["version_id"] == vid)
        if fail_state["armed"] == row["filename"]:
            fail_state["armed"] = None
            raise PrivateStorageOutcomeUnknown("simulated interruption")
        storage[vid] = kw["data"]  # type: ignore[assignment]

    import threading

    read_lock = threading.Lock()

    def read(**kw: object) -> bytes:
        with read_lock:
            calls["read"] += 1
        vid = str(kw["version_id"])
        if can_read is not None and not can_read(str(kw["bearer"]), vid):
            raise PrivateStorageDenied("unavailable")
        if vid not in storage:
            raise PrivateObjectNotVisible("missing")
        return storage[vid]

    client.library.put_once.side_effect = put_once
    client.library.read.side_effect = read

    store = DossierStore.__new__(DossierStore)
    store.receipt_key = b"test-intake-key"
    store.client = client
    store.rights_gate = rights_gate
    store.rpc = Mock(return_value={"bundle_signature": "d" * 64, "confirmation": None})

    service = WorkspaceIntake(client, store)
    service.register = Mock(return_value={"case_id": CASE_ID, "sources": rows})

    conn = Mock()
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = json.dumps(
        [{"version_id": rows[0]["version_id"]}]
    ).encode()
    monkeypatch.setattr(module.http.client, "HTTPSConnection", Mock(return_value=conn))

    from fastapi.responses import JSONResponse

    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def _denied(_request: object, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.state.intake_fixture = service
    app.include_router(create_workspace_intake_router(service))
    return TestClient(app), rows, storage, calls


def _checks(client: TestClient, files: list[tuple[str, str, bytes]]) -> list[dict[str, object]]:
    results = []
    for role, name, raw in files:
        meta = _meta(role, name, raw)
        response = client.post(
            f"/v2/workspace/intake/matters/{CASE_ID}/preflight/{role}",
            headers={"Authorization": "Bearer synthetic", "Content-Type": str(meta["media_type"]),
                     "X-CaseProof-SHA256": str(meta["sha256"])}, content=raw,
        )
        assert response.status_code == 200, response.text
        results.append(response.json())
    return results


def test_ten_exhibit_three_hundred_page_milestone_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    draft = _make_docx([f"Voir Pièce {i}, PDF p. 1." for i in range(1, 11)])
    inventory = "\n".join(f"Pièce {i} - Annexe {i}" for i in range(1, 11)).encode("utf-8")
    exhibits = [("exhibit", f"piece_{i}.pdf", _make_pdf(30, f"Piece {i}")) for i in range(1, 11)]
    files = [("draft", "draft.docx", draft), ("inventory", "inventory.txt", inventory), *exhibits]

    client, rows, _storage, calls = _in_memory_intake(monkeypatch, files)
    manifest_payload = {
        "checks": _checks(client, files),
        "request_id": str(uuid4()),
        "files": [_meta(role, name, raw) for role, name, raw in files],
    }
    res = client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/manifests",
        headers={"Authorization": "Bearer synthetic"},
        json=manifest_payload,
    )
    assert res.status_code == 200
    reserved = res.json()
    assert len(reserved["sources"]) == 12
    assert reserved["readback_complete"] is False

    for (role, name, raw), row in zip(files, rows, strict=True):
        media = str(row["media_type"])
        up = client.post(
            f"/v2/workspace/intake/matters/{CASE_ID}/sources/{row['document_id']}/{row['version_id']}/bytes",
            headers={
                "Authorization": "Bearer synthetic",
                "Content-Type": media,
                "X-CaseProof-SHA256": hashlib.sha256(raw).hexdigest(),
            },
            content=raw,
        )
        assert up.status_code == 200, (name, up.text)
        body = up.json()
        assert body["source"]["readback"] == "verified"
        if role == "exhibit":
            assert body["source"]["page_count"] == 30

    assert calls["put"] == 12
    final = client.get(
        f"/v2/workspace/intake/matters/{CASE_ID}",
        headers={"Authorization": "Bearer synthetic"},
    )
    assert final.status_code == 200
    view = final.json()
    assert view["readback_complete"] is True
    replay = client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/manifests",
        headers={"Authorization": "Bearer synthetic"}, json=manifest_payload,
    )
    assert replay.json() == view and calls["put"] == 12
    assert view["total_pdf_pages"] == 300
    assert view["max_total_dossier_pages"] == 1000
    assert len(view["matching"]["candidates"]) == 10
    assert all(c["match_kind"] == "single_pdf" and c["confirmed"] is False for c in view["matching"]["candidates"])
    assert view["matching"]["missing_exhibits"] == []
    assert view["matching"]["unexpected_exhibits"] == []

    # Verify deterministic findings across all 10 confirmed exhibits.
    confirmation = {
        "request_id": str(uuid4()),
        "payload": {
            "inventory_complete": True,
            "entries": [
                {
                    "label": "piece",
                    "number": str(i),
                    "source_version_id": str(rows[i + 1]["version_id"]),
                    "pages": [],
                }
                for i in range(1, 11)
            ],
            "exceptions": [],
        },
    }
    sources_with_pages = [
        {**r, "page_count": 30 if r["role"] == "exhibit" else None} for r in rows
    ]
    discovery = discover_docx_references(draft)
    regions = {r.part: r.text for r in extract_docx_text_regions(draft).regions}
    found = build_findings(
        discovery,
        regions,
        sources_with_pages,
        confirmation,
        inventory_status=InventoryStatus.CONFIRMED_COMPLETE,
    )
    assert found["coverage"]["checked"] == 10
    assert found["coverage"]["unresolved"] == 0

    # Export stays bounded under inline release caps.
    release_store = SignedReleaseStore()
    release_store.report["human_decisions"] = release_store.decisions
    artifacts = _checked_artifacts(release_store.report, release_store.original)
    assert all(0 < len(v) <= LIMITS[k] for k, v in artifacts.items())


def test_fifty_exhibit_and_one_thousand_page_boundaries() -> None:
    draft = _meta("draft", "draft.docx", b"d")
    inv = _meta("inventory", "inv.txt", b"i")
    exhibits_50 = [_meta("exhibit", f"p{i}.pdf", b"p") for i in range(1, MAX_EXHIBITS + 1)]
    ok = ManifestReservationCommand(request_id=str(uuid4()), files=[draft, inv, *exhibits_50])
    assert len(ok.files) == MAX_SOURCE_COUNT == 52

    exhibits_51 = [*exhibits_50, _meta("exhibit", "p51.pdf", b"p")]
    with pytest.raises(ValidationError):
        ManifestReservationCommand(request_id=str(uuid4()), files=[draft, inv, *exhibits_51])
    with pytest.raises(ValidationError):
        ManifestReservationCommand(request_id=str(uuid4()), files=[draft, inv])

    assert refusal_reason(
        source_count=6,
        byte_lengths=[100] * 6,
        inventory_bytes=10,
        pdf_page_counts=[300, 300, 300, 100],
    ) is None
    assert refusal_reason(
        source_count=6,
        byte_lengths=[100] * 6,
        inventory_bytes=10,
        pdf_page_counts=[300, 300, 300, 101],
    ) == "CAPACITY_TOTAL_DOSSIER_PAGES"
    assert refusal_reason(
        source_count=3,
        byte_lengths=[1, 1, MAX_SOURCE_BYTES + 1],
        inventory_bytes=1,
        pdf_page_counts=[1],
    ) == "CAPACITY_SOURCE_BYTES"
    assert refusal_reason(
        source_count=13,
        byte_lengths=[50_000_000] * 10 + [1, 1, 1],
        inventory_bytes=1,
        pdf_page_counts=[1],
    ) == "CAPACITY_INTAKE_BYTES"
    assert MAX_INTAKE_BYTES == 500_000_000
    assert MAX_TOTAL_DOSSIER_PAGES == 1_000
    assert MAX_PDF_PAGES == 300


def test_inventory_matching_anomalies_and_multipart_and_bundle() -> None:
    inv_text = "\n".join([
        "Pièce 1 - Contrat cadre principal",
        "Pièce 1 - Doublon contrat cadre",
        "Stuk 2 - Factuur april",
        "Stuk 3 - Bankafschriften",
        "Pièce 4 - Missing doc",
        "Pièce 5 - Annexe dans bundel",
        "Pièce 6 - Annexe dans bundel",
        "Stuk 7bis - Addendum",
    ])
    sources = [
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "piece_1_contrat.pdf", "sha256": "1" * 64, "page_count": 4},
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "stuk_2_factuur.pdf", "sha256": "2" * 64, "page_count": 2},
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "stuk_3_deel1.pdf", "sha256": "3" * 64, "page_count": 5},
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "stuk_3_deel2.pdf", "sha256": "4" * 64, "page_count": 6},
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "pieces_5-6.pdf", "sha256": "5" * 64, "page_count": 12},
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "stuk_7bis.pdf", "sha256": "1" * 64, "page_count": 1},
        {"role": "exhibit", "version_id": str(uuid4()), "filename": "extra_unlisted.pdf", "sha256": "9" * 64, "page_count": 3},
    ]
    summary = build_intake_matching(inventory_text=inv_text, sources=sources)
    by_key = {(c.label, c.number): c for c in summary.candidates}
    assert by_key[("piece", "1")].match_kind == "single_pdf"
    assert by_key[("piece", "1")].confirmed is False
    assert by_key[("stuk", "2")].match_kind == "single_pdf"
    assert by_key[("stuk", "3")].match_kind == "multi_pdf_exhibit_candidate"
    assert [b.part_order for b in by_key[("stuk", "3")].suggested_bindings] == [1, 2]
    assert by_key[("piece", "4")].match_kind == "unmatched"
    assert by_key[("piece", "5")].match_kind == "multi_exhibit_bundle_candidate"
    assert by_key[("piece", "5")].suggested_bindings[0].pdf_page_start is None
    assert by_key[("piece", "6")].match_kind == "multi_exhibit_bundle_candidate"
    assert by_key[("stuk", "7bis")].match_kind == "single_pdf"
    assert [(m.label, m.number) for m in summary.missing_exhibits] == [("piece", "4")]
    assert [u.filename for u in summary.unexpected_exhibits] == ["extra_unlisted.pdf"]
    assert len(summary.duplicate_exhibits.duplicate_content) == 1
    assert summary.duplicate_exhibits.duplicate_content[0].sha256 == "1" * 64
    assert len(summary.duplicate_exhibits.duplicate_inventory_entries) == 1
    assert summary.duplicate_exhibits.duplicate_inventory_entries[0].occurrences == 2
    assert summary.total_pdf_pages == 33


def test_one_pdf_multiple_exhibits_enforces_confirmed_page_span() -> None:
    bundle_ver = str(uuid4())
    bundle_doc = str(uuid4())
    draft = _make_docx([
        "Voir Pièce 1, PDF p. 5.",
        "Voir Pièce 2, PDF p. 15.",
        "Voir Pièce 2, PDF p. 3.",
    ])
    sources = [
        {
            "role": "exhibit",
            "document_id": bundle_doc,
            "version_id": bundle_ver,
            "sha256": "a" * 64,
            "page_count": 25,
            "filename": "pieces_1-2.pdf",
        }
    ]
    confirmation = {
        "payload": {
            "inventory_complete": True,
            "exceptions": [],
            "entries": [
                {
                    "label": "piece",
                    "number": "1",
                    "source_version_id": bundle_ver,
                    "source_bindings": [
                        {"source_version_id": bundle_ver, "part_order": 1, "pdf_page_start": 1, "pdf_page_end": 12}
                    ],
                    "pages": [],
                },
                {
                    "label": "piece",
                    "number": "2",
                    "source_version_id": bundle_ver,
                    "source_bindings": [
                        {"source_version_id": bundle_ver, "part_order": 1, "pdf_page_start": 13, "pdf_page_end": 25}
                    ],
                    "pages": [],
                },
            ],
        }
    }
    discovery = discover_docx_references(draft)
    regions = {r.part: r.text for r in extract_docx_text_regions(draft).regions}
    found = build_findings(discovery, regions, sources, confirmation)
    f1, f2_ok, f2_oob = found["findings"]
    assert f1["technical_check"] == "checked" and f1["pdf_page"] == 5
    assert f2_ok["technical_check"] == "checked" and f2_ok["pdf_page"] == 15
    assert f2_oob["identity"] == "resolved"
    assert f2_oob["page_mapping"] == "unmapped"
    assert f2_oob["page_mapping_reason"] == "pdf_page_outside_confirmed_exhibit_range"
    assert f2_oob["technical_check"] == "unresolved"


def test_one_exhibit_multiple_pdfs_resolves_explicit_part_and_refuses_bare_pdf_page() -> None:
    p1_ver, p2_ver = str(uuid4()), str(uuid4())
    p1_doc, p2_doc = str(uuid4()), str(uuid4())
    draft = _make_docx([
        "Zie Stuk 3, gedrukte p. 12.",
        "Zie Stuk 3, PDF p. 2.",
    ])
    sources = [
        {"role": "exhibit", "document_id": p1_doc, "version_id": p1_ver, "sha256": "1" * 64, "page_count": 10, "filename": "stuk_3_deel1.pdf"},
        {"role": "exhibit", "document_id": p2_doc, "version_id": p2_ver, "sha256": "2" * 64, "page_count": 8, "filename": "stuk_3_deel2.pdf"},
    ]
    confirmation = {
        "payload": {
            "inventory_complete": True,
            "exceptions": [],
            "entries": [
                {
                    "label": "stuk",
                    "number": "3",
                    "source_version_id": None,
                    "source_bindings": [
                        {"source_version_id": p1_ver, "part_order": 1, "pdf_page_start": 1, "pdf_page_end": 10},
                        {"source_version_id": p2_ver, "part_order": 2, "pdf_page_start": 1, "pdf_page_end": 8},
                    ],
                    "pages": [
                        {
                            "space": "printed",
                            "label": "12",
                            "pdf_page": 2,
                            "source_version_id": p2_ver,
                            "rationale": "Inspected page 12 in part 2",
                        }
                    ],
                }
            ],
        }
    }
    discovery = discover_docx_references(draft)
    regions = {r.part: r.text for r in extract_docx_text_regions(draft).regions}
    found = build_findings(discovery, regions, sources, confirmation)
    f_printed, f_bare = found["findings"]
    assert f_printed["identity"] == "resolved"
    assert f_printed["version_id"] == p2_ver
    assert f_printed["source_sha256"] == "2" * 64
    assert f_printed["pdf_page"] == 2
    assert f_printed["technical_check"] == "checked"
    assert f_printed["bound_source_version_ids"] == [p1_ver, p2_ver]
    assert f_bare["identity"] == "resolved"
    assert f_bare["page_mapping"] == "unmapped"
    assert f_bare["page_mapping_reason"] == "multi_pdf_exhibit_requires_explicit_page_mapping"
    assert f_bare["version_id"] is None
    assert f_bare["technical_check"] == "unresolved"

    # Both parts accounted for in exhibit reconciliation (neither flagged unlabelled).
    recon = build_exhibit_reconciliation(
        discovery.references,
        inventory_identities={("stuk", "3")},
        inventory_readable=True,
        main_body_scanned=True,
        confirmed_entries=confirmation["payload"]["entries"],
        sources=sources,
        draft_regions=regions,
    )
    assert recon["rows"] == []


def test_staged_upload_recovery_tampered_sha_foreign_version_and_rights_denial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft = _make_docx(["Voir Pièce 1, PDF p. 1."])
    inv = b"Piece 1 - Facture\n"
    pdf = _make_pdf(2, "Facture")
    files = [("draft", "draft.docx", draft), ("inventory", "inventory.txt", inv), ("exhibit", "piece_1.pdf", pdf)]

    client, rows, _storage, calls = _in_memory_intake(
        monkeypatch, files, fail_once_filename="piece_1.pdf"
    )
    client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/manifests",
        headers={"Authorization": "Bearer synthetic"},
        json={"request_id": str(uuid4()), "checks": _checks(client, files),
              "files": [_meta(r, n, d) for r, n, d in files]},
    )

    # Tampered SHA rejected with 422 and zero Storage write.
    p_row = rows[2]
    bad = client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/sources/{p_row['document_id']}/{p_row['version_id']}/bytes",
        headers={
            "Authorization": "Bearer synthetic",
            "Content-Type": "application/pdf",
            "X-CaseProof-SHA256": "0" * 64,
        },
        content=pdf,
    )
    assert bad.status_code == 422
    assert calls["put"] == 0

    # Foreign version rejected with 404.
    foreign = client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/sources/{p_row['document_id']}/{uuid4()}/bytes",
        headers={
            "Authorization": "Bearer synthetic",
            "Content-Type": "application/pdf",
            "X-CaseProof-SHA256": hashlib.sha256(pdf).hexdigest(),
        },
        content=pdf,
    )
    assert foreign.status_code in (403, 404)

    # First upload of piece_1.pdf hits simulated unknown outcome; retry succeeds without overwriting draft/inv.
    for (_, _, raw), row in zip(files, rows, strict=True):
        res = client.post(
            f"/v2/workspace/intake/matters/{CASE_ID}/sources/{row['document_id']}/{row['version_id']}/bytes",
            headers={
                "Authorization": "Bearer synthetic",
                "Content-Type": str(row["media_type"]),
                "X-CaseProof-SHA256": hashlib.sha256(raw).hexdigest(),
            },
            content=raw,
        )
        if row["filename"] == "piece_1.pdf":
            assert res.status_code == 503
        else:
            assert res.status_code == 200
    retry = client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/sources/{p_row['document_id']}/{p_row['version_id']}/bytes",
        headers={
            "Authorization": "Bearer synthetic",
            "Content-Type": "application/pdf",
            "X-CaseProof-SHA256": hashlib.sha256(pdf).hexdigest(),
        },
        content=pdf,
    )
    assert retry.status_code == 200
    assert retry.json()["readback_complete"] is True
    assert calls["put"] == 4

    # Rights denial blocks write fail-closed.
    denied_gate = Mock()
    denied_gate.require.side_effect = AccessRejected(AccessFailure.RESOURCE_MASKED)
    denied_client, denied_rows, _, denied_calls = _in_memory_intake(
        monkeypatch, files, rights_gate=denied_gate
    )
    dr = denied_rows[2]
    blocked = denied_client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/sources/{dr['document_id']}/{dr['version_id']}/bytes",
        headers={
            "Authorization": "Bearer synthetic",
            "Content-Type": "application/pdf",
            "X-CaseProof-SHA256": hashlib.sha256(pdf).hexdigest(),
        },
        content=pdf,
    )
    assert blocked.status_code in (403, 404)
    assert denied_calls["put"] == 0


def test_confirmation_route_rejects_foreign_and_out_of_span_bindings() -> None:
    p1_ver, p2_ver = str(uuid4()), str(uuid4())
    draft_ver = str(uuid4())
    sources = [
        {"role": "draft", "version_id": draft_ver, "document_id": str(uuid4()), "sha256": "a" * 64},
        {"role": "inventory", "version_id": str(uuid4()), "document_id": str(uuid4()), "sha256": "b" * 64},
        {"role": "exhibit", "version_id": p1_ver, "document_id": str(uuid4()), "sha256": "c" * 64, "page_count": 10},
        {"role": "exhibit", "version_id": p2_ver, "document_id": str(uuid4()), "sha256": "d" * 64, "page_count": 5},
    ]
    inv_id = str(sources[1]["version_id"])
    store = DossierStore.__new__(DossierStore)
    store.sources = Mock(return_value=(sources, {inv_id: b"Piece 1\n"}))
    store.rpc = Mock(return_value={"request_id": str(uuid4())})
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    client = TestClient(app)

    # Multi-PDF page mapping without source_version_id is rejected.
    res = client.post(
        f"/v2/matters/{CASE_ID}/briefs/{draft_ver}/dossier/confirmation",
        headers={"Authorization": "Bearer synthetic"},
        json={
            "bundle_signature": "e" * 64,
            "request_id": str(uuid4()),
            "inventory_complete": True,
            "entries": [
                {
                    "label": "piece",
                    "number": "1",
                    "source_version_id": None,
                    "source_bindings": [
                        {"source_version_id": p1_ver, "part_order": 1, "pdf_page_start": 1, "pdf_page_end": 5},
                        {"source_version_id": p2_ver, "part_order": 2, "pdf_page_start": 1, "pdf_page_end": 5},
                    ],
                    "pages": [{"space": "printed", "label": "2", "pdf_page": 2, "rationale": "Missing source"}],
                }
            ],
            "exceptions": [],
        },
    )
    assert res.status_code == 422

    # Page outside confirmed [1, 5] span rejected.
    res_oob = client.post(
        f"/v2/matters/{CASE_ID}/briefs/{draft_ver}/dossier/confirmation",
        headers={"Authorization": "Bearer synthetic"},
        json={
            "bundle_signature": "e" * 64,
            "request_id": str(uuid4()),
            "inventory_complete": True,
            "entries": [
                {
                    "label": "piece",
                    "number": "1",
                    "source_version_id": p1_ver,
                    "source_bindings": [
                        {"source_version_id": p1_ver, "part_order": 1, "pdf_page_start": 1, "pdf_page_end": 5}
                    ],
                    "pages": [
                        {
                            "space": "printed",
                            "label": "6",
                            "pdf_page": 6,
                            "source_version_id": p1_ver,
                            "rationale": "Out of span",
                        }
                    ],
                }
            ],
            "exceptions": [],
        },
    )
    assert res_oob.status_code == 422

    # Valid models serialize cleanly.
    valid = IdentityConfirmation(
        label="piece",
        number="1",
        source_version_id=None,
        source_bindings=[ExhibitSourceBinding(source_version_id=p1_ver, part_order=1, pdf_page_start=1, pdf_page_end=5)],
        pages=[PageConfirmation(space="printed", label="1", pdf_page=1, source_version_id=p1_ver, rationale="Valid")],
    )
    assert len(valid.source_bindings) == 1


def test_pr288_sql_migration_preserves_security_invariants() -> None:
    sql_path = Path("supabase/migrations/20261223100000_caseproof_multi_exhibit_intake_capacity.sql")
    sql = sql_path.read_text(encoding="utf-8")
    assert "file_size_limit = 52428800" in sql
    assert "octet_length(serialized) <= 8000000" in sql
    assert "not between 3 and 52" in sql
    assert "v_total_length > 500000000" in sql
    assert "v_exhibits not between 1 and 50" in sql
    assert "not between 1 and 52" in sql
    assert "set search_path to ''" in sql or "set search_path=''" in sql
    assert "revoke all on function public.caseproof_dev_register_bundle" in sql
    assert "revoke all on function public.caseproof_dossier" in sql
    assert "revoke all on function caseproof._rights_require_bundle" in sql
    assert "revoke all on function caseproof._rights_export_manifest_fence" in sql
    assert "is distinct from 'object'" in sql
    assert "dossier_releases" not in sql


def test_total_dossier_page_overflow_rejected_before_registration() -> None:
    import base64

    from apps.api.workspace_intake import IntakeCommand, preflight

    draft = _make_docx(["Voir Pièce 1."])
    inv = b"Piece 1\n"
    p_300 = _make_pdf(300, "A")
    # 4 * 300 = 1200 > 1000 total pages (each PDF is <= 300 pages!).
    items = [("draft", "d.docx", draft), ("inventory", "i.txt", inv)] + [
        ("exhibit", f"p{i}.pdf", p_300) for i in range(1, 5)
    ]
    cmd = IntakeCommand(
        request_id=str(uuid4()),
        files=[
            {**_meta(r, n, raw), "content_base64": base64.b64encode(raw).decode("ascii")}
            for r, n, raw in items
        ],
    )
    with pytest.raises(HTTPException) as failure:
        preflight(cmd)
    assert failure.value.status_code == 422
    assert "CAPACITY_TOTAL_DOSSIER_PAGES" in str(failure.value.detail)


def test_invalid_inventory_rejected_before_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    files = [("draft", "d.docx", _make_docx(["draft"])), ("inventory", "i.txt", b"Piece 1"),
             ("exhibit", "p.pdf", _make_pdf(1))]
    client, _, storage, _ = _in_memory_intake(monkeypatch, files)
    url = f"/v2/workspace/intake/matters/{CASE_ID}"
    auth = {"Authorization": "Bearer synthetic"}
    invalid = b"\xff"
    assert client.post(url + "/preflight/inventory", content=invalid, headers={
        **auth, "Content-Type": "text/plain", "X-CaseProof-SHA256": hashlib.sha256(invalid).hexdigest(),
    }).status_code == 422
    checks = _checks(client, files)
    data = {"request_id": str(uuid4()), "checks": checks, "files": [_meta(*item) for item in files]}
    checks[-1]["pages"] = 2
    assert client.post(url + "/manifests", headers=auth, json=data).status_code == 422
    checks[-1]["pages"] = 1
    assert client.post(url + "/manifests", headers=auth, json=data).status_code == 200
    assert not storage


def test_oversized_duplicate_summary_keeps_inventory_readable() -> None:
    inventory = "".join(f"Piece {i}\n" * 2 for i in range(1, 66)) + "Piece 66\n" * 513
    summary = build_intake_matching(inventory_text=inventory, sources=[])
    assert len(summary.duplicate_exhibits.duplicate_inventory_entries) == 64
    assert "omitted from summary: 2" in summary.advisory_notice


def test_fifty_exhibit_one_thousand_page_staged_upload_is_linear_and_single_source_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft = _make_docx(["Voir Pièce 1, PDF p. 20."])
    inventory = "\n".join(f"Pièce {i} - Annexe {i}" for i in range(1, 51)).encode("utf-8")
    pdf_20 = _make_pdf(20, "Scale page")
    exhibits = [("exhibit", f"piece_{i}.pdf", pdf_20) for i in range(1, 51)]
    files = [("draft", "draft.docx", draft), ("inventory", "inventory.txt", inventory), *exhibits]

    client, rows, storage, calls = _in_memory_intake(monkeypatch, files)
    manifest_payload = {
        "checks": _checks(client, files),
        "request_id": str(uuid4()),
        "files": [_meta(role, name, raw) for role, name, raw in files],
    }
    res = client.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/manifests",
        headers={"Authorization": "Bearer synthetic"},
        json=manifest_payload,
    )
    assert res.status_code == 200
    assert res.json()["readback_complete"] is False

    for (role, name, raw), row in zip(files, rows, strict=True):
        up = client.post(
            f"/v2/workspace/intake/matters/{CASE_ID}/sources/{row['document_id']}/{row['version_id']}/bytes",
            headers={
                "Authorization": "Bearer synthetic",
                "Content-Type": str(row["media_type"]),
                "X-CaseProof-SHA256": hashlib.sha256(raw).hexdigest(),
            },
            content=raw,
        )
        assert up.status_code == 200, (name, up.text)
        if role == "exhibit":
            assert up.json()["source"]["page_count"] == 20

    final = client.get(
        f"/v2/workspace/intake/matters/{CASE_ID}",
        headers={"Authorization": "Bearer synthetic"},
    )
    assert final.status_code == 200
    view = final.json()
    assert view["readback_complete"] is True
    assert view["total_pdf_pages"] == 1000
    assert calls["put"] == 52
    # 52 registration reads + 104 per-file reads + 51 fresh cached siblings on the
    # only globally complete upload receipt + 52 independent final context reads.
    assert calls["read"] <= 259, f"Expected O(N) reads, got {calls['read']}"

    # DossierStore.source_original reads strictly one object, masks foreign/unknown, verifies hash.
    store = DossierStore.__new__(DossierStore)
    store.client = Mock()
    store.client.bundle_manifest.return_value = {"case_id": CASE_ID, "sources": rows}
    single_reads = {"n": 0}

    def _single_read(**kw: object) -> bytes:
        single_reads["n"] += 1
        return storage[str(kw["version_id"])]

    store.client.library.read.side_effect = _single_read
    brief_id = str(rows[0]["version_id"])
    target_id = str(rows[25]["version_id"])
    src, raw_bytes = store.source_original("bearer", CASE_ID, brief_id, target_id)
    assert single_reads["n"] == 1
    assert src["version_id"] == target_id
    assert raw_bytes == pdf_20

    with pytest.raises(AccessRejected) as masked_brief:
        store.source_original("bearer", CASE_ID, str(uuid4()), target_id)
    assert masked_brief.value.code == AccessFailure.RESOURCE_MASKED

    with pytest.raises(AccessRejected) as masked_ver:
        store.source_original("bearer", CASE_ID, brief_id, str(uuid4()))
    assert masked_ver.value.code == AccessFailure.RESOURCE_MASKED

    store.client.library.read.side_effect = lambda **kw: b"corrupted"
    with pytest.raises(AccessRejected) as corrupt:
        store.source_original("bearer", CASE_ID, brief_id, target_id)
    assert corrupt.value.code == AccessFailure.SERVICE_UNAVAILABLE


def test_signed_source_library_skips_redundant_reads_and_handles_concurrent_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.api.signed_supabase_originals import PrivateStorageExists, SignedOriginalsStorage
    from apps.api.signed_supabase_source_library import SignedSourceLibrary

    draft = _make_docx(["Voir Pièce 1, PDF p. 1."])
    inv = b"Piece 1 - Facture\n"
    pdf = _make_pdf(1, "Facture")
    files = [("draft", "draft.docx", draft), ("inventory", "inventory.txt", inv), ("exhibit", "piece_1.pdf", pdf)]
    rows = [
        {**_meta(role, name, raw), "document_id": str(uuid4()), "version_id": str(uuid4())}
        for role, name, raw in files
    ]
    by_vid = {str(r["version_id"]): r for r in rows}
    storage: dict[str, bytes] = {}
    counts = {"source": 0, "put": 0, "get": 0}
    simulate_exists: dict[str, bytes | None] = {"payload": None}

    storage_client = SignedOriginalsStorage("sb_publishable_synthetic")
    library = SignedSourceLibrary(storage_client)

    def fake_source(*_args: object, version_id: str, **_kw: object) -> tuple[OriginalRef, int]:
        counts["source"] += 1
        r = by_vid[version_id]
        return (
            OriginalRef(
                UUID(ORG_ID),
                UUID(CASE_ID),
                UUID(str(r["document_id"])),
                UUID(version_id),
                str(r["sha256"]),
                str(r["media_type"]),
            ),
            int(str(r["byte_length"])),
        )

    def fake_put_once(_self: object, ref: OriginalRef, _bearer: str, payload: bytes) -> None:
        counts["put"] += 1
        if simulate_exists["payload"] is not None:
            storage[str(ref.version_id)] = simulate_exists["payload"]
            raise PrivateStorageExists("already uploaded concurrently")
        storage[str(ref.version_id)] = payload

    def fake_get_verified(_self: object, ref: OriginalRef, _bearer: str) -> bytes:
        counts["get"] += 1
        vid = str(ref.version_id)
        if vid not in storage:
            raise PrivateObjectNotVisible("missing")
        return storage[vid]

    monkeypatch.setattr(SignedSourceLibrary, "source", fake_source)
    monkeypatch.setattr(SignedOriginalsStorage, "put_once", fake_put_once)
    monkeypatch.setattr(SignedOriginalsStorage, "get_verified", fake_get_verified)

    client = Mock()
    client.bundle_manifest.return_value = {"case_id": CASE_ID, "sources": rows}
    client.library = library

    store = DossierStore.__new__(DossierStore)
    store.receipt_key = b"test-intake-key"
    store.client = client
    store.rights_gate = None

    service = WorkspaceIntake(client, store)
    service.register = Mock(return_value={"case_id": CASE_ID, "sources": rows})

    # Seed _known_absent via register_manifest (all 3 absent).
    checks = [
        {
            "pages": 1 if r["role"] == "exhibit" else 0,
            "proof": store.receipt(
                {
                    "scope": "intake-preflight-v1",
                    "case": CASE_ID,
                    "role": r["role"],
                    "sha256": r["sha256"],
                    "size": r["byte_length"],
                    "pages": 1 if r["role"] == "exhibit" else 0,
                }
            ),
        }
        for r in rows
    ]
    cmd = ManifestReservationCommand(
        request_id=str(uuid4()),
        files=[_meta(role, name, raw) for role, name, raw in files],
        checks=checks,
    )
    service.register_manifest("signed", CASE_ID, cmd)
    assert counts["get"] == 3

    # Case 1: Fresh upload keeps the signed pre-write read but skips duplicate trailing read.
    counts.update({"source": 0, "put": 0, "get": 0})
    r0 = rows[0]
    receipt = service.upload_source_bytes(
        "signed", CASE_ID, str(r0["document_id"]), str(r0["version_id"]), draft, str(r0["sha256"]), str(r0["media_type"])
    )
    assert receipt.source.readback == "verified"
    assert counts == {"source": 5, "put": 1, "get": 2}

    # Stale negative hint must not trigger a write: a sibling worker has
    # already committed the target. An exact same-content retry is read-only.
    service._known_absent[CASE_ID].add(str(r0["version_id"]))
    counts.update({"source": 0, "put": 0, "get": 0})
    assert service.upload_source_bytes(
        "signed", CASE_ID, str(r0["document_id"]), str(r0["version_id"]), draft, str(r0["sha256"])
    ).source.readback == "verified"
    assert counts["put"] == 0 and counts["get"] == 1

    # Case 2: Concurrent upload raises PrivateStorageExists; matching bytes pass via fallback read().
    counts.update({"source": 0, "put": 0, "get": 0})
    r1 = rows[1]
    simulate_exists["payload"] = inv
    receipt1 = service.upload_source_bytes(
        "signed", CASE_ID, str(r1["document_id"]), str(r1["version_id"]), inv, str(r1["sha256"]), str(r1["media_type"])
    )
    assert receipt1.source.readback == "verified"
    assert counts["put"] == 1 and counts["get"] == 2

    # Case 3: Concurrent upload raises PrivateStorageExists with differing bytes; fails closed.
    counts.update({"source": 0, "put": 0, "get": 0})
    r2 = rows[2]
    simulate_exists["payload"] = b"different-concurrent-bytes"
    with pytest.raises(AccessRejected) as mismatch:
        service.upload_source_bytes(
            "signed", CASE_ID, str(r2["document_id"]), str(r2["version_id"]), pdf, str(r2["sha256"]), str(r2["media_type"])
        )
    assert mismatch.value.code == AccessFailure.SERVICE_UNAVAILABLE
    assert counts["put"] == 1 and counts["get"] == 2


@pytest.mark.parametrize("change", ["absent", "digest", "actor_visibility"])
def test_warm_page_counts_cannot_confirm_current_sibling_readback(
    monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    files = [("draft", "d.docx", _make_docx(["draft"])),
             ("inventory", "i.txt", b"Piece 1 synthetic"), ("exhibit", "p.pdf", _make_pdf(1))]
    hidden: set[tuple[str, str]] = set()
    seen: set[tuple[str, str]] = set()

    def visible(bearer: str, version: str) -> bool:
        seen.add((bearer, version))
        return (bearer, version) not in hidden

    client, rows, storage, _ = _in_memory_intake(monkeypatch, files, can_read=visible)
    endpoint = f"/v2/workspace/intake/matters/{CASE_ID}"
    auth = {"Authorization": "Bearer synthetic"}
    response = client.post(endpoint + "/manifests", headers=auth, json={
        "request_id": str(uuid4()), "checks": _checks(client, files),
        "files": [_meta(*item) for item in files],
    })
    assert response.status_code == 200 and not response.json()["readback_complete"]

    def upload(i: int, actor: str) -> dict:
        item, row = files[i], rows[i]
        res = client.post(f"{endpoint}/sources/{row['document_id']}/{row['version_id']}/bytes",
                          content=item[2], headers={"Authorization": "Bearer " + actor,
                          "Content-Type": str(row["media_type"]), "X-CaseProof-SHA256": str(row["sha256"])})
        assert res.status_code == 200
        return res.json()

    upload(0, "synthetic")
    upload(1, "synthetic")
    sibling = str(rows[0]["version_id"])
    if change == "absent":
        del storage[sibling]
    elif change == "digest":
        # Equal length; a length-only terminal check would miss this.
        storage[sibling] = bytes([storage[sibling][0] ^ 1]) + storage[sibling][1:]
    else:
        hidden.add(("second-reviewer", sibling))
    last = upload(2, "second-reviewer")
    assert ("second-reviewer", sibling) in seen
    assert last["source"]["readback"] == "verified" and last["readback_complete"] is False
    current = client.get(endpoint, headers={"Authorization": "Bearer second-reviewer"})
    # The canonical GET likewise refuses to declare a complete bundle. Depending
    # on the reason it can also fail closed with a service-integrity rejection.
    if current.status_code == 200:
        assert current.json()["readback_complete"] is False
    else:
        assert change == "digest" and current.status_code == 503
    storage[sibling] = files[0][2]
    hidden.clear()
    recovered = upload(2, "second-reviewer")
    assert recovered["source"]["readback"] == "verified" and recovered["readback_complete"] is True

@pytest.mark.parametrize(("pages", "proof_mode", "expected"), [
    ((2, 2), "none", 409), ((2, 2), "portable", 422),
    ((1, 2), "portable", 200), ((1, 2), "cross-case", 422),
])
def test_two_cold_workers_bound_the_whole_immutable_manifest(monkeypatch, pages, proof_mode, expected):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    import apps.api.workspace_intake as module

    # Small test policy: 3 total; 2+2 cannot fit, 1+2 is the exact boundary.
    monkeypatch.setattr(module, "MAX_TOTAL_DOSSIER_PAGES", 3)
    files = [("draft", "d.docx", _make_docx(["draft"])), ("inventory", "i.txt", b"Piece 1 synthetic"),
             ("exhibit", "a.pdf", _make_pdf(pages[0], "A")), ("exhibit", "b.pdf", _make_pdf(pages[1], "B"))]
    api, rows, storage, calls = _in_memory_intake(monkeypatch, files)
    setup = api.app.state.intake_fixture
    # Share only the backing storage/registry, never the workers' caches/locks.
    workers = [WorkspaceIntake(setup.client, setup.store) for _ in range(2)]
    checks = _checks(api, files)
    from apps.api.workspace_intake import ManifestReservationCommand
    # Issue via the actual signed registration contract; a valid former
    # capacity limit is intentionally tightened after minting in the over-cap case.
    monkeypatch.setattr(module, "MAX_TOTAL_DOSSIER_PAGES", 4)
    cmd = ManifestReservationCommand(request_id=str(uuid4()), files=[_meta(*f) for f in files], checks=checks)
    portable = None if proof_mode == "none" else setup.register_manifest("signed", CASE_ID, cmd).capacity_proof
    if proof_mode == "cross-case":
        # Obtain a valid token with another exact signed session.
        portable = setup.register_manifest("different-session", CASE_ID, cmd).capacity_proof
    monkeypatch.setattr(module, "MAX_TOTAL_DOSSIER_PAGES", 3)

    # Deterministically synchronize at admission after both workers have read
    # the other target as absent, as can happen with legacy metadata-only RPCs.
    fence = Barrier(2, timeout=15)
    original = WorkspaceIntake._verify_capacity
    def together(self, *args):
        fence.wait()
        return original(self, *args)
    monkeypatch.setattr(WorkspaceIntake, "_verify_capacity", together)
    def submit(i):
        src, row = files[i + 2], rows[i + 2]
        try:
            receipt = workers[i].upload_source_bytes("signed", CASE_ID, row["document_id"], row["version_id"],
                                                      src[2], row["sha256"], row["media_type"], portable)
        except HTTPException as error:
            return error.status_code
        return 200 if receipt.source.readback == "verified" else 503
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(submit, [0, 1])) == [expected, expected]
    assert calls["put"] == len(storage) == (2 if expected == 200 else 0)

def test_transient_read_failure_never_seeds_absence_or_justifies_put(monkeypatch):
    from apps.api.signed_supabase_originals import PrivateStorageFailure

    files = [("draft", "d.docx", _make_docx(["draft"])),
             ("inventory", "i.txt", b"Piece 1 synthetic"), ("exhibit", "a.pdf", _make_pdf(1))]
    api, rows, _, calls = _in_memory_intake(monkeypatch, files)
    svc = api.app.state.intake_fixture
    checks = _checks(api, files)
    svc.client.library.read.side_effect = PrivateStorageFailure("synthetic transport outage")
    cmd = ManifestReservationCommand(request_id=str(uuid4()), files=[_meta(*f) for f in files], checks=checks)
    assert not svc.register_manifest("signed", CASE_ID, cmd).readback_complete
    assert not svc._known_absent.get(CASE_ID)
    row = rows[2]
    with pytest.raises(AccessRejected):
        svc.upload_source_bytes("signed", CASE_ID, row["document_id"], row["version_id"],
                                files[2][2], row["sha256"], row["media_type"])
    assert calls["put"] == 0

@pytest.mark.parametrize(("mutation", "code"), [
    ("actor", 422), ("tenant", 422), ("case", 422), ("expired", 409), ("filename", 422),
    ("document_id", 422), ("version_id", 422), ("role", 422), ("sha256", 422),
    ("byte_length", 422), ("absent-source", 422), ("duplicate-source", 422),
    ("client-count", 422), ("missing-count", 422), ("duplicate-count", 422),
    ("target-count", 422), ("malformed", 422),
])
def test_capacity_stamp_binds_session_scope_lifetime_and_real_pdf_count(monkeypatch, mutation, code):
    import apps.api.workspace_intake as module
    from apps.api.workspace_intake import ManifestReservationCommand
    files = [("draft", "d.docx", _make_docx(["draft"])), ("inventory", "i.txt", b"Piece 1 synthetic"),
             ("exhibit", "a.pdf", _make_pdf(1, "A")), ("exhibit", "b.pdf", _make_pdf(2, "B"))]
    api, rows, _, calls = _in_memory_intake(monkeypatch, files)
    setup = api.app.state.intake_fixture
    cmd = ManifestReservationCommand(request_id=str(uuid4()), files=[_meta(*f) for f in files], checks=_checks(api, files))
    stamp = setup.register_manifest("signed", CASE_ID, cmd).capacity_proof
    assert stamp is not None
    cold = WorkspaceIntake(setup.client, setup.store)
    source = rows[2]
    metadata = [dict(r) for r in rows]
    bearer, tenant, case = "signed", ORG_ID, CASE_ID
    expires, counts, mac = stamp.split(":")
    if mutation == "actor":
        bearer = "another"
    elif mutation == "tenant":
        tenant = str(uuid4())
    elif mutation == "case":
        case = str(uuid4())
    elif mutation == "expired":
        monkeypatch.setattr(module.time, "time", lambda: int(expires))
    elif mutation in ("client-count", "missing-count", "duplicate-count"):
        changed = {"client-count": "2,2", "missing-count": "1", "duplicate-count": counts + ",1"}[mutation]
        stamp = f"{expires}:{changed}:{mac}"
    elif mutation == "malformed":
        stamp = "invalid"
    elif mutation == "absent-source":
        metadata.pop(0)
    elif mutation == "duplicate-source":
        metadata.append(dict(source))
    elif mutation in ("filename", "document_id", "version_id", "role", "sha256", "byte_length"):
        metadata[0][mutation] = {"filename": "different", "document_id": str(uuid4()), "version_id": str(uuid4()),
                                "role": "inventory", "sha256": "a" * 64, "byte_length": 11}[mutation]
    with pytest.raises(HTTPException) as reject:
        cold._verify_capacity(bearer, case, tenant, metadata, source["version_id"],
                              2 if mutation == "target-count" else 1, stamp)
    assert reject.value.status_code == code
    assert calls["put"] == 0

@pytest.mark.parametrize("mode,status,retry", [
    ("typed", 503, True), ("exhausted", 503, False), ("unobserved", 503, False), ("invalid", 503, False), ("changed", 409, False),
])
def test_final_get_distinguishes_typed_temporary_read_from_unobserved_or_changed(monkeypatch, mode, status, retry):
    from apps.api.signed_bundle_read import (
        BundleReadAdmissionExpired,
        BundleReadInvalid,
        BundleReadRetryable,
        BundleReadTransientExhausted,
    )

    files = [("draft", "d.docx", b"a"), ("inventory", "i.txt", b"b"), ("exhibit", "e.pdf", b"c")]
    http, _rows, _storage, counts = _in_memory_intake(monkeypatch, files)
    service = http.app.state.intake_fixture
    exc = {"unobserved": BundleReadAdmissionExpired, "invalid": BundleReadInvalid,
           "exhausted": BundleReadTransientExhausted}.get(mode, BundleReadRetryable)
    service.store.sources = Mock(side_effect=exc())
    if mode == "changed":
        service.store.rpc.side_effect = [{"bundle_signature": "a" * 64}, {"bundle_signature": "b" * 64}]
    response = http.get(f"/v2/workspace/intake/matters/{CASE_ID}", headers={"Authorization": "Bearer synthetic"})
    assert response.status_code == status
    assert (response.headers.get("X-CaseProof-Readback") == "temporary") is retry
    assert counts == {"put": 0, "read": 0}  # Neither partial-source fanout nor a mutation on this path.
    assert "sources" not in response.json()
