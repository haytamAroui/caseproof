"""Comprehensive tests for PR #290 cross-exhibit chronological reconciliation."""
from __future__ import annotations

import hashlib
import io
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from application.litigation.cross_exhibit_reconciliation import (
    CROSS_EXHIBIT_RULES,
    CROSS_EXHIBIT_SCHEMA,
    AuthorizedExhibitPage,
    build_cross_exhibit_reconciliation,
)
from apps.api.dossier_journey import DossierStore, create_dossier_router
from tests.test_f6_reviewed_exports import header, sha


def _real_docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _page(label: str, ver: str, text: str, *, page: int = 1, origin: str = "pdf_text_layer") -> AuthorizedExhibitPage:
    return AuthorizedExhibitPage(
        exhibit_label=label,
        source_id=f"doc-{ver}",
        version_id=ver,
        source_sha256=hashlib.sha256(f"{ver}:{page}:{text}".encode()).hexdigest(),
        pdf_page=page,
        text=text,
        text_origin=origin,  # type: ignore[arg-type]
    )


def _pdf_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    canvas = Canvas(buf)
    canvas.drawString(48, 760, text)
    canvas.showPage()
    canvas.save()
    return buf.getvalue()


def test_fr_three_exhibit_payment_reversal_chain() -> None:
    pages = [
        _page("Pièce 4", "v4", "Facture n° F-2025-104 émise le 01/03/2025 par Alpha SA pour 25.000,00 EUR, à payer."),
        _page("Pièce 7", "v7", "Virement bancaire de 25.000,00 EUR reçu le 05/03/2025, réf. F-2025-104, Alpha SA."),
        _page(
            "Pièce 12",
            "v12",
            "Avis bancaire du 10/03/2025 : virement de 25.000,00 EUR contrepassé (provision insuffisante), réf. F-2025-104, Alpha SA.",
            origin="reliable_ocr_scan",
        ),
    ]
    res = build_cross_exhibit_reconciliation(
        pages,
        findings=[{"reference_id": "ref-0001", "version_id": "v4", "pdf_page": 1}],
    )
    assert res["schema"] == CROSS_EXHIBIT_SCHEMA
    assert res["rules"] == CROSS_EXHIBIT_RULES
    assert res["contradictory_clusters"] == 1
    assert res["warning_clusters"] == 0
    assert res["corroborated_clusters"] == 0
    cluster = res["clusters"][0]
    assert cluster["resolution"] == "contradictory_evidence"
    assert cluster["human_review_required"] is True
    assert cluster["chronology_status"] == "dated_sequence"
    assert "payment_reversed" in cluster["reason_codes"]
    assert cluster["matched_amounts"] == [{"value": "25000.00", "currency": "EUR"}]
    assert cluster["matched_transaction_ids"] == ["F-2025-104"]
    assert cluster["linked_finding_ids"] == ["ref-0001"]
    assert [e["exhibit_label"] for e in cluster["events"]] == ["Pièce 4", "Pièce 7", "Pièce 12"]
    assert [e["event_date"] for e in cluster["events"]] == ["2025-03-01", "2025-03-05", "2025-03-10"]
    assert cluster["events"][2]["text_origin"] == "reliable_ocr_scan"


def test_nl_three_exhibit_payment_reversal_chain_and_ogm() -> None:
    pages = [
        _page("Stuk 4", "v4", "Factuur uitgereikt op 1 maart 2025 voor 25.000,00 EUR met mededeling +++123/4567/89012+++."),
        _page("Stuk 7", "v7", "Overschrijving ontvangen op 5 maart 2025 van 25.000,00 EUR +++123/4567/89012+++."),
        _page("Stuk 12", "v12", "Bankbericht van 10 maart 2025: betaling teruggeboekt wegens onvoldoende dekking +++123/4567/89012+++."),
    ]
    res = build_cross_exhibit_reconciliation(pages)
    assert res["contradictory_clusters"] == 1
    cluster = res["clusters"][0]
    assert cluster["matched_transaction_ids"] == ["OGM:123456789012"]
    assert [e["exhibit_label"] for e in cluster["events"]] == ["Stuk 4", "Stuk 7", "Stuk 12"]
    assert cluster["human_review_required"] is True


def test_corroborated_payment_keeps_human_review_required() -> None:
    pages = [
        _page("Pièce 1", "v1", "Facture n° F-2025-009 émise le 02/02/2025, 10.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Paiement reçu le 09/02/2025 de 10.000,00 EUR pour facture F-2025-009."),
    ]
    res = build_cross_exhibit_reconciliation(pages)
    assert res["corroborated_clusters"] == 1
    assert res["contradictory_clusters"] == 0
    cluster = res["clusters"][0]
    assert cluster["resolution"] == "corroborated_across_exhibits"
    assert cluster["human_review_required"] is True


def test_negative_counterexamples_do_not_falsely_confirm_or_cross_link() -> None:
    # Negated payment & future payment never become corroborated confirmations.
    negated = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-10 émise le 01/03/2025, 5.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Aucun paiement reçu pour facture F-10, 5.000,00 EUR."),
    ])
    assert negated["corroborated_clusters"] == 0
    assert negated["contradictory_clusters"] == 1
    assert "payment_denied" in negated["clusters"][0]["reason_codes"]

    future = build_cross_exhibit_reconciliation([
        _page("Stuk 1", "v1", "Factuur nr. F-11 uitgereikt op 01/03/2025, 5.000,00 EUR, te betalen."),
        _page("Stuk 2", "v2", "De betaling zal binnenkort worden uitgevoerd voor factuur F-11, 5.000,00 EUR."),
    ])
    assert future["corroborated_clusters"] == 0
    assert future["clusters"] == []

    # Disjoint IDs, parties, or currencies never link together.
    disjoint_ids = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-100 émise le 01/03/2025, 5.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Virement reçu le 05/03/2025, 5.000,00 EUR, facture n° F-200."),
    ])
    assert disjoint_ids["clusters"] == []

    disjoint_parties = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture émise par Alpha SA le 01/03/2025, 5.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Virement reçu par Gamma NV le 05/03/2025, 5.000,00 EUR."),
    ])
    assert disjoint_parties["clusters"] == []

    disjoint_currencies = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-300 émise le 01/03/2025, 5.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Paiement reçu le 05/03/2025, 5.000,00 USD, réf. F-300."),
    ])
    assert disjoint_currencies["clusters"] == []

    # Non-contested / non-rejected scrub prevents false contradiction.
    non_contested = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-400 émise le 01/03/2025, 4.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Paiement reçu le 05/03/2025 de 4.000,00 EUR, non contesté, réf. F-400."),
    ])
    assert non_contested["contradictory_clusters"] == 0
    assert non_contested["corroborated_clusters"] == 1


def test_amount_conflict_partial_payment_and_chronology_conflicts() -> None:
    amount_conflict = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-500 émise le 01/03/2025, 25.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Paiement reçu le 05/03/2025 de 18.000,00 EUR, réf. F-500."),
    ])
    assert amount_conflict["contradictory_clusters"] == 1
    assert "amount_conflict" in amount_conflict["clusters"][0]["reason_codes"]

    partial_only = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-501 émise le 01/03/2025, 25.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Acompte versé et reçu le 05/03/2025 de 10.000,00 EUR, réf. F-501."),
    ])
    assert partial_only["warning_clusters"] == 1
    assert "partial_payment_only" in partial_only["clusters"][0]["reason_codes"]

    partial_and_full = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-502 émise le 01/03/2025, 25.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Paiement partiel reçu le 04/03/2025 de 10.000,00 EUR, réf. F-502."),
        _page("Pièce 3", "v3", "Virement reçu le 06/03/2025 de 25.000,00 EUR, réf. F-502."),
    ])
    assert partial_and_full["contradictory_clusters"] == 1
    assert "partial_vs_full_payment" in partial_and_full["clusters"][0]["reason_codes"]

    reversed_after_paid = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Virement contrepassé le 02/03/2025 de 25.000,00 EUR, réf. F-503."),
        _page("Pièce 2", "v2", "Virement reçu le 08/03/2025 de 25.000,00 EUR, réf. F-503."),
    ])
    assert reversed_after_paid["contradictory_clusters"] == 1
    assert "payment_reversed" in reversed_after_paid["clusters"][0]["reason_codes"]

    chrono_conflict = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Facture n° F-504 émise le 15/03/2025, 9.000,00 EUR, à payer."),
        _page("Pièce 2", "v2", "Virement reçu le 02/03/2025 de 9.000,00 EUR, réf. F-504."),
    ])
    assert chrono_conflict["contradictory_clusters"] == 1
    assert "chronology_conflict" in chrono_conflict["clusters"][0]["reason_codes"]


def test_expert_and_contract_chains_fr_and_nl() -> None:
    expert_contra = build_cross_exhibit_reconciliation([
        _page("Pièce 3", "v3", "Rapport préliminaire d'expertise dossier n° EXP-2025-12 du 01/02/2025 : essais complémentaires requis."),
        _page("Pièce 9", "v9", "Rapport définitif d'expertise dossier n° EXP-2025-12 du 01/04/2025 : aucune responsabilité ne peut être établie."),
    ])
    assert expert_contra["contradictory_clusters"] == 1
    assert "expert_contradicted" in expert_contra["clusters"][0]["reason_codes"]

    expert_nl_ok = build_cross_exhibit_reconciliation([
        _page("Stuk 3", "v3", "Voorlopig deskundigenverslag dossier nr. EXP-2025-14 van 1 februari 2025: bijkomend onderzoek nodig."),
        _page("Stuk 9", "v9", "Definitief verslag dossier nr. EXP-2025-14 van 1 april 2025: de fout wordt definitief vastgesteld."),
    ])
    assert expert_nl_ok["corroborated_clusters"] == 1

    contract_res = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Contrat n° C-2025-77 envoyé pour signature le 01/01/2025."),
        _page("Pièce 2", "v2", "Contrat n° C-2025-77 signé sous réserve de validation le 05/01/2025."),
    ])
    assert contract_res["warning_clusters"] == 1
    assert "contract_reservation_present" in contract_res["clusters"][0]["reason_codes"]

    contract_nl_disputed = build_cross_exhibit_reconciliation([
        _page("Stuk 1", "v1", "Overeenkomst nr. C-2025-88 ondertekend op 05/01/2025."),
        _page("Stuk 5", "v5", "Overeenkomst nr. C-2025-88 werd ontbonden op 20/02/2025."),
    ])
    assert contract_nl_disputed["contradictory_clusters"] == 1
    assert "contract_disputed" in contract_nl_disputed["clusters"][0]["reason_codes"]


class _ThreePdfStore(DossierStore):
    def __init__(self) -> None:
        self.receipt_key = b"synthetic-cross-exhibit-key"
        self.brief = str(uuid4())
        self.case = str(uuid4())
        self.v4 = str(uuid4())
        self.v7 = str(uuid4())
        self.v12 = str(uuid4())
        self.p4 = _pdf_bytes("Facture no F-2025-104 emise le 01/03/2025 pour 25.000,00 EUR, a payer.")
        self.p7 = _pdf_bytes("Virement recu le 05/03/2025 de 25.000,00 EUR ref F-2025-104.")
        self.p12 = _pdf_bytes("Virement contrepassé le 10/03/2025 de 25.000,00 EUR ref F-2025-104.")
        self.draft = _real_docx("La facture a ete payee. Voir Pièce 4, PDF p. 1.")
        self.snapshots: dict[str, str] = {}
        self.saved_releases: dict[str, tuple[dict[str, object], dict[str, bytes]]] = {}
        self.client = SimpleNamespace(
            read_geometry=lambda *a: (SimpleNamespace(original_sha256="0" * 64), {})
        )
        self.visual = SimpleNamespace(
            inspect=lambda *a, **kw: {
                "regions": [],
                "layer_text": "Facture no F-2025-104 emise le 01/03/2025 pour 25.000,00 EUR, a payer.",
            }
        )

    def release_actor(self, bearer: str) -> dict[str, str]:
        return {"actor_id": str(uuid4()), "actor_label": "rev@example.test", "actor_label_type": "confirmed_email"}

    def current_draft_version(self, bearer: str, case: str) -> str:
        return self.brief

    def rpc(self, bearer: str, case: str, action: str, data: dict[str, object] | None = None) -> dict[str, object]:
        if action == "snapshot":
            assert data is not None
            self.snapshots[str(data["snapshot_hash"])] = str(data["serialized"])
            return {}
        if action in ("read", "historical_read"):
            assert data is not None
            return {"serialized": self.snapshots[str(data["snapshot_hash"])]}
        if action == "decisions":
            return {"decisions": [
                {
                    "reference_id": "ref-0000",
                    "decision": "CONFIRMED_QUALIFIED",
                    "rationale": "Reviewed contradiction across 3 exhibits",
                    "reviewer_id": str(uuid4()),
                    "request_id": str(uuid4()),
                    "timestamp": "2026-12-22T12:00:00+00:00",
                }
            ]}
        if action == "release_save":
            assert data is not None
            self.saved_releases[str(data["release_id"])] = (
                dict(data["manifest"]),  # type: ignore[arg-type]
                dict(data["artifacts"]),  # type: ignore[arg-type]
            )
            return {}
        return {
            "bundle_signature": "d" * 64,
            "confirmation": {
                "request_id": "conf-1",
                "payload": {
                    "inventory_complete": True,
                    "entries": [
                        {"label": "piece", "number": "4", "source_version_id": self.v4, "pages": []},
                        {"label": "piece", "number": "7", "source_version_id": self.v7, "pages": []},
                        {"label": "piece", "number": "12", "source_version_id": self.v12, "pages": []},
                    ],
                },
            },
        }

    def sources(self, bearer: str, case: str, *, inspect_pdf: bool = True) -> tuple[list[dict[str, object]], dict[str, bytes]]:
        inv = b"Piece 4\nPiece 7\nPiece 12"
        return (
            [
                {"role": "draft", "version_id": self.brief, "sha256": sha(self.draft)},
                {"role": "inventory", "version_id": "inv-1", "sha256": sha(inv)},
                {"role": "exhibit", "version_id": self.v4, "document_id": "d4", "filename": "piece4.pdf", "sha256": sha(self.p4), "page_count": 1, "image_only": False},
                {"role": "exhibit", "version_id": self.v7, "document_id": "d7", "filename": "piece7.pdf", "sha256": sha(self.p7), "page_count": 1, "image_only": False},
                {"role": "exhibit", "version_id": self.v12, "document_id": "d12", "filename": "piece12.pdf", "sha256": sha(self.p12), "page_count": 1, "image_only": False},
            ],
            {self.brief: self.draft, "inv-1": inv, self.v4: self.p4, self.v7: self.p7, self.v12: self.p12},
        )


def test_dossier_route_discovers_uncited_exhibits_and_exports_cross_reconciliation() -> None:
    store = _ThreePdfStore()
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    api = TestClient(app)

    # Draft only cites Pièce 4, yet route reconciles Pièce 4 + uncited Pièce 7 + uncited Pièce 12.
    resp = api.get(f"/v2/matters/{store.case}/briefs/{store.brief}/dossier", headers=header())
    assert resp.status_code == 200
    report = resp.json()
    cross = report["cross_exhibit_reconciliation"]
    assert cross["sources_scanned"] == 3
    assert cross["contradictory_clusters"] == 1
    assert [e["exhibit_label"] for e in cross["clusters"][0]["events"]] == ["Pièce 4", "Pièce 7", "Pièce 12"]
    assert report["findings"][0]["support"] == "not_assessed"
    snap = report["snapshot_hash"]

    # Historical reopen preserves exact cross_exhibit_reconciliation.
    hist = api.get(f"/v2/matters/{store.case}/briefs/{store.brief}/dossier/history/{snap}", headers=header())
    assert hist.status_code == 200
    assert hist.json()["report"]["cross_exhibit_reconciliation"] == cross

    # Replacing Pièce 12 invalidates old snapshot (409) and updates cross-exhibit result.
    store.p12 = _pdf_bytes("Annexe neutre sans paiement.")
    assert api.get(f"/v2/matters/{store.case}/briefs/{store.brief}/dossier?snapshot_hash={snap}", headers=header()).status_code == 409
    updated = api.get(f"/v2/matters/{store.case}/briefs/{store.brief}/dossier", headers=header()).json()
    assert updated["cross_exhibit_reconciliation"]["contradictory_clusters"] == 0
    assert updated["cross_exhibit_reconciliation"]["corroborated_clusters"] == 1

    # Exported Markdown/DOCX/JSON contain the cross-exhibit section when clusters exist.
    from application.litigation.report_projection import render_dossier_export
    from infrastructure.parsers.dossier_docx_export import annotated_docx

    export_report = {
        **report,
        "human_decisions": [
            {
                "reference_id": "ref-0000",
                "decision": "CONFIRMED_QUALIFIED",
                "rationale": "Reviewed contradiction across 3 exhibits",
                "reviewer_id": str(uuid4()),
                "request_id": str(uuid4()),
                "timestamp": "2026-12-22T12:00:00+00:00",
            }
        ],
    }
    md = render_dossier_export(export_report, format="markdown")
    assert "Cross-exhibit reconciliation (advisory only)" in md
    assert "F-2025-104" in md
    docx_bytes = annotated_docx(store.draft, export_report)
    assert any("Cross-exhibit reconciliation (advisory only)" in p.text for p in Document(io.BytesIO(docx_bytes)).paragraphs)
    parsed_json = json.loads(render_dossier_export(export_report, format="json"))
    assert parsed_json["cross_exhibit_reconciliation"] == cross


def test_signature_denials_never_corroborate_a_draft() -> None:
    for phrase in ("pas signé", "n’a pas été signé", "jamais signé", "niet ondertekend", "not signed"):
        result = build_cross_exhibit_reconciliation([
            _page("Pièce 1", "v1", "Contrat C-10 envoyé pour signature le 01/02/2025."),
            _page("Pièce 2", "v2", f"Contrat C-10 {phrase} le 01/03/2025."),
        ])
        assert result["corroborated_clusters"] == 0
    positive = build_cross_exhibit_reconciliation([
        _page("Pièce 1", "v1", "Contrat C-10 envoyé pour signature le 01/02/2025."),
        _page("Pièce 2", "v2", "Contrat C-10 signé le 01/03/2025."),
    ])
    assert positive["corroborated_clusters"] == 1


def test_reconciliation_reuses_bounded_parser_and_records_missing_pages() -> None:
    from application.extraction.contracts import ExtractionError

    store = _ThreePdfStore()
    rows, originals = store.sources("fixture", store.case)
    for row in rows:
        row["media_type"] = {
            "draft": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "inventory": "text/plain", "exhibit": "application/pdf",
        }[str(row["role"])]
        row["byte_length"] = len(originals[str(row["version_id"])])
        row.setdefault("document_id", str(uuid4()))
    store.client.bundle_manifest = lambda *_: {"sources": rows}
    store.client.library = SimpleNamespace(read=lambda **kw: originals[kw["version_id"]])
    visited: list[str] = []

    def bounded(*, version_id: str, **kwargs: object) -> tuple[str, dict[str, object]]:
        visited.append(version_id)
        if version_id == store.v12:
            raise ExtractionError("invalid_pdf")
        text = "Facture F-2025-104"
        pages = [{"pdf_page": 1, "status": "text_extracted"}]
        if version_id == store.v7:
            pages.append({"pdf_page": 2, "status": "needs_ocr"})
        return text, {"pages": pages, "blocks": [
            {"page_index": 0, "kind": "pdf_page", "start": 0, "end": len(text)},
        ]}

    with patch.object(store, "sources", wraps=DossierStore.sources.__get__(store)), patch(
        "apps.api.dossier_journey.parse_verified_original", side_effect=bounded,
    ):
        report, _ = store.load("fixture", store.case, store.brief)
    assert sorted(visited) == sorted([store.v4, store.v7, store.v12])
    exclusions = report["cross_exhibit_reconciliation"]["excluded_sources"]
    assert any(e["version_id"] == store.v7 and e["pdf_page"] == 2
               and e["reason"] == "unprocessed_scan_requires_ocr" for e in exclusions)
    assert any(e["version_id"] == store.v12 and e["reason"] == "text_layer_unavailable" for e in exclusions)
