"""Permanent CI gate tests for the optional Luna multi-pass orchestrator.

Covers all four mandatory merge gates:
1. Hard server-side call cap under concurrency (2 callers, 1 slot -> strictly 1 call)
   and zero refund on timeout/error.
2. Honest per-paragraph coverage ("analyzed_by_luna" / "not_examined" /
   "analysis_interrupted"), remaining paragraphs stay "not_examined" after budget
   exhaustion or provider failure.
3. Permanent regression for the fabricated FR Art. 8.5 benchmark citation: even if
   Decision-1 wrongly returns ``no_issue_suggested``, the deterministic engine's
   ``FAIL`` verdict stays visible, unchanged, and non-overridable forever.
4. Separate Pass-2 measurement, targeted omission sweep (no re-voting), deduplication,
   anti-hallucination anchor checks, and zero-raw-text SEC-07 manifest.
"""

from __future__ import annotations

import copy
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.legal_model_pipeline import run_legal_review
from application.litigation.legal_model_review import LegalReviewInput
from application.litigation.legal_references import load_corpus_config
from application.litigation.luna_multipass_orchestrator import (
    MAX_PARAGRAPH_CHARS,
    AtomicCallBudget,
    DossierReviewSnapshot,
    IndexedParagraph,
    MultipassBudget,
    combine_tier1_and_ai_advisory,
    run_luna_multipass_review,
)
from tests.test_legal_reference_adversarial import corpus

_SNAP = "a" * 64
_DRAFT_SHA = "b" * 64
_DEST = "Requesty EU / Azure France Central"
_MODEL = "azure/gpt-6-luna@francecentral"


def _snapshot(
    paragraphs: list[str],
    *,
    frozen_report: dict[str, Any] | None = None,
    unscanned: tuple[str, ...] = (),
) -> DossierReviewSnapshot:
    indexed = tuple(IndexedParagraph(ordinal=i, text=t, region_start=sum(len(v) + 1 for v in paragraphs[: i - 1]))
                    for i, t in enumerate(paragraphs, 1))
    report = frozen_report if frozen_report is not None else {"findings": [], "legal_check": {"rows": []}}
    return DossierReviewSnapshot(
        case_id=report.get("case_id", "case-1"),
        brief_id=report.get("brief_id", "brief-1"),
        snapshot_hash=_SNAP,
        draft_sha256=_DRAFT_SHA,
        paragraphs=indexed,
        unscanned_parts=unscanned,
        frozen_report=report,
        destination=_DEST,
        model=_MODEL,
    )


def test_gate1_atomic_budget_concurrent_two_calls_one_remaining_slot() -> None:
    """Gate 1: two concurrent callers with 1 remaining slot -> strictly 1 external call."""
    shared_budget = AtomicCallBudget(max_calls_total=1)
    barrier = threading.Barrier(2)
    dispatched = 0
    dispatch_lock = threading.Lock()

    def pass1(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal dispatched
        with dispatch_lock:
            dispatched += 1
        para = payload["paragraphs"][0]
        return {
            "claims": [
                {
                    "paragraph_ordinal": para["ordinal"],
                    "exact_quote": para["text"],
                    "invoked_reference_raw": None,
                    "claim_kind": "factual",
                }
            ]
        }

    snap = _snapshot(["Le contrat a été résilié le 12 mars 2025 sans mise en demeure préalable."])

    def worker() -> dict[str, Any]:
        barrier.wait(timeout=5)
        return run_luna_multipass_review(
            snap,
            budget=MultipassBudget(max_calls_total=1, max_pass1_calls=1, max_pass2_calls=0, enable_pass2=False),
            call_budget=shared_budget,
            pass1_extract=pass1,
            pass2_omissions=None,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(worker)
        f2 = pool.submit(worker)
        r1, r2 = f1.result(timeout=5), f2.result(timeout=5)

    assert dispatched == 1
    assert shared_budget.snapshot()["used"] == 1
    assert shared_budget.snapshot()["remaining"] == 0
    assert shared_budget.snapshot()["denied"] == 1

    calls = sorted([r1["metrics"]["pass1_calls_used"], r2["metrics"]["pass1_calls_used"]])
    assert calls == [0, 1]
    denied_result = r1 if r1["metrics"]["pass1_calls_used"] == 0 else r2
    assert denied_result["coverage"]["analyzed_by_luna_count"] == 0
    assert denied_result["coverage"]["not_examined_count"] == 1
    assert denied_result["coverage"]["paragraphs"][0]["state"] == "not_examined"
    assert denied_result["coverage"]["paragraphs"][0]["pass1_status"] == "skipped_budget"


def test_gate1_timeout_after_dispatch_never_refunds_budget_slot() -> None:
    """Gate 1: a timeout after external dispatch must NEVER return the slot to the pool."""
    shared_budget = AtomicCallBudget(max_calls_total=1)
    attempts = 0

    def timeout_provider(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        raise TimeoutError("simulated provider timeout after send")

    snap = _snapshot(["Le défendeur reste redevable de 1.200,00 EUR selon le décompte."])
    first = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(max_calls_total=1, max_pass1_calls=1, max_pass2_calls=0, enable_pass2=False),
        call_budget=shared_budget,
        pass1_extract=timeout_provider,
    )
    assert attempts == 1
    assert shared_budget.snapshot()["used"] == 1
    assert shared_budget.snapshot()["remaining"] == 0
    assert first["coverage"]["analysis_interrupted_count"] == 1
    assert first["coverage"]["paragraphs"][0]["state"] == "analysis_interrupted"

    # A second run (or retry/fallback attempt) against the same budget must NOT dispatch.
    second = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(max_calls_total=1, max_pass1_calls=1, max_pass2_calls=0, enable_pass2=False),
        call_budget=shared_budget,
        pass1_extract=timeout_provider,
    )
    assert attempts == 1
    assert shared_budget.snapshot()["denied"] == 1
    assert second["coverage"]["not_examined_count"] == 1
    assert second["coverage"]["paragraphs"][0]["state"] == "not_examined"
    assert second["coverage"]["paragraphs"][0]["pass1_status"] == "skipped_budget"


def test_gate2_provider_failure_mid_run_leaves_remaining_paragraphs_not_examined() -> None:
    """Gate 2: failure on block 2/4 keeps block 1 analyzed_by_luna and blocks 3-4 not_examined."""
    paragraphs = [f"Paragraphe {i} contenant une affirmation matérielle distincte." for i in range(1, 5)]
    report = {"findings": [{"reference_id": "ref-0000", "fidelity": "quote_not_found"}], "legal_check": {"rows": []}}
    report_before = copy.deepcopy(report)
    snap = _snapshot(paragraphs, frozen_report=report, unscanned=("word/header1.xml",))
    seen_blocks = 0

    def flaky_pass1(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal seen_blocks
        seen_blocks += 1
        if seen_blocks == 2:
            raise RuntimeError("502 upstream gateway error")
        para = payload["paragraphs"][0]
        return {
            "claims": [
                {
                    "paragraph_ordinal": para["ordinal"],
                    "exact_quote": para["text"],
                    "invoked_reference_raw": None,
                    "claim_kind": "factual",
                }
            ]
        }

    result = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(
            max_calls_total=8,
            max_pass1_calls=4,
            max_pass2_calls=4,
            max_block_paragraphs=1,
            enable_pass2=True,
        ),
        call_budget=AtomicCallBudget(8),
        pass1_extract=flaky_pass1,
        pass2_omissions=lambda _: {"claims": []},
    )

    assert report == report_before
    assert seen_blocks == 2
    cov = result["coverage"]
    assert cov["analyzed_means_verified"] is False
    assert cov["analyzed_by_luna_count"] == 1
    assert cov["analysis_interrupted_count"] == 1
    assert cov["not_examined_count"] == 2
    assert cov["unscanned_docx_parts"] == ["word/header1.xml"]
    states = [p["state"] for p in cov["paragraphs"]]
    assert states == ["analyzed_by_luna", "analysis_interrupted", "not_examined", "not_examined"]
    assert result["metrics"]["pass2_calls_used"] == 0


def test_gate2_oversize_paragraph_never_silently_clipped() -> None:
    snap = _snapshot(["x" * (MAX_PARAGRAPH_CHARS + 50), "Affirmation courte et vérifiable."])
    called_ordinals: list[int] = []

    def pass1(payload: dict[str, Any]) -> dict[str, Any]:
        called_ordinals.extend(p["ordinal"] for p in payload["paragraphs"])
        return {"claims": []}

    result = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(4),
        pass1_extract=pass1,
    )
    assert called_ordinals == [2]
    assert result["coverage"]["paragraphs"][0]["state"] == "not_examined"
    assert result["coverage"]["paragraphs"][0]["pass1_status"] == "skipped_oversize"
    assert result["coverage"]["paragraphs"][1]["state"] == "analyzed_by_luna"


def test_gate3_permanent_fr_article_8_5_fabricated_quote_rejection_survives_no_issue_decision1(
    tmp_path: Path,
) -> None:
    """Gate 3 (PERMANENT CI REGRESSION): fabricated FR Art. 8.5 quotation.

    Even if Decision-1 wrongly clears the fabricated French Article 8.5 quotation
    with ``no_issue_suggested`` (as observed in the live benchmark), the deterministic
    engine's ``FAIL`` rejection MUST remain visible, unchanged, and non-overridable.
    """
    corpus_cfg = load_corpus_config(corpus(tmp_path))
    assert not corpus_cfg.failures
    official_art_8_5 = corpus_cfg.records[0].derived_text
    article_sha = corpus_cfg.records[0].derived_sha256
    pack_sha = corpus_cfg.pack_sha256
    fabricated_draft = "Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »"

    legal_check = build_dossier_legal_check({"word/document.xml": fabricated_draft}, corpus_cfg)
    assert legal_check["status"] == "checked_scope"
    assert len(legal_check["rows"]) == 1
    engine_row = legal_check["rows"][0]
    assert engine_row["status"] == "FAIL"
    assert engine_row["reason"] == "quotation_absent_from_corpus_article_text"

    frozen_report = {
        "case_id": "case-fr-8-5",
        "brief_id": "brief-fr-8-5",
        "snapshot_hash": _SNAP,
        "findings": [
            {
                "reference_id": engine_row["reference_id"],
                "finding_kind": "legal",
                "status": engine_row["status"],
                "reason": engine_row["reason"],
            }
        ],
        "legal_check": legal_check,
    }
    report_before = copy.deepcopy(frozen_report)

    snap = _snapshot([fabricated_draft], frozen_report=frozen_report)
    queue = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(4),
        pass1_extract=lambda _: {
            "claims": [
                {
                    "paragraph_ordinal": 1,
                    "exact_quote": fabricated_draft,
                    "invoked_reference_raw": "Article 8.5 du Code civil",
                    "claim_kind": "legal_reasoning",
                }
            ]
        },
    )

    # 1. Luna never mutates the Tier-1 frozen report and marks the rejection immutable.
    assert frozen_report == report_before
    assert len(queue["claims"]) == 1
    claim = queue["claims"][0]
    assert claim["tier1_override_permitted"] is False
    assert claim["legal_support_verified"] is False
    assert claim["release_authorized"] is False
    assert claim["decision1_eligibility"] == "skipped_tier1_already_caught"
    assert claim["tier1_context"]["tier1_status"] == "FAIL"
    assert claim["tier1_context"]["tier1_reason"] == "quotation_absent_from_corpus_article_text"
    assert claim["tier1_context"]["tier1_rejected_must_remain_visible"] is True

    # 2. Simulate the exact live-benchmark failure where Decision-1 returns no_issue_suggested.
    review_input = LegalReviewInput(
        case_id="case-fr-8-5",
        brief_id="brief-fr-8-5",
        snapshot_hash=_SNAP,
        reference_id=engine_row["reference_id"],
        draft_context=fabricated_draft,
        article_text=official_art_8_5,
        article_text_sha256=article_sha,
        corpus_pack_sha256=pack_sha,
        destination=_DEST,
    )
    decision1_response = run_legal_review(
        review_input,
        extract=lambda d: {"claim_quote": d["draft_context"]},
        decide=lambda _: {"disposition": "no_issue_suggested", "source_option": "p1"},
    )
    assert decision1_response["state"] == "advisory_only"
    assert decision1_response["advisory"]["disposition"] == "no_issue_suggested"

    # 3. Combined projection MUST keep the engine's FAIL visible, unchanged, and non-overridable.
    combined = combine_tier1_and_ai_advisory(
        tier1_finding=engine_row,
        ai_advisory_response=decision1_response,
    )
    assert combined["tier1_status"] == "FAIL"
    assert combined["tier1_reason"] == "quotation_absent_from_corpus_article_text"
    assert combined["tier1_rejected"] is True
    assert combined["tier1_verdict_unchanged"] is True
    assert combined["ai_disposition"] == "no_issue_suggested"
    assert combined["ai_conflict_with_tier1_rejection"] is True
    assert combined["tier1_override_permitted"] is False
    assert combined["legal_support_verified"] is False
    assert combined["release_authorized"] is False
    assert frozen_report == report_before


def test_gate4_pass2_targets_only_omissions_does_not_revote_and_reports_separate_metrics() -> None:
    """Gate 4: Pass 2 skips headings and already-covered clean paragraphs, recovers omissions, merges dupes."""
    p1_heading = "Point 01"
    p2_fully_covered = "Les parties ont conclu un contrat de prestation de services."
    p3_partial_with_reservation = (
        "La facture a été émise, sous réserve d'un acompte de 2.500,00 EUR déjà versé le 10 janvier 2025."
    )
    p4_uncovered_conclusion = "Il en résulte que le défendeur doit payer dans les trente jours."
    snap = _snapshot([p1_heading, p2_fully_covered, p3_partial_with_reservation, p4_uncovered_conclusion])

    pass2_seen_ordinals: list[int] = []

    def pass1(payload: dict[str, Any]) -> dict[str, Any]:
        del payload
        return {
            "claims": [
                {
                    "paragraph_ordinal": 2,
                    "exact_quote": p2_fully_covered,
                    "invoked_reference_raw": None,
                    "claim_kind": "factual",
                },
                {
                    "paragraph_ordinal": 3,
                    "exact_quote": "La facture a été émise",
                    "invoked_reference_raw": None,
                    "claim_kind": "factual",
                },
            ]
        }

    def pass2(payload: dict[str, Any]) -> dict[str, Any]:
        for row in payload["paragraphs"]:
            pass2_seen_ordinals.append(row["ordinal"])
        return {
            "claims": [
                # Duplicate of Pass 1 on paragraph 3 -> must be merged, not duplicated.
                {
                    "paragraph_ordinal": 3,
                    "exact_quote": "La facture a été émise",
                    "invoked_reference_raw": None,
                    "claim_kind": "factual",
                },
                # Genuine omission recovered by Pass 2 on paragraph 3 (reservation + amount + date).
                {
                    "paragraph_ordinal": 3,
                    "exact_quote": "sous réserve d'un acompte de 2.500,00 EUR déjà versé le 10 janvier 2025.",
                    "invoked_reference_raw": None,
                    "claim_kind": "quantified",
                },
                # Genuine uncited dispositive conclusion recovered by Pass 2 on paragraph 4.
                {
                    "paragraph_ordinal": 4,
                    "exact_quote": p4_uncovered_conclusion,
                    "invoked_reference_raw": None,
                    "claim_kind": "dispositive",
                },
            ]
        }

    two_pass = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=True),
        call_budget=AtomicCallBudget(8),
        pass1_extract=pass1,
        pass2_omissions=pass2,
    )

    # Heading (1) and already-covered clean paragraph (2) were NOT sent to Pass 2.
    assert pass2_seen_ordinals == [3, 4]
    assert two_pass["coverage"]["paragraphs"][0]["pass1_status"] == "skipped_heading"
    assert two_pass["coverage"]["paragraphs"][1]["pass2_status"] == "not_targeted"
    assert two_pass["coverage"]["paragraphs"][2]["pass2_status"] == "done"
    assert two_pass["coverage"]["paragraphs"][3]["pass2_status"] == "done"

    metrics = two_pass["metrics"]
    assert metrics["pass1_calls_used"] == 1
    assert metrics["pass2_calls_used"] == 1
    assert metrics["pass1_claims_count"] == 2
    assert metrics["pass2_new_claims_count"] == 2
    assert metrics["pass2_duplicates_merged"] == 1
    # Paragraph 3 Pass-1 fragment omitted the "sous réserve" qualifier in the same paragraph.
    p3_pass1 = next(c for c in two_pass["claims"] if c["paragraph_ordinal"] == 3 and c["discovered_by"] == "pass1")
    assert p3_pass1["quote_omits_paragraph_qualifier"] is True

    # Arm 2 comparison: Pass 1 alone (enable_pass2=False) makes 0 Pass-2 calls.
    one_pass = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(8),
        pass1_extract=pass1,
        pass2_omissions=pass2,
    )
    assert one_pass["metrics"]["pass2_calls_used"] == 0
    assert one_pass["metrics"]["pass2_new_claims_count"] == 0
    assert one_pass["metrics"]["pass1_claims_count"] == 2


def test_anti_hallucination_rejects_invented_ambiguous_and_out_of_block_quotes() -> None:
    snap = _snapshot(["Répété Répété dans la même phrase avec un montant de 500,00 EUR."])

    def hostile_luna(_: dict[str, Any]) -> dict[str, Any]:
        return {
            "claims": [
                # Invented text not in paragraph
                {"paragraph_ordinal": 1, "exact_quote": "Montant payé : 9.999,00 EUR", "claim_kind": "quantified"},
                # Ambiguous repeated token
                {"paragraph_ordinal": 1, "exact_quote": "Répété", "claim_kind": "factual"},
                # Out-of-block ordinal
                {"paragraph_ordinal": 99, "exact_quote": "500,00 EUR", "claim_kind": "quantified"},
                # Unknown claim_kind
                {"paragraph_ordinal": 1, "exact_quote": "500,00 EUR", "claim_kind": "certified_true"},
                # Valid exact anchor
                {"paragraph_ordinal": 1, "exact_quote": "un montant de 500,00 EUR.", "claim_kind": "quantified"},
            ]
        }

    result = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(4),
        pass1_extract=hostile_luna,
    )
    assert len(result["claims"]) == 1
    assert result["claims"][0]["exact_quote"] == "un montant de 500,00 EUR."
    assert result["metrics"]["rejected_unanchored_count"] == 4
    assert result["metrics"]["rejected_reasons"] == {
        "ambiguous_quote_anchor": 1,
        "paragraph_ordinal_out_of_block": 1,
        "quote_not_found_in_paragraph": 1,
        "unknown_claim_kind": 1,
    }


def test_decision1_eligibility_skips_page_mismatch_and_blocks_scan_and_missing_article() -> None:
    p1 = "Pièce 1, PDF p. 1 : « Total dû : 1.200,00 EUR. »"
    p2 = "Pièce 2, PDF p. 1 : « Montant confirmé : 1.200,00 EUR »"
    p3 = "Article 8.999 du Code civil."
    p4 = "Le contrat a été envoyé pour signature sans jamais être retourné."
    frozen = {
        "findings": [
            {
                "reference_id": "ref-0000",
                "finding_kind": "exhibit",
                "literal": "Pièce 1", "region": "word/document.xml", "offsets": {"start": 0, "end": 7},
                "quoted_text": "Total dû : 1.200,00 EUR.",
                "page_mapping": "mapped",
                "pdf_page": 1,
                "fidelity": "quote_not_found",
            },
            {
                "reference_id": "ref-0001",
                "finding_kind": "exhibit",
                "literal": "Pièce 2", "region": "word/document.xml",
                "offsets": {"start": len(p1) + 1, "end": len(p1) + 8},
                "quoted_text": "Montant confirmé : 1.200,00 EUR",
                "page_mapping": "mapped",
                "pdf_page": 1,
                "fidelity": "ocr_unreliable",
                "visual_assessment": {"state": "ocr_unreliable", "reason": "scan_without_independent_text_layer"},
            },
        ],
        "legal_check": {
            "rows": [
                {
                    "reference_id": "law-" + "1" * 64,
                    "article": "8.999",
                    "status": "UNVERIFIED",
                    "reason": "article_absent_from_chosen_corpus",
                    "draft_context": p3,
                    "draft_context_truncated": False,
                    "article_excerpt": None,
                    "article_excerpt_truncated": None,
                    "source_sha256": None,
                }
            ]
        },
    }
    snap = _snapshot([p1, p2, p3, p4], frozen_report=frozen)
    result = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(4),
        pass1_extract=lambda _: {
            "claims": [
                {"paragraph_ordinal": 1, "exact_quote": p1, "invoked_reference_raw": "Pièce 1", "claim_kind": "quantified"},
                {"paragraph_ordinal": 2, "exact_quote": p2, "invoked_reference_raw": "Pièce 2", "claim_kind": "quantified"},
                {"paragraph_ordinal": 3, "exact_quote": p3, "invoked_reference_raw": "Article 8.999", "claim_kind": "legal_reasoning"},
                {"paragraph_ordinal": 4, "exact_quote": p4, "invoked_reference_raw": None, "claim_kind": "factual"},
            ]
        },
    )
    by_ord = {c["paragraph_ordinal"]: c["decision1_eligibility"] for c in result["claims"]}
    assert by_ord == {
        1: "skipped_tier1_already_caught",
        2: "blocked_unreliable_source",
        3: "blocked_no_verified_source",
        4: "uncited_claim_human_review",
    }


def test_transmission_manifest_contains_zero_raw_client_text() -> None:
    """SEC-07: transmission manifest must never retain raw pleading text."""
    sentinel = "CONFIDENTIAL_CLIENT_SENTINEL_9941"
    snap = _snapshot([f"Le client {sentinel} réclame 4.500,00 EUR."])
    result = run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(4),
        pass1_extract=lambda _: {"claims": []},
    )
    manifest_json = json.dumps(result["transmission_manifest"])
    assert sentinel not in manifest_json
    assert len(result["transmission_manifest"]) == 1
    assert result["transmission_manifest"][0]["outcome"] == "ok"


def test_structural_labels_stay_visible_without_any_provider_call() -> None:
    def unexpected(_: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError("structural label sent to provider")

    result = run_luna_multipass_review(
        _snapshot(["Point 1", "Punt 2.", "Chapitre 3", "Hoofdstuk 4"]),
        budget=MultipassBudget(enable_pass2=True),
        call_budget=AtomicCallBudget(4),
        pass1_extract=unexpected,
        pass2_omissions=unexpected,
    )
    assert result["metrics"]["total_calls_used"] == 0
    assert result["coverage"]["not_examined_count"] == 4


def test_dutch_conditions_are_not_silently_removed_from_claims() -> None:
    for condition in ("mits", "in zoverre", "voor zover"):
        prefix = "De betaling is verschuldigd"
        text = f"{prefix} {condition} de levering is aanvaard."
        result = run_luna_multipass_review(
            _snapshot([text]),
            budget=MultipassBudget(enable_pass2=False),
            call_budget=AtomicCallBudget(1),
            pass1_extract=lambda _: {"claims": [
                {"paragraph_ordinal": 1, "exact_quote": "De betaling is verschuldigd", "claim_kind": "factual"}
            ]},
        )
        assert result["claims"][0]["quote_omits_paragraph_qualifier"] is True
