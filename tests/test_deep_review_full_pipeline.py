"""Full-pipeline permanent CI tests for exhibit Decision-1, priority policy, invalidation,
four-compartment export, and the 3-arm FR/NL benchmark runner with blind-spot tracking.
"""

from __future__ import annotations

import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from docx import Document

from application.litigation.content_release import ContentRelease
from application.litigation.deep_review_export import (
    FOUR_COMPARTMENT_SCHEMA,
    build_four_compartment_export,
    render_four_compartment_markdown,
)
from application.litigation.exhibit_claim_review import run_exhibit_claim_decision1
from application.litigation.luna_multipass_orchestrator import (
    AtomicCallBudget,
    DossierReviewSnapshot,
    IndexedParagraph,
    MultipassBudget,
    run_luna_multipass_review,
)
from application.litigation.multipass_benchmark import (
    builtin_synthetic_fr_nl_cases,
    evaluate_pass2_go_no_go,
    run_three_arm_benchmark,
)
from application.litigation.revision_invalidation import build_revision_invalidation_ledger
from application.litigation.targeted_decision1_policy import (
    TargetedDecision1Config,
    classify_decision1_priority,
    project_decision1_display,
    run_targeted_decision1,
)
from infrastructure.parsers.dossier_docx_export import annotated_docx
from scripts.run_luna_multipass_benchmark import _simulated_ports
from scripts.run_luna_multipass_benchmark import main as benchmark_main

_SNAP = "a" * 64
_SNAP_V2 = "b" * 64
_SRC_SHA = "c" * 64
_DEST = "Requesty EU / Azure France Central"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _release(snap: str = _SNAP, ref: str | None = None) -> ContentRelease:
    return ContentRelease(
        case_id="case-1",
        brief_id="brief-1",
        snapshot_hash=snap,
        destination=_DEST,
        caller_digest=hashlib.sha256(b"signed").hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(seconds=60),
        reference_id=ref,
    )


def _docx(lines: list[str]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_exhibit_claim_decision1_accepts_verified_page_and_refuses_unreadable_scan() -> None:
    page_text = "PIECE A / STUK A - 2\nTotal dû : 1.200,00 EUR."
    page_sha = _sha(page_text)
    draft = "Pièce 1, PDF p. 2 : le défendeur doit 1.200,00 EUR."
    report = {
        "case_id": "case-1",
        "brief_id": "brief-1",
        "snapshot_hash": _SNAP,
        "sources": [
            {
                "role": "exhibit",
                "version_id": "exh-v1",
                "filename": "Piece-01.pdf",
                "sha256": _SRC_SHA,
            },
            {
                "role": "exhibit",
                "version_id": "exh-v2",
                "filename": "Piece-02.pdf",
                "sha256": "d" * 64,
            },
        ],
        "findings": [
            {
                "reference_id": "ref-0000",
                "finding_kind": "exhibit",
                "identity": "resolved",
                "page_mapping": "mapped",
                "pdf_page": 2,
                "fidelity": "exact_match",
                "version_id": "exh-v1",
                "source_sha256": _SRC_SHA,
                "source_text_context": page_text,
                "source_text_context_partial": False,
            },
            {
                "reference_id": "ref-0001",
                "finding_kind": "exhibit",
                "identity": "resolved",
                "page_mapping": "mapped",
                "pdf_page": 1,
                "fidelity": "ocr_unreliable",
                "version_id": "exh-v2",
                "source_sha256": "d" * 64,
                "visual_assessment": {
                    "state": "ocr_unreliable",
                    "reason": "scan_without_independent_text_layer",
                },
            },
        ],
    }

    calls = 0

    def extract(d: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"claim_quote": d["draft_context"]}

    def decide(_: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"disposition": "no_issue_suggested", "source_option": "p2"}

    # 1. Verified text page runs Decision-1 cleanly.
    ok = run_exhibit_claim_decision1(
        report=report,
        queue_item_id="lclaim-" + "1" * 32,
        exhibit_reference_id="ref-0000",
        draft_context=draft,
        exhibit_page_text=page_text,
        expected_page_text_sha256=page_sha,
        bearer="signed",
        release=_release(),
        destination=_DEST,
        now=datetime.now(UTC),
        extract=extract,
        decide=decide,
    )
    assert calls == 2
    assert ok["state"] == "advisory_only"
    assert ok["exhibit_filename"] == "Piece-01.pdf"
    assert ok["pdf_page"] == 2
    assert ok["tier1_override_permitted"] is False
    assert ok["legal_support_verified"] is False

    # 2. Unreadable blurred scan MUST abstain with 0 provider calls and insufficient_source.
    scan = run_exhibit_claim_decision1(
        report=report,
        queue_item_id="lclaim-" + "2" * 32,
        exhibit_reference_id="ref-0001",
        draft_context="Pièce 2 : montant confirmé 1.200,00 EUR",
        exhibit_page_text="00 EUR",
        expected_page_text_sha256=_sha("00 EUR"),
        bearer="signed",
        release=_release(),
        destination=_DEST,
        now=datetime.now(UTC),
        extract=extract,
        decide=decide,
    )
    assert calls == 2  # Strictly zero additional provider calls!
    assert scan["state"] == "not_evaluated"
    assert scan["reason"] == "unreliable_ocr_or_visual_conflict"
    assert scan["ui_status"] == "insufficient_source"


def test_targeted_decision1_disabled_by_default_and_respects_priority_and_budget() -> None:
    article = "Celui qui veut faire valoir une prétention en justice doit prouver les faits."
    article_sha = _sha(article)
    draft = "L’article 8.4 du Code civil renverse automatiquement la charge de la preuve."
    ref_legal = "law-" + "4" * 64
    frozen_report = {
        "case_id": "case-1",
        "brief_id": "brief-1",
        "snapshot_hash": _SNAP,
        "findings": [],
        "legal_check": {
            "corpus_pack_sha256": "e" * 64,
            "rows": [
                {
                    "reference_id": ref_legal,
                    "article": "8.4", "citation": "article 8.4 du Code civil", "region": "word/document.xml",
                    "start": 2, "end": 2 + len("article 8.4 du Code civil"), "corpus_version": "v1",
                    "status": "UNDETERMINED",
                    "reason": "article_exists_in_corpus_no_quotation_checked_claim_not_verified",
                    "draft_context": draft,
                    "draft_context_truncated": False,
                    "article_excerpt": article,
                    "article_excerpt_truncated": False,
                    "source_sha256": article_sha,
                }
            ],
        },
    }
    queue = run_luna_multipass_review(
        DossierReviewSnapshot("case-1", "brief-1", _SNAP, "b" * 64, (IndexedParagraph(1, draft),),
                              (), frozen_report, _DEST, "test"),
        budget=MultipassBudget(enable_pass2=False), call_budget=AtomicCallBudget(1),
        pass1_extract=lambda _: {"claims": [{"paragraph_ordinal": 1, "exact_quote": draft,
                                           "invoked_reference_raw": "article 8.4 du Code civil",
                                           "claim_kind": "legal_reasoning"}]},
    )
    claims_list = queue["claims"]
    claims_list.append(
        {
            "queue_item_id": "lclaim-" + "b" * 32,
            "claim_kind": "quantified",
            "discovered_by": "pass1",
            "quote_omits_paragraph_qualifier": False,
            "decision1_eligibility": "skipped_tier1_already_caught",
            "containing_paragraph": "Pièce 1 p. 1",
            "tier1_context": {"reference_id": "ref-0000", "tier1_status": "quote_not_found"},
        }
    )
    assert classify_decision1_priority(claims_list[0])[0] == "high"
    assert classify_decision1_priority(claims_list[1]) == ("skip", "tier1_already_caught")

    calls = 0

    def extract(d: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"claim_quote": d["draft_context"]}

    def decide(_: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"disposition": "possible_overstatement", "source_option": "p1"}

    # Default config (enable_targeted_decision1=False) -> 0 calls.
    off = run_targeted_decision1(
        queue=queue,
        frozen_report=frozen_report,
        config=TargetedDecision1Config(),
        call_budget=AtomicCallBudget(4),
        extract=extract,
        decide=decide,
    )
    assert calls == 0
    assert off["evaluated_count"] == 0
    assert all(item["ui_status"] == "no_ai_advice" for item in off["items"])

    # The single available call must be used for verification, never re-extraction.
    on = run_targeted_decision1(
        queue=queue,
        frozen_report=frozen_report,
        config=TargetedDecision1Config(enable_targeted_decision1=True),
        call_budget=AtomicCallBudget(1),
        extract=extract,
        decide=decide,
    )
    assert calls == 1
    assert classify_decision1_priority(
        {**claims_list[0], "quote_omits_paragraph_qualifier": True}
    ) == ("skip", "incomplete_qualified_claim")
    assert on["evaluated_count"] == 1
    assert on["items"][0]["display"]["display_category"] == "partially_supported_lead"
    assert on["items"][0]["display"]["anchored_source_quote"] == article
    assert on["items"][1]["ui_status"] == "skipped_tier1_caught"

    # Display mapping preserves Tier-1 FAIL conflict banner explicitly.
    conflict_display = project_decision1_display(
        tier1_finding={"status": "FAIL", "reason": "quotation_absent_from_corpus_article_text"},
        decision1_response={
            "state": "advisory_only",
            "advisory": {
                "disposition": "no_issue_suggested",
                "draft_span": {"start": 0, "end": 5, "quote": "draft"},
                "source_span": {"start": 0, "end": 6, "quote": "source"},
            },
        },
    )
    assert conflict_display["display_category"] == "no_anomaly_flagged"
    assert conflict_display["tier1_projection"]["tier1_status"] == "FAIL"
    assert conflict_display["tier1_projection"]["ai_conflict_with_tier1_rejection"] is True
    assert conflict_display["tier1_override_permitted"] is False


def test_revision_invalidation_originates_from_word_reimport_with_zero_carryover() -> None:
    p1_old = IndexedParagraph(ordinal=1, text="Pièce 1, PDF p. 1 : « Total dû : 1.200,00 EUR. »")
    p2_old = IndexedParagraph(ordinal=2, text="Clause inchangée sur la compétence territoriale.")
    p3_old = IndexedParagraph(ordinal=3, text="Paragraphe supprimé dans la révision 2.")

    p1_new = IndexedParagraph(ordinal=1, text="Pièce 1, PDF p. 2 : « Total dû : 1.200,00 EUR. »")
    p2_new = IndexedParagraph(ordinal=2, text="Clause inchangée sur la compétence territoriale.")

    old_queue = {
        "claims": [
            {
                "queue_item_id": "lclaim-" + "1" * 32,
                "paragraph_ordinal": 1,
                "paragraph_sha256": p1_old.text_sha256,
                "tier1_context": {"reference_id": "ref-0000", "source_sha256": _SRC_SHA, "tier1_status": "quote_not_found"},
            },
            {
                "queue_item_id": "lclaim-" + "2" * 32,
                "paragraph_ordinal": 2,
                "paragraph_sha256": p2_old.text_sha256,
                "tier1_context": None,
            },
            {
                "queue_item_id": "lclaim-" + "3" * 32,
                "paragraph_ordinal": 3,
                "paragraph_sha256": p3_old.text_sha256,
                "tier1_context": None,
            },
        ]
    }
    ledger = build_revision_invalidation_ledger(
        previous_snapshot_hash=_SNAP,
        previous_brief_id="brief-v1",
        new_snapshot_hash=_SNAP_V2,
        new_brief_id="brief-v2",
        new_draft_sha256="f" * 64,
        new_paragraphs=(p1_new, p2_new),
        new_frozen_report={
            "findings": [{"reference_id": "ref-0000", "source_sha256": _SRC_SHA, "fidelity": "exact_match"}],
            "legal_check": {"rows": []},
        },
        previous_luna_queue=old_queue,
        previous_human_decisions=[
            {"reference_id": "ref-0000", "request_id": "dec-1", "source_sha256": _SRC_SHA, "machine_status": "quote_not_found"}
        ],
    )
    assert ledger["trigger"] == "word_reimport"
    assert ledger["carryover_permitted"] is False
    assert ledger["auto_rerun_triggered"] is False
    assert ledger["explicit_user_action_required"] is True
    assert ledger["summary"]["active_carried_over_count"] == 0

    reasons = {item["paragraph_ordinal"]: item["reason"] for item in ledger["invalidated_luna_items"]}
    assert reasons == {
        1: "paragraph_text_changed",
        2: "unchanged_requires_explicit_rerun",
        3: "paragraph_removed",
    }
    assert all(item["valid_on_new_revision"] is False for item in ledger["invalidated_luna_items"])
    assert ledger["invalidated_human_decisions"][0]["reason"] == "tier1_verdict_changed"


def test_four_compartment_export_keeps_compartments_separate_and_default_docx_unchanged() -> None:
    draft_para = "Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »"
    ref_id = "law-" + "8" * 64
    report = {
        "case_id": "case-1",
        "brief_id": "brief-1",
        "snapshot_hash": _SNAP,
        "coverage": {"detected": 1, "checked": 1, "text_coverage_complete": True},
        "findings": [
            {
                "reference_id": ref_id,
                "finding_kind": "legal",
                "literal": "Article 8.5 du Code civil",
                "identity": "not_assessed",
                "page_mapping": "unmapped",
                "fidelity": "not_assessed",
                "support": "not_assessed",
                "status": "FAIL",
                "reason": "quotation_absent_from_corpus_article_text",
            }
        ],
        "legal_check": {
            "corpus_pack_sha256": "e" * 64,
            "rows": [
                {
                    "reference_id": ref_id,
                    "article": "8.5", "citation": "Article 8.5 du Code civil", "region": "word/document.xml",
                    "start": 0, "end": len("Article 8.5 du Code civil"), "corpus_version": "v1",
                    "status": "FAIL",
                    "reason": "quotation_absent_from_corpus_article_text",
                    "draft_context": draft_para,
                    "draft_context_truncated": False,
                    "article_excerpt": "Hormis les cas où la loi en dispose autrement.",
                    "article_excerpt_truncated": False,
                    "source_sha256": _sha("Hormis les cas où la loi en dispose autrement."),
                }
            ],
        },
        "human_decisions": [],
    }
    snap = DossierReviewSnapshot(
        case_id="case-1",
        brief_id="brief-1",
        snapshot_hash=_SNAP,
        draft_sha256="9" * 64,
        paragraphs=(IndexedParagraph(ordinal=1, text=draft_para),),
        unscanned_parts=(),
        frozen_report=report,
        destination=_DEST,
        model="azure/gpt-6-luna@francecentral",
    )
    queue = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(4),
        pass1_extract=lambda _: {
            "claims": [
                {
                    "paragraph_ordinal": 1,
                    "exact_quote": draft_para,
                    "invoked_reference_raw": "Article 8.5 du Code civil",
                    "claim_kind": "legal_reasoning",
                }
            ]
        },
    )
    stale_queue = {**queue, "snapshot_hash": _SNAP_V2}
    with pytest.raises(ValueError, match="stale or mismatched"):
        build_four_compartment_export(frozen_report=report, luna_queue=stale_queue)

    wrong_ai = {
        "snapshot_hash": _SNAP,
        "reference_id": ref_id,
        "state": "advisory_only",
        "advisory": {"disposition": "no_issue_suggested"},
    }
    exported = build_four_compartment_export(
        frozen_report=report,
        luna_queue=queue,
        decision1_advisories=[wrong_ai],
    )
    assert exported["schema"] == FOUR_COMPARTMENT_SCHEMA
    assert exported["compartment_1_deterministic_engine"]["legal_check"]["rows"][0]["status"] == "FAIL"
    assert len(exported["compartment_2_non_authoritative_ai_leads"]["tier1_rejection_conflicts"]) == 1
    assert exported["compartment_3_human_lawyer_decisions"]["merged_with_ai_opinions"] is False
    assert exported["compartment_4_coverage_and_unexamined"]["analyzed_means_verified"] is False

    md = render_four_compartment_markdown(exported)
    assert "1. Contrôle déterministe du moteur (Tier 1)" in md
    assert "2. Avis IA non décisionnels (Luna / Decision-1)" in md
    assert "3. Décisions humaines enregistrées (avocat)" in md
    assert "4. Couverture & éléments non examinés" in md

    # Existing signed DOCX export remains completely untouched by this PR.
    original = _docx([draft_para])
    exported_docx = annotated_docx(original, report)
    doc = Document(io.BytesIO(exported_docx))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "Article 8.5 du Code civil" in full_text
    assert "Compartment 2" not in full_text


def test_three_arm_benchmark_separates_subsets_tracks_blind_spot_and_blocks_live_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p1, p2, d1_ext, d1_dec = _simulated_ports()
    result = run_three_arm_benchmark(
        builtin_synthetic_fr_nl_cases(),
        call_ceiling=24,
        pass1_extract=p1,
        pass2_omissions=p2,
        decision1_extract=d1_ext,
        decision1_decide=d1_dec,
    )
    assert result["subsets_scored_separately"] is True
    assert set(result["subsets"]) == {"held_out", "regression"}

    ho = result["subsets"]["held_out"]
    assert ho["arm_1_engine_only"]["calls_used"] == 0
    assert ho["arm_2_luna_pass1_decision1"]["omissions_recovered"] == 0
    assert ho["arm_3_luna_two_pass_decision1"]["pass2_unique_omissions_recovered"] == 2
    # Explicitly exposes the selector-blind omission missed by deterministic Pass-2 targeting.
    assert ho["arm_3_luna_two_pass_decision1"]["selector_blind_omissions_total"] == 1
    assert ho["arm_3_luna_two_pass_decision1"]["selector_blind_omissions_missed"] == 1
    assert ho["arm_3_luna_two_pass_decision1"]["false_alerts"] == 0
    assert ho["arm_3_luna_two_pass_decision1"]["tier1_overrides_count"] == 0
    assert ho["pass2_go_no_go"]["make_pass2_systematic_default"] is False
    assert ho["pass2_go_no_go"]["selector_blind_omissions_missed"] == 1

    # Go/No-Go rule keeps Pass 2 on-demand when false alerts exceed recovered omissions.
    no_go = evaluate_pass2_go_no_go(
        arm2_metrics={"false_alerts": 0, "estimated_lawyer_review_seconds": 60},
        arm3_metrics={
            "pass2_unique_omissions_recovered": 1,
            "false_alerts": 3,
            "estimated_lawyer_review_seconds": 400,
            "tier1_overrides_count": 0,
            "selector_blind_omissions_missed": 1,
        },
    )
    assert no_go["recommendation"] == "keep_on_demand_only"

    # CLI simulated run succeeds and writes JSON; live mode refuses without opt-in.
    out_file = tmp_path / "bench.json"
    assert benchmark_main(["--mode", "simulated", "--out", str(out_file)]) == 0
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["schema"] == "caseproof-luna-three-arm-benchmark-v1"

    monkeypatch.delenv("CASEPROOF_LIVE_MULTIPASS_BENCHMARK", raising=False)
    assert benchmark_main(["--mode", "live", "--authorize-billable-calls", "4"]) == 2
