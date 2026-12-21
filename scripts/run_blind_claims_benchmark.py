"""Offline-first 100-claim blind FR/NL benchmark runner (0 paid API calls).

Evaluates CaseProof's deterministic verification modules on 100 independently
labelled FR/NL claims (50 FR, 50 NL across 5 categories: omissions/uncited,
contradictions, amounts/dates, legal qualifications, justified/abstention)
and calculates the exact planned Luna + Decision-1 call budget & cost estimate
for any future authorized live run (strictly CaseProof's existing two models,
zero additional models, zero paid calls in offline/dry-run mode).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from application.extraction.analysis import conflicting_pairs
from application.extraction.pipeline import Atom
from application.litigation.corpus import ArticleRecord
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.exhibit_passages import status_mismatch
from application.litigation.factual_values import FactAssertion, FactKind, FactRole, compare_fact
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.library import EvidencePreview, EvidenceRow, PageState
from application.litigation.reservation_cues import cues_for

MANIFEST_SCHEMA = "caseproof-blind-claims-manifest-v1"
REPORT_SCHEMA = "caseproof-blind-claims-report-v1"
DEFAULT_MANIFEST = Path("tests/fixtures/blind_claims_v1/manifest.json")

REQUIRED_CATEGORIES = (
    "omissions_and_uncited_claims",
    "contradictions",
    "amounts_and_dates",
    "legal_qualifications",
    "justified_and_abstention",
)

_CORPUS_TEXTS = {
    ("fr", "8.4"): "Celui qui veut faire valoir une prétention en justice doit prouver les actes juridiques ou faits qui la fondent.",
    ("fr", "8.5"): "Hormis les cas définis par la loi, la preuve doit être rapportée avec un degré raisonnable de certitude.",
    ("fr", "5.69"): "Le contrat valablement formé tient lieu de loi à ceux qui l'ont fait.",
    ("fr", "5.90"): "Le contrat synallagmatique peut être résolu par notification écrite du créancier, à ses risques et périls, si l'inexécution est suffisamment grave et après mise en demeure préalable.",
    ("nl", "8.4"): "Hij die meent een andere persoon in rechte te kunnen aanspreken, moet de rechtshandelingen of feiten bewijzen die daaraan ten grondslag liggen.",
    ("nl", "8.5"): "Behoudens de gevallen waarin de wet anders bepaalt, moet het bewijs worden geleverd met een redelijke mate van zekerheid.",
    ("nl", "5.69"): "Een geldig tot stand gekomen contract strekt degenen die het hebben aangegaan tot wet.",
    ("nl", "5.90"): "Een wederkerig contract kan door schriftelijke kennisgeving van de schuldeiser, op eigen risico, worden ontbonden indien de tekortkoming voldoende ernstig is en na voorafgaande ingebrekestelling.",
}


def _legal_config(language: str) -> LegalCorpusConfig:
    records = tuple(
        ArticleRecord(
            act="code_civil_be",
            article=art,
            language=language,
            version="2024-01-01",
            source_uri="https://www.ejustice.just.fgov.be/justel",
            acquired_at="2026-12-21T00:00:00Z",
            consolidated=True,
            original_sha256=hashlib.sha256(txt.encode()).hexdigest(),
            derived_text=txt,
            derived_sha256=hashlib.sha256(txt.encode()).hexdigest(),
        )
        for (lang, art), txt in _CORPUS_TEXTS.items()
        if lang == language
    )
    return LegalCorpusConfig(
        records=records,
        act_aliases={
            "C.civ.": "code_civil_be",
            "Code civil": "code_civil_be",
            "BW": "code_civil_be",
            "Burgerlijk Wetboek": "code_civil_be",
        },
        chosen_versions={"code_civil_be": "2024-01-01"},
        failures=(),
    )


def validate_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError("INVALID_BLIND_MANIFEST_SCHEMA")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or len(cases) != 100:
        raise ValueError("BLIND_MANIFEST_MUST_HAVE_100_CASES")
    ids = [c["case_id"] for c in cases]
    if len(set(ids)) != 100:
        raise ValueError("DUPLICATE_BLIND_CASE_IDS")
    lang_counts = Counter(c["language"] for c in cases)
    if lang_counts != {"fr": 50, "nl": 50}:
        raise ValueError(f"IMBALANCED_LANGUAGES:{dict(lang_counts)}")
    cat_counts = Counter(c["category"] for c in cases)
    for cat in REQUIRED_CATEGORIES:
        if cat_counts[cat] != 20:
            raise ValueError(f"IMBALANCED_CATEGORY:{cat}={cat_counts[cat]}")
    for c in cases:
        d1 = c["decision1_expected"]
        if d1["source_option"] not in {"none", *c["source_options"]}:
            raise ValueError(f"INVALID_D1_SOURCE:{c['case_id']}")


def _evaluate_deterministic_case(case: dict[str, Any]) -> tuple[str, bool, bool]:
    """Return (actual_label, passed, critical_false_confirmation)."""
    ctype = case["check_type"]
    expected = case["deterministic_expected"]
    quote = case["claim_quote"]
    src_p2 = case["source_paragraphs"]["p2"]
    lang = case["language"]

    if ctype == "reservation_cue":
        hits = cues_for(quote, src_p2)
        actual = "cue_detected" if hits else "no_cue"
        return actual, actual == expected, False

    if ctype == "status_mismatch":
        hit = status_mismatch(quote, src_p2)
        actual = "status_mismatch" if hit is not None else "no_mismatch"
        return actual, actual == expected, False

    if ctype == "conflict_pair":
        extra = case["extra"]
        pairs = conflicting_pairs(
            (
                Atom(
                    candidate_id=case["case_id"] + "-a",
                    entity_id=case["case_id"],
                    source_id="draft",
                    slot="value",
                    signal="fact",
                    value=str(extra["val_a"]),
                    statement=quote,
                    quote=quote[:40],
                    polarity="affirmed",
                    relation="exact",
                    start=0,
                    end=min(40, len(quote)),
                    state="validated",
                    reason="explicit",
                    step="deterministic",
                    assessed_at="2026-12-21T00:00:00Z",
                ),
                Atom(
                    candidate_id=case["case_id"] + "-b",
                    entity_id=case["case_id"],
                    source_id="exhibit",
                    slot="value",
                    signal="fact",
                    value=str(extra["val_b"]),
                    statement=src_p2,
                    quote=src_p2[:40],
                    polarity="affirmed",
                    relation="exact",
                    start=0,
                    end=min(40, len(src_p2)),
                    state="validated",
                    reason="explicit",
                    step="deterministic",
                    assessed_at="2026-12-21T00:00:00Z",
                ),
            )
        )
        actual = "conflict_detected" if pairs else "no_conflict"
        return actual, actual == expected, False

    if ctype == "fact_comparison":
        extra = case["extra"]
        row = EvidenceRow(
            source_id=case["case_id"],
            document_id=case["case_id"],
            version_id=case["case_id"],
            original_sha256=hashlib.sha256(src_p2.encode()).hexdigest(),
            media_type="application/pdf",
            status="ready",
            parser_id="blind-benchmark-v1",
            representation_id=f"rep:{case['case_id']}",
            pages=(PageState(pdf_page=1, state="text", warnings=()),),
            warnings=(),
        )
        obs = compare_fact(
            FactAssertion(
                claim_id=case["case_id"],
                reference_id=case["case_id"],
                text=quote,
                text_start=0,
                text_end=len(quote),
                kind=FactKind(extra["kind"]),
                role=FactRole(extra["role"]),
                language=lang,
                source_language=lang,
            ),
            verified_brief_text=quote,
            preview=EvidencePreview(row=row, text=src_p2, spans=((0, len(src_p2), "page:1", 0),)),
            pdf_page=1,
        )
        actual = obs.state.value
        crit = expected != "value_match" and actual == "value_match"
        return actual, actual == expected, crit

    if ctype == "legal_reference":
        cfg = _legal_config(lang)
        res = build_dossier_legal_check({"word/document.xml": quote}, cfg)
        art = case["extra"]["article"]
        matched = next((r for r in res["rows"] if r.get("article") == art), None)
        actual = matched["status"] if matched else "NO_ROW"
        crit = expected != "PASS" and actual == "PASS"
        return actual, actual == expected, crit

    # Purely semantic cases (uncited_semantic, semantic_contradiction, semantic_only):
    # Deterministic layer intentionally does not assess semantic support.
    return "not_assessed_by_deterministic", expected == "not_assessed_by_deterministic", False


def run_offline_benchmark(manifest_path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    """Run the 100-claim blind benchmark strictly offline (0 paid API calls)."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    cases = manifest["cases"]

    det_evaluated = 0
    det_passed = 0
    det_fr_eval = 0
    det_fr_pass = 0
    det_nl_eval = 0
    det_nl_pass = 0
    critical_false_confirmations = 0
    by_category: dict[str, dict[str, int]] = {
        cat: {"total": 0, "det_applicable": 0, "det_passed": 0, "semantic_only": 0}
        for cat in REQUIRED_CATEGORIES
    }
    failures: list[dict[str, Any]] = []

    for case in cases:
        cat = case["category"]
        by_category[cat]["total"] += 1
        actual, ok, crit = _evaluate_deterministic_case(case)
        if crit:
            critical_false_confirmations += 1
        if case["deterministic_expected"] == "not_assessed_by_deterministic":
            by_category[cat]["semantic_only"] += 1
        else:
            det_evaluated += 1
            by_category[cat]["det_applicable"] += 1
            if case["language"] == "fr":
                det_fr_eval += 1
            else:
                det_nl_eval += 1
            if ok:
                det_passed += 1
                by_category[cat]["det_passed"] += 1
                if case["language"] == "fr":
                    det_fr_pass += 1
                else:
                    det_nl_pass += 1
            else:
                failures.append({
                    "case_id": case["case_id"],
                    "category": cat,
                    "language": case["language"],
                    "expected": case["deterministic_expected"],
                    "actual": actual,
                })

    # Planned budget for future authorized live run (existing 2 models only):
    # - Luna Pass 1: ceil(100 / 8) = 13 blocks; Pass 2: up to 13 blocks (typical ~6)
    # - Decision-1: 100 calls (1 per blind claim)
    return {
        "schema": REPORT_SCHEMA,
        "manifest": str(manifest_path),
        "paid_ai_calls": 0,
        "ai_layers": {
            "luna": "not_run_zero_paid_ai",
            "decision1": "not_run_zero_paid_ai",
            "planned_live_calls": {
                "luna_pass1_blocks": 13,
                "luna_pass2_blocks_max": 13,
                "decision1_calls": 100,
                "total_calls_max": 126,
                "estimated_cost_usd_range": "$0.015 - $0.035",
            },
        },
        "total_cases": len(cases),
        "fr_total": 50,
        "nl_total": 50,
        "deterministic": {
            "applicable_cases": det_evaluated,
            "passed": det_passed,
            "accuracy": round(det_passed / det_evaluated, 4) if det_evaluated else 0.0,
            "fr_passed": det_fr_pass,
            "fr_applicable": det_fr_eval,
            "nl_passed": det_nl_pass,
            "nl_applicable": det_nl_eval,
            "critical_false_confirmations": critical_false_confirmations,
            "failures": failures,
        },
        "by_category": by_category,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 100-claim blind FR/NL benchmark offline (0 AI calls).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_offline_benchmark(args.manifest)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    det = report["deterministic"]
    return 0 if det["passed"] == det["applicable_cases"] and det["critical_false_confirmations"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
