"""Export scope is explanatory, never a new review or a new frozen payload."""
from __future__ import annotations

import io

from docx import Document

from application.litigation.report_projection import canonical, render_dossier_export
from infrastructure.parsers.dossier_docx_export import annotated_docx


def _report() -> dict:
    return {
        "snapshot_hash": "a" * 64,
        "coverage": {"text_coverage_complete": False, "reference_recall_measured": False},
        "findings": [{"reference_id": "ref-1", "literal": "Stuk 1", "fidelity": "exact_match"}],
        "human_decisions": [],
        "review_completeness": {"total_findings": 1, "reviewed_findings": 0, "unreviewed_findings": 1},
    }


def test_preamble_precedes_markdown_evidence_without_changing_canonical_json() -> None:
    report = _report()
    before = canonical(report)
    text = render_dossier_export(report, "markdown")
    assert text.index("Confidential review trace") < text.index("Not checked") < text.index("Review of detected findings")
    assert text.index("1 of 1 detected findings have no saved lawyer decision") < text.index("## Coverage")
    assert "not a legal certificate or filing clearance" in text
    assert "Reference detection recall was not measured." in text
    assert render_dossier_export(report, "json") == before


def test_preamble_precedes_annotation_matches_and_preserves_original_body() -> None:
    original = Document()
    original.add_paragraph("Oorspronkelijke conclusies")
    source = io.BytesIO()
    original.save(source)
    result = annotated_docx(source.getvalue(), _report())
    paragraphs = [p.text for p in Document(io.BytesIO(result)).paragraphs]
    assert paragraphs[0] == "Oorspronkelijke conclusies"
    assert paragraphs[2].startswith("Confidential review trace:")
    assert paragraphs[3].startswith("Not checked:")
    assert paragraphs[4] == "Review of detected findings: 1 of 1 detected findings have no saved lawyer decision."
    assert paragraphs[5] == "Whole-pleading review: This export does not record paragraph-by-paragraph lawyer review."
    assert next(i for i, p in enumerate(paragraphs) if "exact_match" in p) > 5


def test_missing_or_incoherent_scope_is_not_rewritten_as_zero_pending() -> None:
    report = _report()
    assert report.pop("review_completeness")
    for scope in (None, {"total_findings": 1, "reviewed_findings": True, "unreviewed_findings": 0}):
        if scope is not None:
            report["review_completeness"] = scope
        text = render_dossier_export(report, "markdown")
        assert "No frozen lawyer-review count is available" in text
        assert "0 of 1 detected findings" not in text
    report["review_completeness"] = {"total_findings": 0, "reviewed_findings": 0, "unreviewed_findings": 0}
    assert "No findings were detected. This does not mean the pleading was cleared." in render_dossier_export(
        report, "markdown",
    )


def test_all_detected_findings_decided_does_not_imply_whole_pleading_review() -> None:
    report = _report()
    report["coverage"]["text_coverage_complete"] = True
    report["review_completeness"] = {"total_findings": 1, "reviewed_findings": 1, "unreviewed_findings": 0}
    text = render_dossier_export(report, "markdown")
    assert "**Review of detected findings:** 0 of 1 detected findings have no saved lawyer decision." in text
    assert "**Whole-pleading review:** This export does not record paragraph-by-paragraph lawyer review." in text
    assert text.index("Whole-pleading review") < text.index("## Coverage")
