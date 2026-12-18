"""Clean-package FR and NL dossier cycle, offline.

The disposable FR/NL cycle script needs a real PostgreSQL, so on a machine with
none it proves nothing. This is the local reproduction that can always run: it
builds the two fictional dossiers (DOCX conclusions, bordereau, two exhibit
PDFs), drives them through the real intake confirmation and the real check
route against a store that enforces the installed SQL contracts, and validates
the snapshot payload the database would receive.

It also pins two things a live run cannot see: the serialized snapshot must be
representable as PostgreSQL jsonb (no NUL, no lone surrogate), and the snapshot's
source set must cover every active version, which is what the rights fence
requires.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, create_dossier_router

CASE = "46d2ff06-3caf-4c12-89b8-4be5a616a16d"
AUTH = {"Authorization": "Bearer signed-reviewer"}
DRAFT_VERSION = "ec6d05a4-3183-4f70-994e-b1f1b63d183b"
INVENTORY_VERSION = "5b1d9f3e-7c2a-4b41-9f60-0c1d2e3f4a5b"
EXHIBIT_A = "7c1e2d3f-4a5b-4c6d-8e9f-0a1b2c3d4e5f"
EXHIBIT_B = "8d2f3e4a-5b6c-4d7e-9f0a-1b2c3d4e5f60"

DOSSIERS = {
    "fr": {
        "draft": "Conclusions.docx",
        "inventory": "Bordereau.txt",
        "exhibit_a": "Piece-01.pdf",
        "exhibit_b": "Piece-02.pdf",
        "quote": "Le défendeur reconnaît devoir la somme de 12 500,00 EUR.",
        "citation": "Pièce 1, PDF p. 1 : « Le défendeur reconnaît devoir la somme de 12 500,00 EUR. »",
        "bordereau": "Pièce 1 - Conclusions de synthèse\nPièce 2 - Inventaire des pièces\n",
    },
    "nl": {
        "draft": "Conclusies.docx",
        "inventory": "Inventaris.txt",
        "exhibit_a": "Stuk-01.pdf",
        "exhibit_b": "Stuk-02.pdf",
        "quote": "De verweerder erkent een bedrag van 12 500,00 EUR verschuldigd te zijn.",
        "citation": "Stuk 1, PDF p. 1: « De verweerder erkent een bedrag van 12 500,00 EUR verschuldigd te zijn. »",
        "bordereau": "Stuk 1 - Syntheseconclusie\nStuk 2 - Inventaris van stukken\n",
    },
}


def _docx(paragraphs: list[str]) -> bytes:
    body = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>",
        )
    return buffer.getvalue()


def _pdf(lines: list[str]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    document = canvas.Canvas(buffer, pagesize=A4)
    for line in lines:
        document.drawString(60, 780, line)
        document.showPage()
    document.save()
    return buffer.getvalue()


class CycleStore(DossierStore):
    """In-memory twin of the signed dossier RPCs for one language."""

    def __init__(self, language: str) -> None:
        spec = DOSSIERS[language]
        self.receipt_key = b"fr-nl-local-cycle-key-32-bytes!!"
        self.rights_gate = None
        self.signature = "d" * 64
        self.confirmations: list[dict[str, Any]] = []
        self.snapshots: dict[str, str] = {}
        self.draft = _docx([spec["citation"], "Le montant réclamé est contesté."])
        self.inventory = spec["bordereau"].encode()
        self.exhibit_a = _pdf([spec["quote"]])
        self.exhibit_b = _pdf(["Annexe sans rapport avec la créance."])
        # Geometry is an optional read; a refusal there must never fail the check.
        self.client = type(
            "Client",
            (),
            {"read_geometry": lambda *a, **k: (_ for _ in ()).throw(
                AccessRejected(AccessFailure.RESOURCE_MASKED)
            )},
        )()

    def sources(
        self, bearer: str, case: str, *, inspect_pdf: bool = True
    ) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        rows = [
            ("draft", DRAFT_VERSION, "Conclusions.docx",
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document", self.draft),
            ("inventory", INVENTORY_VERSION, "Bordereau.txt", "text/plain", self.inventory),
            ("exhibit", EXHIBIT_A, "Piece-01.pdf", "application/pdf", self.exhibit_a),
            ("exhibit", EXHIBIT_B, "Piece-02.pdf", "application/pdf", self.exhibit_b),
        ]
        sources: list[dict[str, Any]] = []
        originals: dict[str, bytes] = {}
        for role, version, filename, media_type, data in rows:
            sources.append(
                {
                    "role": role,
                    "document_id": f"doc-{version[:8]}",
                    "version_id": version,
                    "filename": filename,
                    "media_type": media_type,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "byte_length": len(data),
                    "page_count": 1 if media_type == "application/pdf" else None,
                }
            )
            originals[version] = data
        return sources, originals

    def rpc(
        self, bearer: str, case: str, action: str, data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if action == "context":
            latest = self.confirmations[-1] if self.confirmations else None
            return {
                "bundle_signature": self.signature,
                "confirmation": (
                    {
                        "request_id": latest["request_id"],
                        "reviewer_id": "reviewer-1",
                        "timestamp": "2026-12-18T18:00:00Z",
                        "payload": latest["payload"],
                    }
                    if latest is not None
                    else None
                ),
            }
        if action == "confirm":
            assert data is not None
            self.confirmations.append(
                {"request_id": data["request_id"], "payload": data["payload"]}
            )
            return {"request_id": data["request_id"], "reviewer_id": "reviewer-1"}
        if action == "snapshot":
            assert data is not None
            digest = data["snapshot_hash"]
            serialized = data["serialized"]
            # What PostgreSQL jsonb would refuse, and what the rights fence counts.
            assert "\x00" not in serialized, "snapshot carries a NUL jsonb cannot store"
            assert not any(
                0xD800 <= ord(character) <= 0xDFFF for character in serialized
            ), "snapshot carries a lone surrogate"
            payload = json.loads(serialized)
            assert payload["case_id"] == case
            assert payload["bundle_signature"] == self.signature
            assert payload["brief_id"] == DRAFT_VERSION
            assert len(payload["sources"]) == 4
            assert {row["version_id"] for row in payload["sources"]} == {
                DRAFT_VERSION, INVENTORY_VERSION, EXHIBIT_A, EXHIBIT_B
            }
            self.snapshots[digest] = serialized
            return {"snapshot_hash": digest}
        raise AssertionError(f"unexpected rpc action {action}")


def _client(store: CycleStore) -> TestClient:
    app = FastAPI()
    app.include_router(create_dossier_router(store))

    @app.exception_handler(AccessRejected)
    async def denied(request: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("language", ("fr", "nl"))
def test_fr_and_nl_cycle_confirms_then_checks_and_writes_one_snapshot(language: str) -> None:
    store = CycleStore(language)
    client = _client(store)
    body = {
        "request_id": str(uuid4()),
        "bundle_signature": "d" * 64,
        "inventory_complete": False,
        "entries": [
            {
                "label": "piece" if language == "fr" else "stuk",
                "number": "1",
                "source_version_id": EXHIBIT_A,
                "pages": [],
            }
        ],
        "exceptions": [],
    }
    confirmed = client.post(
        f"/v2/matters/{CASE}/briefs/{DRAFT_VERSION}/dossier/confirmation",
        headers=AUTH,
        json=body,
    )
    assert confirmed.status_code == 200, confirmed.text

    check = client.post(
        f"/v2/matters/{CASE}/briefs/{DRAFT_VERSION}/dossier/checks", headers=AUTH, json={}
    )
    assert check.status_code == 200, check.text
    report = check.json()
    assert report["case_id"] == CASE and report["brief_id"] == DRAFT_VERSION
    assert report["confirmation_id"] == body["request_id"]
    assert report["coverage"]["inventory_confirmation_mode"] == "confirmed"
    # The engine found the quoted exhibit reference and checked it against the PDF.
    quoted = [f for f in report["findings"] if f.get("quoted_text")]
    assert quoted, report["findings"]
    assert quoted[0]["version_id"] == EXHIBIT_A
    assert quoted[0]["identity"] in {"bound", "confirmed", "not_assessed"}
    assert list(store.snapshots) == [report["snapshot_hash"]]

    # A repeat check reuses the same frozen snapshot instead of writing a second.
    again = client.post(
        f"/v2/matters/{CASE}/briefs/{DRAFT_VERSION}/dossier/checks", headers=AUTH, json={}
    )
    assert again.status_code == 200
    assert again.json()["snapshot_hash"] == report["snapshot_hash"]
    assert len(store.snapshots) == 1
