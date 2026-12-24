"""Versioned report serialization shared by delivery adapters; no reassessment."""

from __future__ import annotations

import json
import re
from typing import Any

AUTOMATED_COVERAGE_SCOPE = (
    "Coverage describes the references and regions that CaseProof checked. "
    "It does not establish that every material claim was found. A matching quotation does not establish "
    "that the source supports the argument; automated legal claim support was not assessed."
)


def export_scope_preamble(report: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """Render frozen counts only; never perform or infer a new review."""
    coverage = report.get("coverage")
    coverage = coverage if isinstance(coverage, dict) else {}
    scope = report.get("review_completeness")
    scope = scope if isinstance(scope, dict) else {}

    def count(value: object) -> int | None:
        return value if type(value) is int and 0 <= value <= 10_000 else None

    total = count(scope.get("total_findings"))
    reviewed = count(scope.get("reviewed_findings"))
    pending = count(scope.get("unreviewed_findings"))
    if total is None or reviewed is None or pending is None or reviewed + pending != total:
        pending_text = "No frozen lawyer-review count is available in this export."
    elif total == 0:
        pending_text = "No findings were detected. This does not mean the pleading was cleared."
    else:
        pending_text = f"{pending} of {total} detected findings have no saved lawyer decision."

    not_checked = "Automated legal claim support was not assessed."
    if coverage.get("text_coverage_complete") is not True:
        not_checked += " Some Word text was not scanned, or scan coverage is unknown."
    if coverage.get("reference_recall_measured") is not True:
        not_checked += " Reference detection recall was not measured."
    paragraph_scope = "This export does not record paragraph-by-paragraph lawyer review."
    scan = coverage.get("word_paragraph_scan")
    if isinstance(scan, dict) and type(scan.get("partial")) is bool:
        encountered = scan.get("paragraphs_encountered")
        if type(encountered) is int and 0 <= encountered <= 10_000_000:
            paragraph_scope = (
                f"The Word scan encountered {encountered} paragraphs in the regions it read. "
                + ("Some Word regions were not scanned. " if scan["partial"] else "")
                + paragraph_scope
            )
    preamble = (
        ("Confidential review trace",
         "May contain privileged material. For authorized recipients only; not a legal certificate or filing clearance."),
        ("Not checked", not_checked),
        ("Review of detected findings", pending_text),
        ("Whole-pleading review", paragraph_scope),
    )
    if "visual_export_projection" in report:
        from application.litigation.reviewed_release_projection import PROJECTION_NOTICE

        return (*preamble, ("Visual evidence projection", PROJECTION_NOTICE))
    return preamble


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _section(title: str, value: object) -> str:
    # Evidence and reviewer text are data, including Markdown images/HTML/fences.
    # A dynamically longer fence prevents source content becoming active markup.
    serialized = canonical(value)
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", serialized)), default=0))
    return f"## {title}\n\n{fence}json\n{serialized}\n{fence}\n\n"


def render_dossier_export(report: dict[str, Any], format: str) -> str:
    """Single serializer; user-controlled fields never become active Markdown."""
    from application.litigation.statutory_release import citation_only_export

    report = citation_only_export(report)
    if format == "json":
        return canonical(report)
    if format != "markdown":
        raise ValueError("unsupported dossier export format")
    reviewed = "release_acknowledgement" in report
    text = "# CaseProof scoped dossier report\n\n"
    if reviewed:
        from application.litigation.review_receipt import (
            INTEGRITY_NOTICES,
            PARTS,
            count_line,
            count_scope_lines,
            localized_scope_lines,
            readable_findings,
        )
        text += "# " + PARTS[0] + "\n\n"
    for label, notice in export_scope_preamble(report):
        text += f"**{label}:** {notice}\n\n"
    if reviewed:
        for label, notice in (count_line(report), *count_scope_lines(report), *localized_scope_lines(report)):
            text += f"**{label}:** {notice}\n\n"
        text += _section("Frozen revision / Révision figée / Bevroren revisie", {k: report.get(k) for k in
                         ("case_id", "brief_id", "snapshot_hash", "bundle_signature", "confirmation_id")})
    if "review_completeness" in report:
        text += _section("Review completeness and release scope", report["review_completeness"])
    text += _section("Coverage", report["coverage"])
    text += AUTOMATED_COVERAGE_SCOPE + "\n\n"
    text += _section("Verification contract", report.get("verification_contract", {}))
    text += _section("Abstentions", report.get("abstentions", []))
    if not reviewed and "statutory_export" in report:
        text += _section("Statutory evidence (citation metadata only)", report["statutory_export"])
    if not reviewed and "legal_check" in report:
        text += _section("Cited legal sources (claim support not assessed)", report["legal_check"])
    if reviewed:
        text += "# " + PARTS[1] + "\n\n"
        for index, row in enumerate(readable_findings(report), 1):
            # Never render an evidence string as active Markdown or HTML.
            fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", row)), default=0))
            text += f"### Finding / Constat / Vaststelling {index}\n\n{fence}text\n{row}\n{fence}\n\n"
    text += _section(
        "Literal and translation assessments",
        [
            {
                k: f.get(k)
                for k in (
                    "reference_id",
                    "identity_reason",
                    "quoted_text",
                    "draft_language",
                    "source_language",
                    "translation_review_required",
                    "literal_assessment",
                    "source_text_context",
                    "source_text_context_partial",
                    "source_text_origin",
                    "ocr_quality",
                    "paraphrase_guard",
                )
            }
            for f in report["findings"]
        ],
    )
    advisories = [
        {"reference_id": f["reference_id"], "evidence_status": f["evidence_status"]}
        for f in report["findings"] if "evidence_status" in f
    ]
    if advisories:
        text += _section("Evidence status (advisory only)", advisories)
    cross = report.get("cross_exhibit_reconciliation")
    if isinstance(cross, dict) and (cross.get("clusters") or cross.get("excluded_sources")):
        text += _section("Cross-exhibit reconciliation (advisory only)", cross)
    text += _section(
        "Independent finding dimensions",
        [
            {
                k: f.get(k)
                for k in ("reference_id", "literal", "identity", "page_mapping", "fidelity", "support")
            }
            for f in report["findings"]
        ],
    )
    text += _section(
        "Visual assessments",
        [
            {
                "reference_id": f["reference_id"],
                "assessment": {
                    **f.get("visual_assessment", {}),
                    "regions": [
                        {k: v for k, v in r.items() if k != "crop_base64"}
                        for r in f.get("visual_assessment", {}).get("regions", [])
                    ],
                },
            }
            for f in report["findings"]
        ],
    )
    text += _section("Human decisions", report["human_decisions"])
    if reviewed:
        text += "# " + PARTS[2] + "\n\n"
        sources = report.get("sources")
        if isinstance(sources, list):
            text += _section("Preserved source identities / Sources conservées / Bewaarde bronnen", [
                {key: row.get(key) for key in ("role", "version_id", "sha256")}
                for row in sources if isinstance(row, dict)])
        if "statutory_export" in report:
            text += _section("Statutory evidence (citation metadata only)", report["statutory_export"])
        if "legal_check" in report:
            text += _section("Cited legal sources (claim support not assessed)", report["legal_check"])
        text += "# " + PARTS[3] + "\n\n"
        for label, notice in INTEGRITY_NOTICES:
            text += f"**{label}:** {notice}\n\n"
        text += _section("Release acknowledgment (not a legal signature)", report["release_acknowledgement"])
    return text
