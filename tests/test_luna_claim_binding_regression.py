"""Frozen Word occurrence → source → immutable queue identity. No external model or account."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.legal_references import load_corpus_config
from application.litigation.luna_multipass_orchestrator import (
    AtomicCallBudget,
    DossierReviewSnapshot,
    IndexedParagraph,
    MultipassBudget,
    anchored_claim_id,
    run_luna_multipass_review,
)
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_legal_reference_adversarial import corpus

PART = "word/document.xml"


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _run(
    paragraph: IndexedParagraph,
    report: dict[str, Any],
    proposals: list[tuple[str, str | None]],
    *,
    pass2: list[tuple[str, str | None]] | None = None,
) -> dict[str, Any]:
    report = {"case_id": "case", "brief_id": "brief", "snapshot_hash": "a" * 64, **report}
    snap = DossierReviewSnapshot(
        "case", "brief", "a" * 64, "b" * 64, (paragraph,), (), report, "local", "stub"
    )

    def items(rows: list[tuple[str, str | None]]) -> dict[str, Any]:
        return {
            "claims": [
                {
                    "exact_quote": q,
                    "invoked_reference_raw": ref,
                    "paragraph_ordinal": paragraph.ordinal,
                    "claim_kind": "quantified",
                }
                for q, ref in rows
            ]
        }

    return run_luna_multipass_review(
        snap,
        budget=MultipassBudget(enable_pass2=pass2 is not None),
        call_budget=AtomicCallBudget(2),
        pass1_extract=lambda _: items(proposals),
        pass2_omissions=(lambda _: items(pass2 or [])) if pass2 is not None else None,
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_two_articles_on_same_word_paragraph_bind_selected_occurrence_only(
    tmp_path: Path, reverse: bool
) -> None:
    raw = docx_without_custom_xml(["Préambule.", "Article 8.4 du Code civil. Article 8.5 du Code civil."])
    regions = {r.part: r.text for r in extract_docx_text_regions(raw, include_paragraphs=True).regions}
    text = regions[PART].split("\n")[-1]
    para = IndexedParagraph(2, text, region_start=regions[PART].rindex(text))
    legal = build_dossier_legal_check(regions, load_corpus_config(corpus(tmp_path)))
    findings = reviewable_legal_findings(legal, regions)
    by_article = {r["article"]: r for r in legal["rows"]}
    assert set(by_article) == {"8.4", "8.5"}
    if reverse:
        legal["rows"].reverse()
    result = _run(
        para,
        {"legal_check": legal, "findings": findings},
        [
            ("Article 8.5 du Code civil.", "Article 8.5"),
            ("Article 8.4 du Code civil.", "Article 8.4"),
            (text, None),
            ("Article 8.4 du Code civil.", "Article 8.5"),
        ],
    )
    claims = {
        r["invoked_reference_raw"]: r
        for r in result["claims"]
        if r["exact_quote"] != "Article 8.4 du Code civil."
    }
    correct = claims["Article 8.5"]
    assert correct["tier1_context"]["reference_id"] == by_article["8.5"]["reference_id"]
    assert correct["decision1_eligibility"] == "skipped_tier1_already_caught"
    assert correct["tier1_context"]["corpus_pack_sha256"] == legal["corpus_pack_sha256"]
    assert claims[None]["decision1_eligibility"] == "uncited_claim_human_review"
    wrong = next(
        r
        for r in result["claims"]
        if r["exact_quote"].startswith("Article 8.4") and r["invoked_reference_raw"] == "Article 8.5"
    )
    assert (
        wrong["decision1_eligibility"] == "blocked_no_verified_source"
        and wrong["tier1_context"]["reference_id"] is None
    )
    absent = next(r for r in result["claims"] if r["invoked_reference_raw"] == "Article 8.4")
    assert absent["tier1_context"]["reference_id"] == by_article["8.4"]["reference_id"]
    assert absent["decision1_eligibility"] == "blocked_no_verified_source"


def _exhibits(text: str, literals: tuple[str, ...], *, base: int = 0) -> dict[str, Any]:
    findings, sources = [], []
    for literal in literals:
        offset = base + text.index(literal)
        version = "version-" + literal
        digest = _sha(version)
        findings.append(
            {
                "reference_id": "ref-" + literal,
                "literal": literal,
                "region": PART,
                "offsets": {"start": offset, "end": offset + len(literal)},
                "identity": "resolved",
                "source_sha256": digest,
                "version_id": version,
                "source_text_context_partial": False,
                "source_text_context": "Source " + literal,
                "fidelity": "exact_match",
                "page_mapping": "mapped",
                "pdf_page": 2,
                "visual_assessment": {"state": "not_assessed"},
                "quoted_text": "même texte",
            }
        )
        sources.append(
            {
                "version_id": version,
                "sha256": digest,
                "filename": "exhibit.pdf",
                "page_count": 3,
                "role": "exhibit",
            }
        )
    return {"findings": findings, "sources": sources, "legal_check": {"rows": []}}


@pytest.mark.parametrize("label", ["Pièce", "Stuk"])
@pytest.mark.parametrize("reverse", [False, True])
def test_piece_1_does_not_bind_piece_10_even_with_same_quote(label: str, reverse: bool) -> None:
    one, ten = label + " 1", label + " 10"
    text = f"{one}: même texte; {ten}: même texte."
    report = _exhibits(text, (one, ten))
    if reverse:
        report["findings"].reverse()
    q = _run(IndexedParagraph(1, text), report, [(ten + ": même texte.", ten), (ten + ": même texte.", one)])
    by_ref = {r["invoked_reference_raw"]: r for r in q["claims"]}
    assert by_ref[ten]["decision1_eligibility"] == "eligible_on_selection"
    assert by_ref[ten]["tier1_context"]["version_id"] == "version-" + ten
    assert by_ref[ten]["tier1_context"]["source_text_sha256"] == _sha("Source " + ten)
    assert by_ref[one]["decision1_eligibility"] == "blocked_no_verified_source"
    assert by_ref[one]["tier1_context"]["reference_id"] is None


@pytest.mark.parametrize(
    "bad",
    ["duplicate", "wrong_offset", "other_region", "unknown_position", "missing_pin", "unmapped_version"],
)
def test_missing_or_ambiguous_evidence_is_never_eligible(bad: str) -> None:
    text = "Pièce 10: même texte."
    paragraph = IndexedParagraph(4, text, region_start=32)
    report = _exhibits(text, ("Pièce 10",), base=32)
    row = report["findings"][0]
    if bad == "duplicate":
        report["findings"].append(dict(row))
    elif bad == "wrong_offset":
        row["offsets"] = {"start": 10, "end": 18}
    elif bad == "other_region":
        row["region"] = "word/footer.xml"
    elif bad == "unknown_position":
        paragraph = IndexedParagraph(4, text)
    elif bad == "missing_pin":
        row.pop("source_sha256")
    else:
        report["sources"][0]["version_id"] = "other"
    claim = _run(paragraph, report, [(text, "Pièce 10")])["claims"][0]
    assert claim["decision1_eligibility"] == "blocked_no_verified_source"


@pytest.mark.parametrize("suffix", ["50 €.", "5 %."])
def test_pass2_wider_claim_gets_new_pinned_identity_not_old_selection(suffix: str) -> None:
    head = "Pièce 1: principal"
    text = head + "; Pièce 10: " + suffix
    para = IndexedParagraph(1, text)
    report = _exhibits(text, ("Pièce 1", "Pièce 10"))
    original = _run(para, report, [(head, "Pièce 1")])["claims"][0]
    run = _run(para, report, [(head, "Pièce 1")], pass2=[(head, "Pièce 1"), (text, "Pièce 10")])
    assert run["metrics"]["pass2_calls_used"] == 1
    assert run["metrics"]["pass2_duplicates_merged"] == 1
    old, new = run["claims"]
    assert old == original
    assert new["queue_item_id"] != old["queue_item_id"]
    assert new["tier1_context"]["reference_id"] == "ref-Pièce 10"
    assert new["discovered_by"] == "pass2_omission_recovery"
    for row in (old, new):
        assert row["queue_item_id"] == anchored_claim_id(
            case_id="case", brief_id="brief", draft_sha256="b" * 64, claim=row
        )
    report["sources"][1]["sha256"] = report["findings"][1]["source_sha256"] = _sha("replacement")
    changed = _run(para, report, [(text, "Pièce 10")])["claims"][0]
    assert changed["queue_item_id"] != new["queue_item_id"]


def test_provider_gets_only_selected_source_bound_assertion(tmp_path: Path) -> None:
    from application.litigation.targeted_decision1_policy import (
        TargetedDecision1Config,
        run_targeted_decision1,
    )

    intro = "Une affirmation distincte et privée. "
    selected = "Article 8.5 du Code civil : la preuve serait donc suffisante."
    text = intro + selected
    legal = build_dossier_legal_check({PART: text}, load_corpus_config(corpus(tmp_path)))
    report = {
        "case_id": "case",
        "brief_id": "brief",
        "snapshot_hash": "a" * 64,
        "legal_check": legal,
        "findings": reviewable_legal_findings(legal, {PART: text}),
    }
    queue = run_luna_multipass_review(
        DossierReviewSnapshot(
            "case", "brief", "a" * 64, "b" * 64, (IndexedParagraph(1, text),), (), report, "local", "stub"
        ),
        budget=MultipassBudget(enable_pass2=False),
        call_budget=AtomicCallBudget(1),
        pass1_extract=lambda _: {
            "claims": [
                {
                    "paragraph_ordinal": 1,
                    "exact_quote": selected,
                    "invoked_reference_raw": "Article 8.5",
                    "claim_kind": "legal_reasoning",
                }
            ]
        },
    )
    sent: list[str] = []

    def extract(data: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError("an anchored selection must not be re-extracted")

    def decide(data: dict[str, Any]) -> dict[str, Any]:
        sent.append(data["draft_claim"])
        assert intro.strip() not in str(data)
        return {"disposition": "no_issue_suggested", "source_option": "p1"}

    def run() -> dict[str, Any]:
        return run_targeted_decision1(
            queue=queue,
            frozen_report=report,
            config=TargetedDecision1Config(enable_targeted_decision1=True),
            call_budget=AtomicCallBudget(2),
            extract=extract,
            decide=decide,
        )

    assert run()["evaluated_count"] == 1
    assert sent == [selected]
    for key, value in (("exact_quote", text), ("start", 0), ("queue_item_id", "lclaim-" + "0" * 32)):
        original = queue["claims"][0][key]
        queue["claims"][0][key] = value
        assert run()["evaluated_count"] == 0
        queue["claims"][0][key] = original
    report["snapshot_hash"] = "d" * 64
    assert run()["evaluated_count"] == 0
    assert sent == [selected]


def test_wrong_report_revision_is_rejected_before_provider_dispatch() -> None:
    with pytest.raises(ValueError, match="frozen report scope mismatch"):
        _run(IndexedParagraph(1, "Pièce 10"), {"snapshot_hash": "e" * 64}, [("Pièce 10", "Pièce 10")])


@pytest.mark.parametrize(
    "requested_space,physical,label,eligible",
    [
        ("pdf", 2, "2", True),
        ("printed", 2, "2", False),
        ("pdf", 1, "2", False),
        ("pdf", 2, "1", False),
    ],
)
def test_invoked_exhibit_plus_declared_pdf_locator(
    requested_space: str, physical: int, label: str, eligible: bool
) -> None:
    invoked = "Pièce 10, PDF p. 2"
    quote = invoked + " : montant payé."
    report = _exhibits(quote, ("Pièce 10",))
    report["findings"][0].update(
        requested_page={"space": requested_space, "label": label, "kind": "single"}, pdf_page=physical
    )
    item = _run(IndexedParagraph(1, quote), report, [(quote, invoked)])["claims"][0]
    assert (item["decision1_eligibility"] == "eligible_on_selection") is eligible


@pytest.mark.parametrize("label", ["Pièce 1", "Stuk 1"])
def test_locator_alone_keeps_source_but_requires_no_opinion(label: str) -> None:
    report = _exhibits(label, (label,))
    item = _run(IndexedParagraph(1, label), report, [(label, label)])["claims"][0]
    assert item["tier1_context"]["version_id"] == "version-" + label
    assert item["decision1_eligibility"] == "skipped_tier1_already_caught"
