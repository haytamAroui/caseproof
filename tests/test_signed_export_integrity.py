"""Signed export cryptographic binding & negative regression tests (Phase 8)."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import zipfile
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest

from apps.api.dossier_export_release import release_manifest, verify_signed_export_artifact
from apps.api.dossier_journey import canonical
from infrastructure.parsers.dossier_docx_export import annotated_docx


def _minimal_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p><w:sectPr/></w:body>"
            "</w:document>",
        )
    return buf.getvalue()


def _build_signed_fixture(secret: bytes = b"synthetic-signing-key-only", *, lang: str | None = None) -> tuple[dict[str, Any], bytes, dict[str, Any]]:
    case_id = str(uuid4())
    brief_id = str(uuid4())
    release_id = str(uuid4())
    snapshot_hash = hashlib.sha256(b"frozen-snapshot-payload").hexdigest()
    original_docx = _minimal_docx("Conclusions synthétiques — Pièce 1, PDF p. 1.")
    frozen_law = None
    if lang:
        from tests.test_statutory_review_bindings import _frozen

        frozen_law = _frozen(lang)
        original_docx = _minimal_docx(frozen_law["legal_check"]["rows"][0]["draft_context"])
    original_sha = hashlib.sha256(original_docx).hexdigest()
    req_id = str(uuid4())
    decisions = [{
        "request_id": req_id,
        "reference_id": "ref-0001",
        "decision": "CONFIRMED_QUALIFIED",
        "reviewer_id": str(uuid4()),
        "rationale": "Synthetic human confirmation",
        "timestamp": "2026-12-20T20:00:00Z",
    }]
    report: dict[str, Any] = {
        "schema": "caseproof-dossier-v1",
        "case_id": case_id,
        "brief_id": brief_id,
        "snapshot_hash": snapshot_hash,
        "bundle_signature": "b" * 64,
        "confirmation_id": str(uuid4()),
        "sources": [{"version_id": brief_id, "sha256": original_sha, "role": "draft"}],
        "coverage": {"detected": 1, "checked": 1, "text_coverage_complete": True, "reference_recall_measured": False},
        "findings": [{
            "reference_id": "ref-0001", "literal": "Pièce 1",
            "identity": "resolved", "page_mapping": "mapped", "pdf_page": 1,
            "version_id": brief_id, "fidelity": "not_assessed", "support": "not_assessed",
            "visual_assessment": {"regions": []},
        }],
        "human_decisions": decisions,
        "abstentions": [],
    }
    if frozen_law:
        report.update(frozen_law)
        decisions[0]["reference_id"] = frozen_law["findings"][0]["reference_id"]
    derivative = annotated_docx(original_docx, report)
    # An annotated derivative legitimately differs byte-for-byte from the original DOCX.
    assert hashlib.sha256(derivative).hexdigest() != original_sha
    unsigned = release_manifest(report, {"docx": derivative})
    unsigned["release_id"] = release_id
    manifest_sha = hashlib.sha256(canonical(unsigned).encode()).hexdigest()
    unsigned["manifest_sha256"] = manifest_sha
    sig = hmac.new(secret, canonical(unsigned).encode(), hashlib.sha256).hexdigest()
    signed = {**unsigned, "server_receipt": sig}
    meta = {
        "case_id": case_id,
        "brief_id": brief_id,
        "release_id": release_id,
        "snapshot_hash": snapshot_hash,
        "original_sha256": original_sha,
        "review_request_ids": [req_id],
        "review_sha256": unsigned["review_sha256"],
        "secret": secret,
    }
    return signed, derivative, meta


def _verifier(secret: bytes) -> Callable[[dict[str, Any], str], bool]:
    def verify(unsigned: dict[str, Any], receipt: str) -> bool:
        expected = hmac.new(secret, canonical(unsigned).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, receipt)
    return verify


def test_valid_signed_export_verifies_and_reopens_cleanly() -> None:
    manifest, docx_bytes, meta = _build_signed_fixture()
    res = verify_signed_export_artifact(
        manifest,
        docx_bytes,
        kind="docx",
        verify_receipt=_verifier(meta["secret"]),
        expected_case_id=meta["case_id"],
        expected_brief_id=meta["brief_id"],
        expected_release_id=meta["release_id"],
        expected_snapshot_hash=meta["snapshot_hash"],
        expected_source_sha256=meta["original_sha256"],
        expected_review_request_ids=meta["review_request_ids"],
        expected_review_sha256=meta["review_sha256"],
    )
    assert res["verified"] is True
    assert res["artifact_sha256"] == hashlib.sha256(docx_bytes).hexdigest()
    assert res["artifact_sha256"] != meta["original_sha256"]
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert meta["snapshot_hash"] in xml
    assert "scoped review annotations" in xml
    p1 = xml.index("Part 1 — Cover summary")
    p2 = xml.index("Part 2 — Findings &amp; human decisions")
    p3 = xml.index("Part 3 — Statutory evidence provenance")
    p4 = xml.index("Part 4 — Integrity block")
    assert p1 < p2 < p3 < p4
    assert "NOT a qualified electronic signature" in xml


def test_docx_cover_category_counts_match_triage_rules_and_fail_closed() -> None:
    from docx import Document

    from infrastructure.parsers.dossier_docx_export import annotated_docx

    src = Document()
    src.add_paragraph("Draft body")
    buf = io.BytesIO()
    src.save(buf)

    findings = [
        # écart (4): conflicting, representation_conflict, support=contradicted, not_in_inventory
        {"reference_id": "e1", "identity": "resolved", "page_mapping": "conflicting", "fidelity": "exact_match"},
        {"reference_id": "e2", "identity": "resolved", "page_mapping": "mapped", "fidelity": "representation_conflict"},
        {"reference_id": "e3", "identity": "resolved", "page_mapping": "mapped", "fidelity": "exact_match", "support": "contradicted"},
        {"reference_id": "e4", "identity": "not_in_inventory", "page_mapping": "mapped", "fidelity": "exact_match"},
        # impossible (4): source_missing, ocr_unreliable, not_assessed, unknown/missing fail-closed
        {"reference_id": "i1", "identity": "source_missing", "page_mapping": "mapped", "fidelity": "exact_match"},
        {"reference_id": "i2", "identity": "resolved", "page_mapping": "mapped", "fidelity": "ocr_unreliable"},
        {"reference_id": "i3", "identity": "resolved", "page_mapping": "mapped", "fidelity": "not_assessed"},
        {"reference_id": "i4", "identity": "resolved", "page_mapping": "mapped", "fidelity": "future_unknown_state"},
        # appréciation (3): translation_review_required, multiple_matches, support=qualified
        {"reference_id": "a1", "identity": "resolved", "page_mapping": "mapped", "fidelity": "translation_review_required"},
        {"reference_id": "a2", "identity": "resolved", "page_mapping": "mapped", "fidelity": "multiple_matches"},
        {"reference_id": "a3", "identity": "resolved", "page_mapping": "mapped", "fidelity": "exact_match", "support": "qualified"},
        # correspondance (1): strictly resolved + mapped + exact_match
        {"reference_id": "c1", "identity": "resolved", "page_mapping": "mapped", "fidelity": "exact_match", "support": "not_assessed"},
        # legal findings (2): excluded from exhibit category counts (matches ReportScreen.tsx)
        {"reference_id": "law-1", "finding_kind": "legal", "status": "PASS", "reason": "exact_match_in_corpus_article"},
        {"reference_id": "law-2", "finding_kind": "legal", "status": "UNVERIFIED", "reason": "requested_version_absent_from_chosen_corpus"},
    ]
    report = {
        "snapshot_hash": "a" * 64,
        "coverage": {"text_coverage_complete": True, "reference_recall_measured": False},
        "findings": findings,
        "human_decisions": [],
    }
    out = annotated_docx(buf.getvalue(), report)
    text = "\n".join(p.text for p in Document(io.BytesIO(out)).paragraphs)
    assert "Exhibit category counts (écart · impossible · appréciation · correspondance): 4 · 4 · 3 · 1" in text
    assert "12 exhibit findings; 2 legal references; 0 uncategorized; 14 total detected findings" in text


@pytest.mark.parametrize("tamper", [
    "modified_bytes",
    "wrong_revision",
    "wrong_snapshot",
    "substituted_manifest",
    "invalid_signature",
    "stale_review_decisions",
    "cross_dossier_substitution",
])
def test_signed_export_rejects_all_seven_integrity_attacks(tamper: str) -> None:
    manifest, docx_bytes, meta = _build_signed_fixture()
    kw: dict[str, Any] = {
        "kind": "docx",
        "verify_receipt": _verifier(meta["secret"]),
        "expected_case_id": meta["case_id"],
        "expected_brief_id": meta["brief_id"],
        "expected_release_id": meta["release_id"],
        "expected_snapshot_hash": meta["snapshot_hash"],
        "expected_source_sha256": meta["original_sha256"],
        "expected_review_request_ids": meta["review_request_ids"],
        "expected_review_sha256": meta["review_sha256"],
    }
    if tamper == "modified_bytes":
        docx_bytes = docx_bytes + b" "
        match = "ARTIFACT_BYTES_HASH_MISMATCH"
    elif tamper == "wrong_revision":
        kw["expected_brief_id"] = str(uuid4())
        match = "REVISION_BRIEF_ID_MISMATCH"
    elif tamper == "wrong_snapshot":
        kw["expected_snapshot_hash"] = "0" * 64
        match = "SNAPSHOT_HASH_MISMATCH"
    elif tamper == "substituted_manifest":
        manifest = json.loads(json.dumps(manifest))
        manifest["finding_count"] = 99
        match = "MANIFEST_SUBSTITUTED_OR_TAMPERED"
    elif tamper == "invalid_signature":
        kw["verify_receipt"] = _verifier(b"wrong-signing-key")
        match = "INVALID_MANIFEST_SIGNATURE"
    elif tamper == "stale_review_decisions":
        kw["expected_review_request_ids"] = [str(uuid4())]
        match = "STALE_REVIEW_DECISIONS_MISMATCH"
    else:
        kw["expected_case_id"] = str(uuid4())
        match = "CROSS_DOSSIER_CASE_MISMATCH"
    with pytest.raises(ValueError, match=match):
        verify_signed_export_artifact(manifest, docx_bytes, **kw)


@pytest.mark.parametrize("language,label", [("fr", "Identité de la pièce"), ("nl", "Identiteit van het stuk")])
def test_readable_localized_receipt_separates_scope_and_untested_ai(language, label):
    from docx import Document

    from application.litigation.report_projection import render_dossier_export
    from infrastructure.parsers.dossier_docx_export import annotated_docx

    src = Document()
    src.add_paragraph("Preserved draft")
    buf = io.BytesIO()
    src.save(buf)
    report = {
        "snapshot_hash": "1" * 64,
        "case_id": "matter", "brief_id": "draft",
        "verification_contract": {"language_context": {"draft_language": language}},
        "coverage": {"text_coverage_complete": False, "reference_recall_measured": False},
        "findings": [{"reference_id": "ex1", "literal": "Pièce 1", "identity": "resolved",
                      "page_mapping": "mapped", "fidelity": "exact_match", "support": "not_assessed"},
                     {"reference_id": "law", "finding_kind": "legal"},
                     {"reference_id": "new", "finding_kind": "future_kind"}],
        "human_decisions": [],
        "review_completeness": {"total_findings": 3, "reviewed_findings": 0, "unreviewed_findings": 3,
                                "release_type": "partial_review", "partial_acknowledged": True},
        "release_acknowledgement": {"actor_label": "fictional reviewer"},
        "ai_summary": {"unsafe": "UNSCOPED_SUMMARY_MUST_STAY_OUT"},
    }
    word = annotated_docx(buf.getvalue(), report)
    text = "\n".join(p.text for p in Document(io.BytesIO(word)).paragraphs)
    markdown = render_dossier_export(report, "markdown")
    assert label in text
    for receipt in (text, markdown):
        assert "1 exhibit findings; 1 legal references; 1 uncategorized; 3 total" in receipt
        assert "Revue partielle." in receipt and "Gedeeltelijke beoordeling." in receipt
        assert "Couverture Word incomplète" in receipt and "Word-dekking onvolledig" in receipt
        assert "separate frozen manifest" in receipt
        assert ("Correspondance littérale" if language == "fr" else "Letterlijke overeenkomst") in receipt
        assert "UNSCOPED_SUMMARY_MUST_STAY_OUT" not in receipt
        assert receipt.index("Part 1") < receipt.index("Part 2") < receipt.index("Part 3") < receipt.index("Part 4")
    assert Document(io.BytesIO(word)).paragraphs[0].text == "Preserved draft"


def test_signed_artifacts_exclude_untyped_ai_summary_across_all_formats():
    from apps.api.dossier_export_release import _checked_artifacts
    from tests.test_f6_reviewed_exports import SignedReleaseStore

    store = SignedReleaseStore()
    report = {**store.report, "human_decisions": store.decisions, "ai_summary": {"text": "UNSCOPED_SECRET"}}
    artifacts = _checked_artifacts(report, store.original)
    assert "ai_summary" in report  # canonical frozen report unchanged
    assert b"UNSCOPED_SECRET" not in artifacts["json"]
    assert b"UNSCOPED_SECRET" not in artifacts["markdown"]
    with zipfile.ZipFile(io.BytesIO(artifacts["docx"])) as zf:
        assert b"UNSCOPED_SECRET" not in zf.read("word/document.xml")
