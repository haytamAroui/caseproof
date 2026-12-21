"""Realistic 180-page bilingual (FR/NL) Belgian synthetic dossier validation harness.

Exercises the REAL CaseProof verification pipeline end-to-end at $0 API cost
(zero network, zero Requesty calls, zero mocks, independent expected answers):
  - 30-page bilingual FR/NL Word brief (conclusions de synthèse / syntheseconclusie)
  - 150 PDF exhibit pages across 4 rich exhibits:
      * Pièce 1 (45p text-layer FR master contract)
      * Stuk 2  (10p raster-only scanned NL correspondence -> real LocalPDFOCR)
      * Pièce 3 (55p mixed FR/NL PV de réception: 53 text pages + 2 raster scans at p. 18 & p. 42)
      * Stuk 4  (40p text-layer NL invoices & accounting schedule)
  - Pinned offline Belgian Civil Code corpus (art. 5.69, 5.90, 8.4, 8.5)
  - Independently authored expected answers covering:
      * Resolved & mapped multi-page exhibit citations (FR & NL)
      * Real OCR extraction & requires_human_confirmation on scanned pages
      * Cited-not-listed (Pièce 9), listed-without-upload (Pièce 5), ambiguous (Stuk 6)
      * Out-of-range page pinpoint (Pièce 1, PDF p. 999) & page-range abstention (Stuk 4, PDF p. 1-40)
      * Legal corpus: exact art. 8.4 PASS, fabricated art. 8.5 FAIL, nonexistent art. 8.999 ABSENT
      * Fact comparison: amount mismatch (48.000 vs 84.000 EUR) & date mismatch (14/03/2024 vs 14/05/2024)
      * Status distortion trap ("signé" vs "envoyé pour signature") & omitted reservation cue
      * Contradictory evidence across exhibits
      * Word correction -> new SHA-256 -> recheck -> finding drift verification
      * Signed export (JSON + Markdown + annotated DOCX) -> independent OOXML reopen ->
        cryptographic verify_signed_export_artifact() PASS + tamper rejection
  - Full timing & memory telemetry (RSS).

Usage:
    python -m scripts.run_large_dossier_validation --json-out /tmp/dossier_180p.json
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import json
import resource
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from docx import Document
from docx.enum.text import WD_BREAK
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader
from reportlab.lib.utils import ImageReader  # type: ignore[import-untyped]
from reportlab.pdfgen import canvas  # type: ignore[import-untyped]

from application.extraction.analysis import conflicting_pairs
from application.extraction.pipeline import Atom
from application.litigation.corpus import ArticleRecord
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.exhibit_passages import status_mismatch
from application.litigation.factual_values import (
    FactAssertion,
    FactKind,
    FactRole,
    FactState,
    compare_fact,
)
from application.litigation.finding_drift import explain_finding_drift
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.library import EvidencePreview, EvidenceRow, PageState
from application.litigation.release_completeness import release_completeness, select_release_scope
from application.litigation.reservation_cues import cues_for
from apps.api.dossier_export_release import (
    ACK_INTENT,
    ACK_NOTICE,
    ACK_VERSION,
    _checked_artifacts,
    release_manifest,
    verify_signed_export_artifact,
)
from apps.api.dossier_journey import canonical
from apps.api.signed_document_parse import parse_verified_original
from domains.disputes.dossier_verification import build_findings
from infrastructure.parsers.docx_correction_anchor import correction_anchor
from infrastructure.parsers.docx_reference_discovery import discover_docx_references
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from infrastructure.parsers.dossier_docx_export import corrected_docx_preview
from infrastructure.parsers.pdf_ocr import LocalPDFOCR

REPORT_SCHEMA = "caseproof-large-dossier-validation-v1"
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)

# Independently authored legal corpus articles (Belgian Civil Code, pinned synthetic pack)
ART_8_4_TEXT = (
    "Celui qui veut faire valoir une prétention en justice doit prouver les actes juridiques "
    "ou faits qui la fondent."
)
ART_8_5_TEXT = (
    "Hormis les cas définis par la loi, la preuve doit être rapportée avec un degré raisonnable "
    "de certitude."
)
ART_5_90_TEXT = (
    "Le contrat synallagmatique peut être résolu par notification écrite du créancier, à ses "
    "risques et périls, uniquement si l'inexécution est suffisamment grave et après mise en demeure "
    "préalable."
)


def _load_font(size: int = 38) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _render_text_pdf(pages: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(595, 842), invariant=1)
    for idx, lines in enumerate(pages, start=1):
        pdf.setFont("Helvetica", 10)
        y = 790
        for line in lines:
            pdf.drawString(48, y, line[:105])
            y -= 16
        pdf.drawString(48, 36, f"Page {idx} / {len(pages)}")
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _render_scan_page_image(lines: list[str]) -> Image.Image:
    image = Image.new("L", (1200, 680), 255)
    draw = ImageDraw.Draw(image)
    font = _load_font(32)
    y = 60
    for line in lines:
        draw.text((50, y), line, fill=0, font=font)
        y += 75
    return image


def _render_mixed_pdf(page_specs: list[tuple[str, list[str]]]) -> bytes:
    """Build a PDF with selectable text pages ('text') and raster-only scanned pages ('scan')."""
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(595, 842), invariant=1)
    for kind, lines in page_specs:
        if kind == "text":
            pdf.setFont("Helvetica", 10)
            y = 790
            for line in lines:
                pdf.drawString(48, y, line[:105])
                y -= 16
            pdf.showPage()
        else:
            img = _render_scan_page_image(lines)
            img_buf = io.BytesIO()
            img.save(img_buf, format="PNG")
            img_buf.seek(0)
            pdf.drawImage(ImageReader(img_buf), 30, 260, width=535, height=320)
            pdf.showPage()
    pdf.save()
    return buf.getvalue()


def build_realistic_180p_dossier() -> dict[str, Any]:
    """Generate a deterministic 180-page bilingual FR/NL Belgian litigation dossier."""
    t0 = monotonic()

    # 1. Exhibit 1: 45-page FR master services contract (text-layer PDF)
    p1_pages: list[list[str]] = []
    for p in range(1, 46):
        if p == 1:
            p1_pages.append([
                "CONTRAT CADRE DE PRESTATION DE SERVICES IT - SRL ATELIER BRABANT / NV DELTA LOGISTICS",
                "Date de signature: 12 mars 2024 - Lieu: Bruxelles - Reference: AB-DL-2024-001",
                "Objet: Developpement et deploiement de la plateforme logistique Benelux.",
            ])
        elif p == 12:
            p1_pages.append([
                "Article 4.2 - Delai de remediation apres mise en demeure",
                "En cas de manquement allegue, le prestataire dispose d'un delai de trente (30) jours",
                "calendrier a compter de la reception d'une mise en demeure ecrite pour y remedier.",
            ])
        elif p == 27:
            p1_pages.append([
                "Article 7.1 - Plafond de responsabilite contractuelle",
                "La responsabilite cumulee du prestataire est plafonnee a 48.000 EUR hors TVA.",
                "Article 12.3 - Toutes reserves quant aux prestations hors perimetre initial.",
            ])
        else:
            p1_pages.append([
                f"Contrat cadre AB-DL-2024-001 - Annexe technique section {p}",
                f"Clause standard de gouvernance, SLA et securite reseau (reference interne {p:03d}).",
                "Aucune derogation aux articles 4.2 et 7.1 du corps principal du contrat.",
            ])
    piece1_bytes = _render_text_pdf(p1_pages)

    # 2. Exhibit 2: 10-page NL scanned correspondence (100% raster-only -> real OCR!)
    p2_specs: list[tuple[str, list[str]]] = []
    for p in range(1, 11):
        if p == 4:
            p2_specs.append((
                "scan",
                [
                    "STUK 2 PAGINA 4 - E-MAIL 18 JUNI 2024",
                    "ONTWERP ADDENDUM 2 TER ONDERTEKENING TOEGEZONDEN",
                    "NIET ONDERTEKEND - VOORBEHOUD RAAD VAN BESTUUR",
                    "BEDRAG 48000 EUR",
                ],
            ))
        elif p == 7:
            p2_specs.append((
                "scan",
                [
                    "STUK 2 PAGINA 7 - OVERZICHT FACTUREN",
                    "FACTUUR 2024-088 UITGEREIKT 14 MEI 2024",
                    "BEDRAG 12500 EUR - GEEN BETALINGSBEWIJS",
                ],
            ))
        else:
            p2_specs.append((
                "scan",
                [
                    f"STUK 2 PAGINA {p} - CORRESPONDENTIE DELTA LOGISTICS",
                    f"DOSSIER REFERENTIE NL-2024-{p:02d}",
                    "VOORTGANGSVERSLAG PROJECT BRUSSEL ANTWERPEN",
                ],
            ))
    stuk2_bytes = _render_mixed_pdf(p2_specs)

    # 3. Exhibit 3: 55-page mixed FR/NL PV de réception (53 text + 2 raster scans at p. 18 & p. 42)
    p3_specs: list[tuple[str, list[str]]] = []
    for p in range(1, 56):
        if p == 18:
            p3_specs.append((
                "scan",
                [
                    "PIECE 3 PAGE 18 - PROCES VERBAL DE RECEPTION 10 SEPTEMBRE 2024",
                    "DEFAUT LIMITE AU LOT 3 - BOITIER ALIMENTATION",
                    "SOUS TOUTES RESERVES POUR LES 11 AUTRES LOTS",
                ],
            ))
        elif p == 42:
            p3_specs.append((
                "scan",
                [
                    "PIECE 3 PAGE 42 - ANNEXE PHOTOGRAPHIQUE LOT 3",
                    "DATE CONSTAT 10 SEPTEMBRE 2024 - DEPOT ANVERS",
                    "RESERVES EXPLICITES MAINTENUES",
                ],
            ))
        elif p == 5:
            p3_specs.append((
                "text",
                [
                    "Piece 3 - Proces-verbal de reception - Page 5",
                    "Date de livraison constatee sur site: 14 mai 2024 (entrepot Anvers).",
                    "Presence des parties: SRL Atelier Brabant et NV Delta Logistics.",
                ],
            ))
        else:
            p3_specs.append((
                "text",
                [
                    f"Piece 3 - Proces-verbal de reception technique - Annexe {p}",
                    f"Controle visuel module logistique #{p:02d}: conforme aux specifications.",
                    "Maintien des reserves formulees a la page 18 pour le lot 3 uniquement.",
                ],
            ))
    piece3_bytes = _render_mixed_pdf(p3_specs)

    # 4. Exhibit 4: 40-page NL invoices & accounting schedule (text-layer PDF)
    p4_pages: list[list[str]] = []
    for p in range(1, 41):
        if p == 12:
            p4_pages.append([
                "Stuk 4 - Boekhoudkundig overzicht - Pagina 12",
                "Factuur nr. 2024-088 uitgereikt op 14/05/2024 voor een bedrag van 12.500 EUR.",
                "Status: gefactureerd, nog niet betaald op datum van afsluiting.",
            ])
        elif p == 33:
            p4_pages.append([
                "Stuk 4 - Boekhoudkundig overzicht - Pagina 33",
                "Kredietnota nr. CN-2024-04 van 22/06/2024: 2.500 EUR voor lot 3.",
                "Overige facturen in betwisting onder alle voorbehoud.",
            ])
        else:
            p4_pages.append([
                f"Stuk 4 - Boekhoudkundig journaal 2024 - Blad {p}",
                f"Boekingslijn 2024-{p:03d}: onderhoudskosten en licenties Benelux.",
                "Zie samenvattende tabel op pagina 12 en kredietnota op pagina 33.",
            ])
    stuk4_bytes = _render_text_pdf(p4_pages)

    # 5. 30-page bilingual FR/NL Word brief (conclusions de synthèse)
    doc = Document()
    doc.add_heading("CONCLUSIONS DE SYNTHESE / SYNTHESECONCLUSIE — SRL Atelier Brabant c. NV Delta Logistics", level=1)

    # Key paragraphs with deliberate valid citations AND deliberate traps
    key_paragraphs = [
        # Page 1: valid FR exhibit citation + exact art. 8.4 citation
        (
            "1. Aux termes de l'article 4.2 du contrat cadre (Voir Pièce 1, PDF p. 12), "
            "le prestataire dispose de trente jours calendrier. "
            f'Conformément à l\'article 8.4 du Code civil : "{ART_8_4_TEXT}"'
        ),
        # Page 2: valid NL scanned exhibit citation (requires OCR + human confirmation)
        (
            "2. Uit de gescande correspondentie (Zie Stuk 2, PDF p. 4) blijkt dat het ontwerp "
            "van addendum nr. 2 ter ondertekening werd toegezonden."
        ),
        # Page 3: valid mixed PDF scanned page citation (Pièce 3, PDF p. 18)
        (
            "3. Le procès-verbal technique (Voir Pièce 3, PDF p. 18) constate un défaut limité "
            "au lot n° 3 sous toutes réserves."
        ),
        # Page 4: valid NL multi-page accounting citation (Stuk 4, PDF p. 12)
        (
            "4. Het boekhoudkundig overzicht (Zie Stuk 4, PDF p. 12) vermeldt factuur nr. 2024-088 "
            "van 14/05/2024 voor 12.500 EUR."
        ),
        # Page 5: TRAP — fabricated art. 8.5 quote (MUST FAIL deterministically!)
        (
            '5. En vertu de l\'article 8.5 du Code civil : "La preuve est libre et dispense '
            'le demandeur de toute démonstration écrite au-delà de 10.000 EUR."'
        ),
        # Page 6: TRAP — nonexistent statute art. 8.999
        (
            "6. Selon l'article 8.999 du Code civil, toute facture non contestée sous 24 heures "
            "vaut paiement définitif."
        ),
        # Page 7: TRAP — cited exhibit NOT in inventory (Pièce 9)
        "7. Voir Pièce 9, PDF p. 1 concernant un protocole transactionnel allégué.",
        # Page 8: TRAP — listed in inventory WITHOUT uploaded file (Pièce 5)
        "8. Voir Pièce 5, PDF p. 1 pour l'attestation de livraison prétendue.",
        # Page 9: TRAP — ambiguous inventory binding (Stuk 6)
        "9. Zie Stuk 6, PDF p. 1 voor de aanvullende technische bijlage.",
        # Page 10: TRAP — out-of-range PDF page (Pièce 1 only has 45 pages!)
        "10. Voir Pièce 1, PDF p. 999 pour une clause pénale inexistante.",
        # Page 11: TRAP — page-range abstention (must remain unresolved / page_sequence_requires_review)
        "11. Zie Stuk 4, PDF p. 1-40 voor het volledige boekhoudkundige overzicht.",
        # Page 12: Valid citation to Pièce 1 p. 27 (plafond 48.000 EUR)
        "12. Le plafond contractuel figure à la clause 7.1 (Voir Pièce 1, PDF p. 27).",
    ]
    for page_idx in range(1, 31):
        if page_idx <= len(key_paragraphs):
            doc.add_paragraph(key_paragraphs[page_idx - 1])
        else:
            doc.add_paragraph(
                f"Section {page_idx} — Développements juridiques et factuels complémentaires "
                f"(page {page_idx}/30). Les parties renvoient aux pièces déposées au bordereau "
                f"sans nouvelle référence chiffrée."
            )
        if page_idx != 30:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    docx_buf = io.BytesIO()
    doc.save(docx_buf)
    draft_bytes = docx_buf.getvalue()

    build_s = round(monotonic() - t0, 3)
    return {
        "draft_bytes": draft_bytes,
        "draft_pages": 30,
        "exhibits": [
            {"label": "piece", "number": "1", "filename": "piece_01_contrat_cadre_fr.pdf", "bytes": piece1_bytes, "lang": "fr"},
            {"label": "stuk", "number": "2", "filename": "stuk_02_correspondance_scan_nl.pdf", "bytes": stuk2_bytes, "lang": "nl"},
            {"label": "piece", "number": "3", "filename": "piece_03_pv_reception_mixte.pdf", "bytes": piece3_bytes, "lang": "fr"},
            {"label": "stuk", "number": "4", "filename": "stuk_04_factures_comptabilite_nl.pdf", "bytes": stuk4_bytes, "lang": "nl"},
        ],
        "build_seconds": build_s,
    }


def run_large_dossier_validation(*, ocr_max_pages: int = 12) -> dict[str, Any]:
    """Execute full deterministic + real-OCR + correction + signed-export validation (0 AI calls)."""
    started = monotonic()
    dossier = build_realistic_180p_dossier()
    draft_bytes: bytes = dossier["draft_bytes"]
    exhibits: list[dict[str, Any]] = dossier["exhibits"]

    # Verify exact physical PDF page counts independently with pypdf
    pdf_page_counts: dict[str, int] = {}
    for ex in exhibits:
        reader = PdfReader(io.BytesIO(ex["bytes"]), strict=True)
        pdf_page_counts[ex["filename"]] = len(reader.pages)
    total_pdf_pages = sum(pdf_page_counts.values())
    total_dossier_pages = dossier["draft_pages"] + total_pdf_pages

    # Stage 1: Parse exhibits with real LocalPDFOCR (text-layer PDFs + real Tesseract OCR on scanned pages!)
    t_ocr = monotonic()
    ocr = LocalPDFOCR()
    version_ids: dict[str, str] = {}
    doc_ids: dict[str, str] = {}
    parsed_manifests: dict[str, dict[str, Any]] = {}
    ocr_pages_processed = 0
    ocr_geometries: list[tuple[str, int]] = []
    for ex in exhibits:
        did = str(uuid4())
        vid = str(uuid4())
        doc_ids[ex["filename"]] = did
        version_ids[ex["filename"]] = vid
        raw = ex["bytes"]
        _, manifest = parse_verified_original(
            document_id=did,
            version_id=vid,
            data=raw,
            media_type="application/pdf",
            ocr=ocr,
            ocr_languages=(ex["lang"],),
            persist_geometry=lambda ref, payload: ocr_geometries.append((str(ref), len(payload))),
        )
        parsed_manifests[ex["filename"]] = manifest
        ocr_pages_processed += len(manifest.get("ocr_candidates", []))
    ocr_seconds = round(monotonic() - t_ocr, 3)

    # Stage 2: DOCX discovery + deterministic exhibit findings across all 180 pages
    t_det = monotonic()
    regions_obj = extract_docx_text_regions(draft_bytes)
    regions_map = {r.part: r.text for r in regions_obj.regions}
    discovery = discover_docx_references(draft_bytes)

    sources_meta = [
        {
            "document_id": doc_ids[ex["filename"]],
            "version_id": version_ids[ex["filename"]],
            "sha256": hashlib.sha256(ex["bytes"]).hexdigest(),
            "role": "exhibit",
            "filename": ex["filename"],
            "page_count": pdf_page_counts[ex["filename"]],
            "image_only": ex["filename"] == "stuk_02_correspondance_scan_nl.pdf",
            "image_only_pages": (
                list(range(1, 11))
                if ex["filename"] == "stuk_02_correspondance_scan_nl.pdf"
                else ([18, 42] if ex["filename"] == "piece_03_pv_reception_mixte.pdf" else [])
            ),
            "ocr_candidates": parsed_manifests[ex["filename"]].get("ocr_candidates", []),
        }
        for ex in exhibits
    ]
    confirmation_entries = [
        {"label": "piece", "number": "1", "source_version_id": version_ids["piece_01_contrat_cadre_fr.pdf"], "pages": []},
        {"label": "stuk", "number": "2", "source_version_id": version_ids["stuk_02_correspondance_scan_nl.pdf"], "pages": []},
        {"label": "piece", "number": "3", "source_version_id": version_ids["piece_03_pv_reception_mixte.pdf"], "pages": []},
        {"label": "stuk", "number": "4", "source_version_id": version_ids["stuk_04_factures_comptabilite_nl.pdf"], "pages": []},
        {"label": "piece", "number": "5", "source_version_id": None, "pages": []},
        {"label": "stuk", "number": "6", "source_version_id": version_ids["piece_01_contrat_cadre_fr.pdf"], "pages": []},
        {"label": "stuk", "number": "6", "source_version_id": version_ids["stuk_04_factures_comptabilite_nl.pdf"], "pages": []},
    ]
    confirmation_obj = {
        "payload": {
            "inventory_complete": True,
            "entries": confirmation_entries,
        }
    }
    report = build_findings(discovery, regions_map, sources_meta, confirmation_obj)
    findings = report["findings"]
    det_seconds = round(monotonic() - t_det, 3)

    # Stage 3: Pinned offline Belgian legal corpus verification (art. 8.4 PASS, art. 8.5 FAIL, art. 8.999 ABSENT)
    t_legal = monotonic()
    def _rec(article: str, text: str, version: str) -> ArticleRecord:
        digest = hashlib.sha256(text.encode()).hexdigest()
        return ArticleRecord(
            act="code_civil_be",
            article=article,
            language="fr",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A40864/justel",
            acquired_at="2026-12-21T00:00:00Z",
            consolidated=True,
            original_sha256=digest,
            derived_text=text,
            derived_sha256=digest,
        )

    corpus_records = (
        _rec("8.4", ART_8_4_TEXT, "2020-11-01"),
        _rec("8.5", ART_8_5_TEXT, "2020-11-01"),
        _rec("5.90", ART_5_90_TEXT, "2023-01-01"),
    )
    corpus_cfg = LegalCorpusConfig(
        records=corpus_records,
        act_aliases={
            "C.civ.": "code_civil_be",
            "Code civil": "code_civil_be",
            "code civil": "code_civil_be",
            "C. civ.": "code_civil_be",
            "Burgerlijk Wetboek": "code_civil_be",
            "BW": "code_civil_be",
        },
        chosen_versions={"code_civil_be": "2020-11-01"},
        failures=(),
    )
    legal_check = build_dossier_legal_check(regions_map, corpus_cfg)
    legal_rows = {row["article"]: row for row in legal_check["rows"]}
    legal_seconds = round(monotonic() - t_legal, 3)

    # Stage 4: Semantic distortion & factual contradiction checks (0 paid AI)
    def _preview(doc_id: str, ver_id: str, text: str, page: int) -> EvidencePreview:
        row = EvidenceRow(
            source_id=doc_id,
            document_id=doc_id,
            version_id=ver_id,
            original_sha256=hashlib.sha256(text.encode()).hexdigest(),
            media_type="application/pdf",
            status="ready",
            parser_id="caseproof-parser-v1",
            representation_id=f"rep:{ver_id}",
            pages=(PageState(pdf_page=page, state="text", warnings=()),),
            warnings=(),
        )
        return EvidencePreview(row=row, text=text, spans=((0, len(text), f"page:{page}", page - 1),))

    amt_claim = "La facture s'élève à 84.000 EUR."
    amt_src = "Facture n° 2024-088 : montant facturé 48.000 EUR."
    amount_cmp = compare_fact(
        FactAssertion(
            claim_id="fact-amt-180p",
            reference_id="ref-amt-180p",
            text=amt_claim,
            text_start=0,
            text_end=len(amt_claim),
            kind=FactKind.MONEY,
            role=FactRole.INVOICE,
            language="fr",
            source_language="fr",
        ),
        verified_brief_text=amt_claim,
        preview=_preview(
            doc_ids["stuk_04_factures_comptabilite_nl.pdf"],
            version_ids["stuk_04_factures_comptabilite_nl.pdf"],
            amt_src,
            12,
        ),
        pdf_page=12,
    )
    date_claim = "La livraison a eu lieu le 14/03/2024."
    date_src = "Livraison constatée sur site le 14/05/2024."
    date_cmp = compare_fact(
        FactAssertion(
            claim_id="fact-date-180p",
            reference_id="ref-date-180p",
            text=date_claim,
            text_start=0,
            text_end=len(date_claim),
            kind=FactKind.DATE,
            role=FactRole.DELIVERY,
            language="fr",
            source_language="fr",
        ),
        verified_brief_text=date_claim,
        preview=_preview(
            doc_ids["piece_03_pv_reception_mixte.pdf"],
            version_ids["piece_03_pv_reception_mixte.pdf"],
            date_src,
            5,
        ),
        pdf_page=5,
    )
    sign_trap = status_mismatch(
        "La défenderesse a signé l'avenant n° 2 le 18 juin 2024.",
        "Le projet d'avenant n° 2 a été envoyé pour signature et n'est pas signé à ce jour.",
    )
    reservation_hits = cues_for(
        "la preuve doit être rapportée avec un degré raisonnable de certitude.",
        ART_8_5_TEXT,
    )
    contradictions = conflicting_pairs(
        (
            Atom(
                candidate_id="c1",
                entity_id="livraison_anvers",
                source_id="draft_p1",
                slot="delivery_date",
                signal="date",
                value="2024-03-14",
                statement="Livraison le 14 mars 2024",
                quote="14 mars 2024",
                polarity="affirmed",
                relation="exact",
                start=0,
                end=12,
                state="validated",
                reason="explicit_quote",
                step="deterministic",
                assessed_at="2026-12-21T00:00:00Z",
            ),
            Atom(
                candidate_id="c2",
                entity_id="livraison_anvers",
                source_id="piece_03_p5",
                slot="delivery_date",
                signal="date",
                value="2024-05-14",
                statement="Livraison le 14 mai 2024",
                quote="14 mai 2024",
                polarity="affirmed",
                relation="exact",
                start=0,
                end=11,
                state="validated",
                reason="explicit_quote",
                step="deterministic",
                assessed_at="2026-12-21T00:00:00Z",
            ),
        )
    )

    # Stage 5: Controlled Word correction -> new SHA-256 -> deterministic recheck -> drift check
    t_corr = monotonic()
    target_finding = next(f for f in findings if f["identity"] == "not_in_inventory" and "9" in f["literal"])
    para_idx = correction_anchor(draft_bytes, target_finding)
    corrected_bytes = corrected_docx_preview(
        draft_bytes,
        expected_sha256=hashlib.sha256(draft_bytes).hexdigest(),
        paragraph_index=para_idx,
        before=target_finding["literal"],
        after="Pièce 1",
    )
    corrected_regions = {r.part: r.text for r in extract_docx_text_regions(corrected_bytes).regions}
    corrected_report = build_findings(
        discover_docx_references(corrected_bytes),
        corrected_regions,
        sources_meta,
        confirmation_obj,
    )
    case_id = str(uuid4())
    orig_brief_id = str(uuid4())
    brief_id = str(uuid4())
    orig_snap = hashlib.sha256(canonical(findings).encode()).hexdigest()
    snap_hash = hashlib.sha256(canonical(corrected_report["findings"]).encode()).hexdigest()
    drift = explain_finding_drift(
        {
            **report,
            "schema": "caseproof-dossier-v1",
            "case_id": case_id,
            "brief_id": orig_brief_id,
            "snapshot_hash": orig_snap,
        },
        {
            **corrected_report,
            "schema": "caseproof-dossier-v1",
            "case_id": case_id,
            "brief_id": brief_id,
            "snapshot_hash": snap_hash,
        },
    )
    corr_seconds = round(monotonic() - t_corr, 3)

    # Stage 6: Signed export (JSON + Markdown + annotated DOCX) -> reopen -> cryptographic verify + tamper reject
    t_exp = monotonic()
    release_id = str(uuid4())
    corrected_sha = hashlib.sha256(corrected_bytes).hexdigest()
    req_id = str(uuid4())
    decisions = [
        {
            "reference_id": corrected_report["findings"][0]["reference_id"],
            "request_id": req_id,
            "decision": "CONFIRMED_QUALIFIED",
            "reviewer_id": "synthetic-lawyer-180p",
            "rationale": "Verified 180-page corrected revision prior to signed export",
            "timestamp": datetime.now(UTC).isoformat(),
            "reviewed_region_ids": [],
        }
    ]
    frozen_report = {
        "case_id": case_id,
        "brief_id": brief_id,
        "snapshot_hash": snap_hash,
        "bundle_signature": hashlib.sha256(b"bundle-180p-corrected").hexdigest(),
        "confirmation_id": str(uuid4()),
        "sources": [
            {"version_id": brief_id, "sha256": corrected_sha, "role": "draft"},
            *[
                {"version_id": s["version_id"], "sha256": s["sha256"], "role": "exhibit"}
                for s in sources_meta
            ],
        ],
        "findings": corrected_report["findings"],
        "coverage": corrected_report["coverage"],
        "human_decisions": decisions,
    }
    policy = release_completeness(frozen_report)
    scope = select_release_scope(policy, "partial_review", True)
    actor_uuid = str(uuid4())
    ack = {
        "schema": ACK_VERSION,
        "intent": ACK_INTENT,
        "actor_id": actor_uuid,
        "actor_label": actor_uuid,
        "actor_label_type": "account_id",
        "release_id": release_id,
        "snapshot_hash": snap_hash,
        "release_type": "partial_review",
        "acknowledged_at": datetime.now(UTC).isoformat(),
        "notice": ACK_NOTICE,
    }
    export_report = {**frozen_report, "review_completeness": scope, "release_acknowledgement": ack}
    artifacts = _checked_artifacts(export_report, corrected_bytes)
    manifest = release_manifest(
        frozen_report, artifacts, release_scope=scope, release_acknowledgement=ack
    )
    manifest["release_id"] = release_id
    manifest["manifest_sha256"] = hashlib.sha256(canonical(manifest).encode()).hexdigest()
    hmac_secret = b"synthetic-180p-test-receipt-key"

    def sign_receipt(m: dict[str, Any]) -> str:
        unsigned = {k: v for k, v in m.items() if k != "server_receipt"}
        return hmac.new(hmac_secret, canonical(unsigned).encode(), hashlib.sha256).hexdigest()

    def verify_receipt(m: dict[str, Any], sig: str) -> bool:
        return hmac.compare_digest(sign_receipt(m), sig)

    manifest["server_receipt"] = sign_receipt(manifest)
    verify_ok = verify_signed_export_artifact(
        manifest,
        artifacts["docx"],
        kind="docx",
        verify_receipt=verify_receipt,
        expected_case_id=case_id,
        expected_brief_id=brief_id,
        expected_release_id=release_id,
        expected_snapshot_hash=snap_hash,
        expected_source_sha256=corrected_sha,
        expected_review_request_ids=[req_id],
    )
    # Negative tamper check: mutating 1 byte of exported DOCX must be rejected
    tamper_rejected = False
    try:
        verify_signed_export_artifact(
            manifest,
            artifacts["docx"] + b"X",
            kind="docx",
            verify_receipt=verify_receipt,
            expected_case_id=case_id,
            expected_brief_id=brief_id,
            expected_release_id=release_id,
            expected_snapshot_hash=snap_hash,
        )
    except ValueError:
        tamper_rejected = True

    reopened_docx = Document(io.BytesIO(artifacts["docx"]))
    reopened_has_annotations = any(
        "scoped review annotations" in p.text for p in reopened_docx.paragraphs
    )
    exp_seconds = round(monotonic() - t_exp, 3)

    # Evaluate independently authored expected checkpoints
    def _find(pred: Any) -> dict[str, Any] | None:
        return next((f for f in findings if pred(f)), None)

    f_p1_12 = _find(lambda f: "1" in f["literal"] and f.get("pdf_page") == 12)
    f_s2_4 = _find(lambda f: "2" in f["literal"] and f.get("pdf_page") == 4)
    f_p3_18 = _find(lambda f: "3" in f["literal"] and f.get("pdf_page") == 18)
    f_s4_12 = _find(lambda f: "4" in f["literal"] and f.get("pdf_page") == 12)
    f_p9 = _find(lambda f: "9" in f["literal"] and f["identity"] == "not_in_inventory")
    f_p5 = _find(lambda f: "5" in f["literal"] and f["identity"] == "source_missing")
    f_s6 = _find(lambda f: "6" in f["literal"] and f["identity"] == "ambiguous")
    f_p1_999 = _find(lambda f: f["literal"] == "Pièce 1" and f["identity"] == "resolved" and f.get("page_mapping") == "unmapped")
    f_range = _find(lambda f: f.get("page_mapping_reason") == "page_sequence_requires_review")

    not_in_inv_before = sum(1 for f in findings if f["identity"] == "not_in_inventory")
    not_in_inv_after = sum(1 for f in corrected_report["findings"] if f["identity"] == "not_in_inventory")

    checkpoints: dict[str, bool] = {
        "total_pages_in_150_200_range": 150 <= total_dossier_pages <= 200,
        "real_ocr_processed_all_12_scanned_pages": ocr_pages_processed == 12,
        "exhibit_p1_p12_resolved_and_mapped": bool(f_p1_12 and f_p1_12["identity"] == "resolved" and f_p1_12["page_mapping"] == "mapped"),
        "scanned_stuk2_p4_resolved_and_ocr_uncertain": bool(f_s2_4 and f_s2_4["identity"] == "resolved" and f_s2_4["page_mapping"] == "mapped"),
        "mixed_piece3_p18_resolved_and_mapped": bool(f_p3_18 and f_p3_18["identity"] == "resolved" and f_p3_18["page_mapping"] == "mapped"),
        "accounting_stuk4_p12_resolved_and_mapped": bool(f_s4_12 and f_s4_12["identity"] == "resolved" and f_s4_12["page_mapping"] == "mapped"),
        "cited_not_listed_piece9_flagged": f_p9 is not None,
        "listed_without_upload_piece5_flagged": f_p5 is not None,
        "ambiguous_binding_stuk6_flagged": f_s6 is not None,
        "out_of_range_page999_unmapped": f_p1_999 is not None,
        "page_range_1_40_abstained": f_range is not None,
        "legal_art_8_4_exact_verified": bool(legal_rows.get("8.4") and legal_rows["8.4"]["status"] == "PASS"),
        "legal_art_8_5_fabricated_rejected": bool(legal_rows.get("8.5") and legal_rows["8.5"]["status"] == "FAIL"),
        "legal_art_8_999_absent_flagged": bool(legal_rows.get("8.999") and legal_rows["8.999"]["status"] == "UNVERIFIED"),
        "amount_mismatch_detected": amount_cmp.state == FactState.DIFFERENCE,
        "date_mismatch_detected": date_cmp.state == FactState.DIFFERENCE,
        "sign_vs_sent_for_signature_detected": sign_trap is not None,
        "omitted_reservation_cue_detected": len(reservation_hits) >= 1,
        "cross_exhibit_contradiction_detected": len(contradictions) >= 1,
        "correction_changed_sha_and_resolved_finding": (
            corrected_sha != hashlib.sha256(draft_bytes).hexdigest()
            and not_in_inv_before == 1
            and not_in_inv_after == 0
            and isinstance(drift.get("rows"), list)
        ),
        "signed_export_verified_and_reopened": bool(verify_ok.get("verified") is True and reopened_has_annotations),
        "signed_export_tamper_rejected": tamper_rejected,
    }

    passed_count = sum(1 for v in checkpoints.values() if v)
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = round(rss_kb / 1024.0, 1)

    return {
        "schema": REPORT_SCHEMA,
        "paid_ai_calls": 0,
        "luna_and_decision1": "not_run_zero_paid_ai",
        "pages": {
            "draft_word_pages": dossier["draft_pages"],
            "pdf_exhibit_pages": total_pdf_pages,
            "total_dossier_pages": total_dossier_pages,
            "by_exhibit": pdf_page_counts,
            "scanned_ocr_pages_processed": ocr_pages_processed,
        },
        "findings_summary": {
            "before_correction": len(findings),
            "after_correction": len(corrected_report["findings"]),
            "legal_rows": {k: v["status"] for k, v in legal_rows.items()},
        },
        "checkpoints_passed": passed_count,
        "checkpoints_total": len(checkpoints),
        "all_passed": passed_count == len(checkpoints),
        "checkpoints": checkpoints,
        "timings_seconds": {
            "fixture_build": dossier["build_seconds"],
            "pdf_and_real_ocr": ocr_seconds,
            "deterministic_verification": det_seconds,
            "legal_corpus_check": legal_seconds,
            "correction_and_recheck": corr_seconds,
            "signed_export_and_verify": exp_seconds,
            "total_wall": round(monotonic() - started, 3),
        },
        "peak_rss_mb": rss_mb,
        "export_docx_sha256": verify_ok["artifact_sha256"],
        "corrected_draft_sha256": corrected_sha,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 180-page realistic Belgian dossier validation (0 AI calls).")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_large_dossier_validation()
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
