"""Tests for BE-01: progressive inventory confirmation default vs strict firm policy
in FastAPI (apps/api/dossier_journey.py).
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from typing import Any
from unittest.mock import Mock, patch

import pytest
from docx import Document
from docx.oxml import OxmlElement
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from apps.api.dossier_journey import DossierStore, VerificationOptions, create_dossier_router


def _minimal_docx(paragraph: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{paragraph}</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
    return buf.getvalue()


class _FakeStore(DossierStore):
    def __init__(self, *, confirmed: bool) -> None:
        self._confirmed = confirmed
        self._draft = _minimal_docx("Voir Pièce 1, p. 2 pour le contrat.")
        self._inventory = b"Piece 1 - Contrat signe"
        self.client = None  # type: ignore[assignment]
        self.rights_gate = None
        self.receipt_key = b"test-hmac-key-32-bytes-minimum!!"

    def rpc(self, bearer: str, case: str, action: str, payload: dict[str, Any] | None = None) -> Any:
        if action == "context":
            return {
                "case_id": case,
                "bundle_signature": "b" * 64,
                "confirmation": (
                    {
                        "request_id": "conf-req-1",
                        "reviewer_id": "rev-1",
                        "timestamp": "2026-11-24T00:00:00Z",
                        "payload": {
                            "entries": [
                                {
                                    "label": "piece",
                                    "number": "1",
                                    "source_version_id": None,
                                    "pages": [],
                                }
                            ],
                            "inventory_complete": True,
                            "exceptions": [],
                        },
                    }
                    if self._confirmed
                    else None
                ),
                "reviews": [],
            }
        if action == "snapshot":
            return {"ok": True}
        raise AssertionError(f"Unexpected rpc action: {action}")

    def sources(self, bearer: str, case: str, *, inspect_pdf: bool = True) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        draft_sha = hashlib.sha256(self._draft).hexdigest()
        inv_sha = hashlib.sha256(self._inventory).hexdigest()
        return (
            [
                {
                    "role": "draft",
                    "document_id": "doc-draft",
                    "version_id": "brief-1",
                    "filename": "conclusions.docx",
                    "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "sha256": draft_sha,
                    "byte_length": len(self._draft),
                },
                {
                    "role": "inventory",
                    "document_id": "doc-inv",
                    "version_id": "inv-1",
                    "filename": "bordereau.txt",
                    "media_type": "text/plain",
                    "sha256": inv_sha,
                    "byte_length": len(self._inventory),
                },
            ],
            {"brief-1": self._draft, "inv-1": self._inventory},
        )


def test_signed_snapshot_surfaces_group_without_promoting_members_to_findings() -> None:
    store = _FakeStore(confirmed=False)
    store._draft = _minimal_docx("Voir Pi\u00e8ces 1 \u00e0 3, 8 et 9.")
    result, _ = store.load("tok", "case-1", "brief-1")

    assert len(result["findings"]) == 1
    assert result["findings"][0]["identity"] == "not_assessed"
    scope = result["coverage"]["exhibit_reconciliation"]
    assert scope["detected_labels"] == 1
    assert scope["grouped_citations"] == {
        "count": 1,
        "previews": [{"part": "word/document.xml", "start": 5, "text": "Pi\u00e8ces 1 \u00e0 3, 8 et 9",
                      "clipped": False}],
    }
    assert scope["rows"] == []


def test_verification_options_defaults_to_progressive_mode() -> None:
    opts = VerificationOptions()
    assert opts.require_confirmed_inventory is False

    strict = VerificationOptions(require_confirmed_inventory=True)
    assert strict.require_confirmed_inventory is True

    with pytest.raises(ValidationError):
        VerificationOptions(require_confirmed_inventory="yes")  # type: ignore[arg-type]


def test_progressive_default_runs_immediately_with_inventory_unconfirmed() -> None:
    store = _FakeStore(confirmed=False)
    report, _ = store.load("tok", "case-1", "brief-1", require_confirmed_inventory=False)

    assert report["confirmation_id"] is None
    assert report["coverage"]["inventory_confirmation_mode"] == "progressive_unconfirmed"
    assert len(report["findings"]) == 1
    finding = report["findings"][0]
    assert finding["identity"] == "not_assessed"
    assert finding["identity_reason"] == "INVENTORY_UNCONFIRMED"
    reconciliation = report["coverage"]["exhibit_reconciliation"]
    assert reconciliation["detected_inventory_entries"] == 1
    assert reconciliation["bindings_available"] is False
    assert reconciliation["rows"] == []


def test_strict_mode_fails_closed_when_inventory_unconfirmed() -> None:
    store = _FakeStore(confirmed=False)
    with pytest.raises(HTTPException) as exc_info:
        store.load("tok", "case-1", "brief-1", require_confirmed_inventory=True)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "inventory_confirmation_required"


def test_strict_mode_succeeds_when_inventory_is_confirmed() -> None:
    store = _FakeStore(confirmed=True)
    report, _ = store.load("tok", "case-1", "brief-1", require_confirmed_inventory=True)

    assert report["confirmation_id"] == "conf-req-1"
    assert report["coverage"]["inventory_confirmation_mode"] == "confirmed"
    reconciliation = report["coverage"]["exhibit_reconciliation"]
    assert reconciliation["bindings_available"] is True
    assert reconciliation["rows"] == [
        {"kind": "listed_without_confirmed_upload", "label": "piece", "number": "1"},
    ]


class _SyntheticRecheckStore(_FakeStore):
    """Use real dossier computation and report receipts with an in-memory RPC."""

    def __init__(self, draft: bytes, inventory: bytes) -> None:
        super().__init__(confirmed=False)
        self._draft = draft
        self._inventory = inventory
        self.version = "brief-1"
        self.snapshots: dict[str, str] = {}
        # Stub transport only: the production scope guard must compare real
        # report identities against the active synthetic manifest.
        self.client = Mock(spec=["bundle_manifest"])
        self.client.bundle_manifest.side_effect = self._manifest

    def _manifest(self, bearer: str, case: str) -> dict[str, Any]:
        rows, _ = self.sources(bearer, case, inspect_pdf=False)
        return {"sources": rows}

    def current_draft_version(self, bearer: str, case: str) -> str:
        return self.version

    def sources(
        self, bearer: str, case: str, *, inspect_pdf: bool = True
    ) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        rows, originals = super().sources(bearer, case, inspect_pdf=inspect_pdf)
        rows[0]["version_id"] = self.version
        originals[self.version] = originals.pop("brief-1")
        return rows, originals

    def rpc(self, bearer: str, case: str, action: str, payload: dict[str, Any] | None = None) -> Any:
        if action in {"snapshot", "read", "historical_read"}:
            assert payload is not None
            key = payload["snapshot_hash"]
            if action == "snapshot":
                self.snapshots[key] = payload["serialized"]
                return {"ok": True}
            return {"serialized": self.snapshots[key]}
        return super().rpc(bearer, case, action, payload)


def _water_damage_draft(facts: str, alternative_request: str | None) -> bytes:
    draft = Document()
    draft.add_paragraph(facts)
    # The original contains a material but uncited alternative request.
    if alternative_request is not None:
        draft.add_paragraph(alternative_request)
    draft.add_paragraph()
    # A Word drawing is outside the text flow, including after correction.
    draft.paragraphs[-1].add_run()._r.append(OxmlElement("w:drawing"))
    stream = io.BytesIO()
    draft.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize(
    ("label", "inventory", "facts", "alternative_request"),
    [
        (
            "piece", "Pi\u00e8ce 3 - Rapport sur les infiltrations",
            "Le rapport d\u00e9crit une infiltration localis\u00e9e (pi\u00e8ce {number}).",
            "\u00c0 titre subsidiaire, la demanderesse sollicite une expertise ind\u00e9pendante.",
        ),
        (
            "stuk", "Stuk 3 - Verslag over waterinsijpeling",
            "Het verslag beschrijft plaatselijke waterinsijpeling (stuk {number}).",
            "Subsidiair verzoekt de eiseres om een onafhankelijk deskundigenonderzoek.",
        ),
    ],
    ids=("fr", "nl"),
)
def test_corrected_exhibit_label_does_not_clear_unreviewed_pleading(
    label: str, inventory: str, facts: str, alternative_request: str,
) -> None:
    """Synthetic regression, not live Auth, approval or semantic omission detection."""
    v1 = _water_damage_draft(facts.format(number="03"), alternative_request)
    v2 = _water_damage_draft(facts.format(number="3"), None)
    store = _SyntheticRecheckStore(v1, inventory.encode())
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    client = TestClient(app, headers={"Authorization": "Bearer synthetic-regression"})
    old_url = "/v2/matters/synthetic/briefs/brief-1/dossier"
    old = client.get(old_url).json()
    old_hash = old["snapshot_hash"]
    assert old["coverage"]["word_paragraph_scan"] == {"paragraphs_encountered": 3, "partial": True}
    old_rows = old["coverage"]["exhibit_reconciliation"]["rows"]
    assert old_rows == [{
        "kind": "notation_differs", "label": label, "number": "03",
        "listed_label": label, "listed_number": "3",
    }]
    old_scope_response = client.get(f"{old_url}/claim-candidates", params={"snapshot_hash": old_hash})
    assert old_scope_response.status_code == 200
    assert old_scope_response.headers["cache-control"] == "no-store"
    old_scope = old_scope_response.json()
    assert any(
        link["kind"] == "exhibit" and link["target"] is None
        for row in old_scope["evidence_links"] for link in row["links"]
    )
    manifest = store._manifest("synthetic-regression", "synthetic")
    manifest["sources"][1]["sha256"] = "0" * 64
    with patch.object(store.client, "bundle_manifest", return_value=manifest):
        changed = client.get(f"{old_url}/claim-candidates", params={"snapshot_hash": old_hash})
    assert changed.status_code == 412
    assert "evidence_links" not in changed.json()
    assert any(
        row["preview"] == alternative_request
        for row in old_scope["coverage"]["paragraph_inventory"]["rows"]
    )

    # Simulate the manifest presenting the externally corrected active draft.
    # This is not a test of the separate upload/activation transaction.
    store.version, store._draft = "brief-2", v2
    new_url = "/v2/matters/synthetic/briefs/brief-2/dossier"
    assert client.post(f"{old_url}/recheck").status_code == 409
    assert client.get(f"{old_url}/claim-candidates", params={"snapshot_hash": old_hash}).status_code == 409
    checked = client.post(f"{new_url}/recheck")
    assert checked.status_code == 200
    new = checked.json()
    assert new["snapshot_hash"] != old_hash
    assert new["coverage"]["word_paragraph_scan"] == {"paragraphs_encountered": 2, "partial": True}
    assert new["coverage"]["exhibit_reconciliation"]["rows"] == []
    assert new["coverage"]["exhibit_reconciliation"]["bindings_available"] is False
    assert new["professional_certificate"] is False
    assert new["filing_status"] == "not_assessed"
    scope = client.get(f"{new_url}/claim-candidates", params={"snapshot_hash": new["snapshot_hash"]})
    assert scope.status_code == 200
    new_scope = scope.json()
    assert new_scope["original_sha256"] == hashlib.sha256(v2).hexdigest()
    assert new_scope["coverage"]["claim_semantics_assessed"] is False
    assert new_scope["coverage"]["claim_review_coverage_measured"] is False
    assert new_scope["coverage"]["text_coverage_complete"] is False
    assert "word/document.xml#structured" in new_scope["coverage"]["unscanned_parts"]
    assert all(c["semantic_support"] == "not_assessed" for c in new_scope["candidates"])

    prior = client.get(f"{old_url}/history/{old_hash}")
    assert prior.status_code == 200
    assert prior.json()["mode"] == "historical_read_only"
    assert prior.json()["report"] == old
