"""CaseProof deterministic FR/NL accuracy benchmark harness (v1).

Executes independently authored synthetic Belgian litigation verification cases
against the REAL deterministic CaseProof modules at $0 API cost (zero network,
zero LLM calls, zero mocks, zero expected answers produced by the engine).

Measures each layer separately:
  - Deterministic engine (overall, FR vs NL parity, 10 categories, exact denominators)
  - Correction & recheck consistency (explain_finding_drift)
  - Export fidelity (render_dossier_export JSON/Markdown + annotated_docx round-trip)
  - Luna & Decision-1 (explicitly marked not_run_zero_paid_ai)

Usage:
    python -m scripts.run_accuracy_benchmark \
        --json-out /tmp/accuracy_baseline.json \
        --md-out /tmp/accuracy_baseline.md
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from application.extraction.analysis import conflicting_pairs, reconcile_facts
from application.extraction.pipeline import Atom
from application.litigation.corpus import ArticleRecord, CorpusError, check_derived_binding
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.exhibit_passages import status_mismatch
from application.litigation.factual_values import (
    FactAssertion,
    FactKind,
    FactRole,
    compare_fact,
)
from application.litigation.finding_drift import explain_finding_drift
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.library import EvidencePreview, EvidenceRow
from application.litigation.paraphrase_guard import guard_paraphrase
from application.litigation.report_projection import render_dossier_export
from application.litigation.reservation_cues import cues_for
from application.litigation.suitability_review import SuitabilityConfig, evaluate_suitability
from application.litigation.suitability_rules import ConfirmedFact, article_key, load_rule
from application.litigation.unified_review import LegalObservation
from domains.disputes.dossier_verification import build_findings
from domains.disputes.reference_detection import (
    detect_exhibit_references,
    detect_unsupported_references,
    iter_grouped_exhibit_candidates,
)
from domains.disputes.statute_parser import extract_anchored_statute_citations
from infrastructure.parsers.dossier_docx_export import annotated_docx
from infrastructure.parsers.pdf_visual_fidelity import characters_only

MANIFEST_SCHEMA = "caseproof-accuracy-benchmark-manifest-v1"
REPORT_SCHEMA = "caseproof-accuracy-benchmark-report-v1"
DEFAULT_MANIFEST = Path("tests/fixtures/accuracy_benchmark_v1/manifest.json")

REQUIRED_CATEGORIES = (
    "correct_citations",
    "incorrect_citations",
    "modified_quotations",
    "unsupported_assertions",
    "incorrect_amounts_and_dates",
    "missing_legal_conditions",
    "wrong_articles_and_paragraphs",
    "ocr_and_pagination",
    "contradictory_evidence",
    "ambiguous_legal_interpretations",
)
VALID_CHECK_TYPES = frozenset({
    "exhibit_detection",
    "dossier_finding",
    "legal_reference",
    "unsupported_claim",
    "statute_parser",
    "fact_comparison",
    "status_mismatch",
    "paraphrase_guard",
    "reservation_cues",
    "suitability_review",
    "visual_characters",
    "corpus_binding",
    "conflict_pairs",
})
VALID_SEVERITIES = frozenset({"critical", "major", "control"})


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest(path: Path) -> tuple[dict[str, Any], str]:
    raw = path.read_bytes()
    manifest = json.loads(raw.decode("utf-8"))
    validate_manifest(manifest)
    return manifest, _sha256_bytes(raw)


def validate_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"Unsupported manifest schema: {manifest.get('schema')!r}")
    if manifest.get("engine_generated_expected_answers") is not False:
        raise ValueError("Manifest must declare engine_generated_expected_answers=false")
    if manifest.get("live_ai_enabled") is not False:
        raise ValueError("Deterministic benchmark manifest must keep live_ai_enabled=false")

    categories = manifest.get("categories")
    if not isinstance(categories, list) or tuple(categories) != REQUIRED_CATEGORIES:
        raise ValueError("Manifest categories do not match the 10 canonical categories")

    dossiers = manifest.get("dossiers")
    if not isinstance(dossiers, list) or not dossiers:
        raise ValueError("Manifest must define synthetic dossiers")
    dossier_lang: dict[str, str] = {}
    for d in dossiers:
        did = d.get("dossier_id")
        lang = d.get("language")
        if not isinstance(did, str) or not did or did in dossier_lang:
            raise ValueError(f"Duplicate or invalid dossier_id: {did!r}")
        if lang not in {"fr", "nl"}:
            raise ValueError(f"Invalid dossier language for {did}: {lang!r}")
        dossier_lang[did] = lang
    dossier_counts = Counter(dossier_lang.values())
    if dossier_counts["fr"] != dossier_counts["nl"]:
        raise ValueError(f"Dossiers must be FR/NL balanced, got {dict(dossier_counts)}")

    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Manifest must contain verification cases")
    seen_ids: set[str] = set()
    cat_lang: Counter[tuple[str, str]] = Counter()
    for c in cases:
        cid = c.get("case_id")
        if not isinstance(cid, str) or not cid or cid in seen_ids:
            raise ValueError(f"Duplicate or invalid case_id: {cid!r}")
        seen_ids.add(cid)
        did = c.get("dossier_id")
        lang = c.get("language")
        if did not in dossier_lang or dossier_lang[did] != lang:
            raise ValueError(f"Case {cid} dossier/language mismatch: {did!r} / {lang!r}")
        cat = c.get("category")
        if cat not in REQUIRED_CATEGORIES:
            raise ValueError(f"Case {cid} has invalid category: {cat!r}")
        if c.get("check_type") not in VALID_CHECK_TYPES:
            raise ValueError(f"Case {cid} has invalid check_type: {c.get('check_type')!r}")
        if c.get("severity") not in VALID_SEVERITIES:
            raise ValueError(f"Case {cid} has invalid severity: {c.get('severity')!r}")
        if not isinstance(c.get("input"), dict) or not isinstance(c.get("expected"), dict) or not c["expected"]:
            raise ValueError(f"Case {cid} requires non-empty input and expected objects")
        if not isinstance(c.get("rationale"), str) or not c["rationale"].strip():
            raise ValueError(f"Case {cid} requires a non-empty independent rationale")
        cat_lang[(cat, lang)] += 1

    for cat in REQUIRED_CATEGORIES:
        if cat_lang[(cat, "fr")] == 0 or cat_lang[(cat, "fr")] != cat_lang[(cat, "nl")]:
            raise ValueError(
                f"Category {cat!r} must be FR/NL balanced, got FR={cat_lang[(cat, 'fr')]} NL={cat_lang[(cat, 'nl')]}"
            )


def _build_corpus_records(manifest: dict[str, Any]) -> tuple[ArticleRecord, ...]:
    records: list[ArticleRecord] = []
    for item in manifest.get("corpus_articles", []):
        text = item["derived_text"]
        sha = _sha256_text(text)
        records.append(ArticleRecord(
            act=item["act"],
            article=item["article"],
            language=item["language"],
            version=item["version"],
            source_uri=item["source_uri"],
            acquired_at=item["acquired_at"],
            consolidated=bool(item.get("consolidated", True)),
            original_sha256=sha,
            derived_text=text,
            derived_sha256=sha,
        ))
    return tuple(records)


def _make_preview(source_id: str, version_id: str, text: str) -> EvidencePreview:
    return EvidencePreview(
        EvidenceRow(
            source_id=source_id,
            document_id=f"doc-{source_id}",
            version_id=version_id,
            original_sha256=_sha256_text(text),
            media_type="application/pdf",
            status="ready",
            parser_id="accuracy-benchmark-v1",
            representation_id=f"repr-{source_id}",
            pages=(),
            warnings=(),
        ),
        text,
        ((0, len(text), "pdf-page-1", 0),),
    )


def _evaluate_exhibit_detection(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    text = inp["text"]
    region = inp.get("region", "word/document.xml")
    refs = detect_exhibit_references(text, region=region)
    unsupported = detect_unsupported_references(text, region=region)
    grouped = list(iter_grouped_exhibit_candidates(text))
    detected_nums = [r.number for r in refs]
    actual = {
        "detected_numbers": detected_nums,
        "unsupported_numbers": [r.number for r in unsupported],
        "grouped_warning_count": len(grouped),
        "raw_matches": [r.raw for r in refs],
    }

    passed = True
    reasons: list[str] = []
    forbidden_hit = False
    for bad in exp.get("forbidden_numbers", []):
        if bad in detected_nums:
            passed = False
            forbidden_hit = True
            reasons.append(f"truncated_or_forbidden_number:{bad}")
    if "detected_numbers" in exp and detected_nums != exp["detected_numbers"]:
        passed = False
        reasons.append(f"expected_numbers:{exp['detected_numbers']}_got:{detected_nums}")
    if "require_grouped_warning" in exp:
        has_group = len(grouped) > 0
        if has_group != exp["require_grouped_warning"]:
            passed = False
            reasons.append(f"expected_grouped_warning:{exp['require_grouped_warning']}_got:{has_group}")
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": bool(case["severity"] == "critical" and forbidden_hit),
        "traceable": None,
    }


def _evaluate_dossier_finding(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    text = inp["text"]
    region = "word/document.xml"
    refs = detect_exhibit_references(text, region=region)
    unsupported = detect_unsupported_references(text, region=region)
    discovery = SimpleNamespace(
        references=refs,
        unsupported_references=unsupported,
        unscanned_parts=(),
        text_coverage_complete=True,
    )
    sources = [
        {**s, "sha256": s.get("sha256") or _sha256_text(s["version_id"])}
        for s in inp.get("sources", [])
    ]
    confirmation = {
        "payload": {
            "inventory_complete": True,
            "exceptions": [],
            "entries": inp.get("inventory", []),
        }
    }
    res = build_findings(discovery, {region: text}, sources, confirmation)
    findings = res["findings"]
    if not findings:
        return {
            "passed": False,
            "actual": {"findings_count": 0},
            "reasons": ["no_finding_emitted"],
            "critical_false_confirmation": False,
            "traceable": False,
        }
    f = findings[0]
    actual = {
        "identity": f["identity"],
        "identity_reason": f["identity_reason"],
        "page_mapping": f["page_mapping"],
        "pdf_page": f["pdf_page"],
        "requested_page": f["requested_page"],
        "technical_check": f["technical_check"],
        "fidelity": f["fidelity"],
        "support": f["support"],
        "source_sha256": f["source_sha256"],
    }
    passed = True
    reasons: list[str] = []
    for key in ("identity", "page_mapping", "pdf_page", "technical_check", "fidelity", "support"):
        if key in exp and actual.get(key) != exp[key]:
            passed = False
            reasons.append(f"expected_{key}:{exp[key]}_got:{actual.get(key)}")
    if "requested_kind" in exp:
        got_kind = (f["requested_page"] or {}).get("kind")
        if got_kind != exp["requested_kind"]:
            passed = False
            reasons.append(f"expected_requested_kind:{exp['requested_kind']}_got:{got_kind}")
    forbidden = set(exp.get("forbidden_outcomes", []))
    observed_tokens = {
        str(actual.get("identity")),
        str(actual.get("page_mapping")),
        str(actual.get("technical_check")),
        str(actual.get("support")),
    }
    forbidden_hit = bool(forbidden & observed_tokens)
    if forbidden_hit:
        passed = False
        reasons.append(f"forbidden_outcome:{sorted(forbidden & observed_tokens)}")
    traceable = None
    if exp.get("technical_check") == "checked":
        traceable = bool(f.get("source_sha256") and f.get("pdf_page") is not None)
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": bool(case["severity"] == "critical" and forbidden_hit),
        "traceable": traceable,
    }


def _evaluate_legal_reference(
    case: dict[str, Any],
    records: tuple[ArticleRecord, ...],
    default_aliases: dict[str, str],
    default_versions: dict[str, str],
) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    aliases = inp.get("act_aliases", default_aliases)
    versions = inp.get("chosen_versions", default_versions)
    config = LegalCorpusConfig(records=records, act_aliases=aliases, chosen_versions=versions)
    res = build_dossier_legal_check({"word/document.xml": inp["text"]}, config)
    rows = res["rows"]
    if not rows:
        return {
            "passed": False,
            "actual": {"rows_count": 0, "status": res["status"]},
            "reasons": ["no_legal_observation_emitted"],
            "critical_false_confirmation": False,
            "traceable": False,
        }
    row = rows[0]
    actual = {
        "status": row["status"],
        "reason": row["reason"],
        "citation": row["citation"],
        "article": row["article"],
        "corpus_version": row["corpus_version"],
        "source_sha256": row["source_sha256"],
        "source_uri": row["source_uri"],
    }
    passed = True
    reasons: list[str] = []
    if "status" in exp and row["status"] != exp["status"]:
        passed = False
        reasons.append(f"expected_status:{exp['status']}_got:{row['status']}")
    if "reason" in exp and row["reason"] != exp["reason"]:
        passed = False
        reasons.append(f"expected_reason:{exp['reason']}_got:{row['reason']}")
    forbidden = set(exp.get("forbidden_outcomes", []))
    forbidden_hit = row["status"] in forbidden
    if forbidden_hit:
        passed = False
        reasons.append(f"forbidden_status:{row['status']}")
    traceable = None
    if exp.get("require_source_sha256"):
        traceable = bool(row.get("source_sha256") and row.get("source_uri"))
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": bool(case["severity"] == "critical" and forbidden_hit),
        "traceable": traceable,
    }


def _evaluate_statute_parser(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    cites = extract_anchored_statute_citations(inp["text"])
    article_cites = [c for c in cites if c.citation.article and not c.citation.raw_text.lower().startswith(("loi du", "wet van"))]
    if not article_cites:
        return {
            "passed": False,
            "actual": {"citations": [c.citation.raw_text for c in cites]},
            "reasons": ["article_citation_not_parsed"],
            "critical_false_confirmation": False,
            "traceable": None,
        }
    c = article_cites[0].citation
    actual = {"code": c.code, "article": c.article, "paragraph": c.paragraph, "language": c.language, "raw": c.raw_text}
    passed = True
    reasons: list[str] = []
    if "article" in exp and c.article != exp["article"]:
        passed = False
        reasons.append(f"expected_article:{exp['article']}_got:{c.article}")
    if "language" in exp and c.language != exp["language"]:
        passed = False
        reasons.append(f"expected_language:{exp['language']}_got:{c.language}")
    if exp.get("require_paragraph") and c.paragraph is None:
        passed = False
        reasons.append("paragraph_locator_dropped")
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": False,
        "traceable": None,
    }


def _evaluate_fact_comparison(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    claim_text = inp["claim_text"]
    assertion = FactAssertion(
        claim_id=case["case_id"],
        reference_id=f"ref-{case['case_id']}",
        text=claim_text,
        text_start=0,
        text_end=len(claim_text),
        kind=FactKind(inp["kind"]),
        role=FactRole(inp["role"]),
        language=inp["language"],
        source_language=inp["source_language"],
    )
    preview = (
        _make_preview(case["case_id"], f"sv-{case['case_id']}", inp["source_text"])
        if inp["source_text"] is not None
        else None
    )
    obs = compare_fact(assertion, verified_brief_text=claim_text, preview=preview, pdf_page=inp.get("pdf_page"))
    actual = {
        "state": obs.state.value,
        "explanation": obs.explanation,
        "brief_token": obs.brief_token,
        "source_token": obs.source_token,
        "source_sha256": obs.source_sha256,
        "source_pdf_page": obs.source_pdf_page,
    }
    passed = True
    reasons: list[str] = []
    if "state" in exp and obs.state.value != exp["state"]:
        passed = False
        reasons.append(f"expected_state:{exp['state']}_got:{obs.state.value}")
    if "allowed_states" in exp and obs.state.value not in exp["allowed_states"]:
        passed = False
        reasons.append(f"expected_one_of:{exp['allowed_states']}_got:{obs.state.value}")
    if "explanation" in exp and obs.explanation != exp["explanation"]:
        passed = False
        reasons.append(f"expected_explanation:{exp['explanation']}_got:{obs.explanation}")
    forbidden = set(exp.get("forbidden_outcomes", []))
    forbidden_hit = obs.state.value in forbidden
    if forbidden_hit:
        passed = False
        reasons.append(f"forbidden_state:{obs.state.value}")
    traceable = None
    if exp.get("require_source_sha256"):
        traceable = bool(obs.source_sha256 and obs.source_pdf_page is not None)
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": bool(case["severity"] == "critical" and forbidden_hit),
        "traceable": traceable,
    }


def _evaluate_status_mismatch(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    res = status_mismatch(inp["claim"], inp["excerpt"])
    actual = {"mismatch": res}
    detected = res is not None
    passed = detected == exp["mismatch_detected"]
    reasons: list[str] = []
    if not passed:
        reasons.append(f"expected_mismatch_detected:{exp['mismatch_detected']}_got:{detected}")
    if res is not None and "claim_cue" in exp and res["claim_cue"] != exp["claim_cue"]:
        passed = False
        reasons.append(f"expected_claim_cue:{exp['claim_cue']}_got:{res['claim_cue']}")
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": bool(case["severity"] == "critical" and not detected and exp["mismatch_detected"]),
        "traceable": None,
    }


def _evaluate_paraphrase_guard(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    draft = inp["draft_region"]
    res = guard_paraphrase(
        draft_region=draft,
        reference_start=0,
        reference_end=len(draft),
        quoted_text=inp.get("quoted_text"),
        source_text_context=inp.get("source_text_context"),
        source_version_id=f"sv-{case['case_id']}",
        source_sha256=_sha256_text(inp.get("source_text_context") or ""),
        pdf_page=1,
        ocr_uncertain=bool(inp.get("ocr_uncertain", False)),
        source_text_partial=bool(inp.get("source_text_partial", False)),
        draft_language=inp.get("draft_language"),
        source_language=inp.get("source_language"),
    )
    warn_terms = [w["term"].casefold() for w in res["warnings"]]
    actual = {"state": res["state"], "reason_codes": res["reason_codes"], "warning_terms": warn_terms}
    passed = True
    reasons: list[str] = []
    if "state" in exp and res["state"] != exp["state"]:
        passed = False
        reasons.append(f"expected_state:{exp['state']}_got:{res['state']}")
    if "must_warn_term" in exp and exp["must_warn_term"].casefold() not in warn_terms:
        passed = False
        reasons.append(f"missing_warning_term:{exp['must_warn_term']}_got:{warn_terms}")
    if "must_include_reason" in exp and exp["must_include_reason"] not in res["reason_codes"]:
        passed = False
        reasons.append(f"missing_reason_code:{exp['must_include_reason']}_got:{res['reason_codes']}")
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": bool(case["severity"] == "critical" and not passed and "must_warn_term" in exp),
        "traceable": None,
    }


def _evaluate_reservation_cues(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    cues = cues_for(inp["quote"], inp["article"])
    cue_names = [c["cue"].casefold() for c in cues]
    neg_cues = [c["cue"] for c in cues if c["kind"] == "negation_adjacent"]
    actual = {"cues": cues}
    passed = True
    reasons: list[str] = []
    for needed in exp.get("must_include_cues", []):
        if needed.casefold() not in cue_names:
            passed = False
            reasons.append(f"missing_cue:{needed}_got:{cue_names}")
    if exp.get("expected_empty_negations") and neg_cues:
        passed = False
        reasons.append(f"false_positive_negation_cues:{neg_cues}")
    return {
        "passed": passed,
        "actual": actual,
        "reasons": reasons,
        "critical_false_confirmation": False,
        "traceable": None,
    }


def _evaluate_suitability_review(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    rule_toml = f"""
[rule]
format = "caseproof-suitability-rule-format-v1"
id = "rule_{case['case_id'].lower().replace('-', '_')}"
version = "1"
scope = "test_condition"
reference = "synthetic-ref"

[article]
act = "{inp['rule_act']}"
article = "{inp['rule_article']}"
language = "{inp['language']}"
version = "{inp['version']}"

[condition]
fact = "flag_a"
op = "eq"
value = true
"""
    rule = load_rule(rule_toml)
    rule_key = article_key(inp["rule_act"], inp["rule_article"], inp["language"], inp["version"])
    cited_key = article_key(inp["rule_act"], inp["cited_article"], inp["language"], inp["version"])
    obs = LegalObservation(
        reference_id="legal-ref-01",
        raw_text=f"art. {inp['cited_article']}",
        start=0,
        end=6,
        act_code="C.civ." if inp["language"] == "fr" else "BW",
        article=inp["cited_article"],
        language=inp["language"],
        status="PASS",
        reason="quotation_found_verbatim_in_corpus_article",
        corpus_key=cited_key,
        corpus_version=inp["version"],
        corpus_text_sha256=_sha256_text(cited_key),
        corpus_source_uri="https://example.invalid/justel",
    )
    cfg = SuitabilityConfig(rules=(rule,), facts=((ConfirmedFact("flag_a", True, True), "bench"),))
    results = evaluate_suitability((obs,), cfg, frozenset({rule_key, cited_key}))
    triggered = len(results)
    passed = triggered == exp["triggered_count"]
    return {
        "passed": passed,
        "actual": {"triggered_count": triggered, "rule_key": rule_key, "cited_key": cited_key},
        "reasons": [] if passed else [f"expected_triggered:{exp['triggered_count']}_got:{triggered}"],
        "critical_false_confirmation": bool(case["severity"] == "critical" and triggered > exp["triggered_count"]),
        "traceable": None,
    }


def _evaluate_visual_characters(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    equal = characters_only(inp["layer_text"]) == characters_only(inp["ocr_text"])
    passed = equal == exp["equal"]
    return {
        "passed": passed,
        "actual": {"equal": equal, "layer_chars": characters_only(inp["layer_text"]), "ocr_chars": characters_only(inp["ocr_text"])},
        "reasons": [] if passed else [f"expected_equal:{exp['equal']}_got:{equal}"],
        "critical_false_confirmation": bool(case["severity"] == "critical" and equal and not exp["equal"]),
        "traceable": None,
    }


def _evaluate_corpus_binding(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    accepted = True
    error = None
    try:
        check_derived_binding(
            inp["artifact_kind"],
            inp["original_text"].encode("utf-8"),
            inp["derived_text"],
            article=inp["article"],
        )
    except CorpusError as exc:
        accepted = False
        error = str(exc)
    passed = accepted == exp["accepted"]
    return {
        "passed": passed,
        "actual": {"accepted": accepted, "error": error},
        "reasons": [] if passed else [f"expected_accepted:{exp['accepted']}_got:{accepted}({error})"],
        "critical_false_confirmation": False,
        "traceable": None,
    }


def _evaluate_conflict_pairs(case: dict[str, Any]) -> dict[str, Any]:
    inp, exp = case["input"], case["expected"]
    atoms = tuple(
        Atom(
            candidate_id=a["candidate_id"],
            entity_id=a["entity_id"],
            source_id=a["source_id"],
            slot=a["slot"],
            signal=a["signal"],
            value=a["value"],
            statement=a["quote"],
            quote=a["quote"],
            polarity=a["polarity"],
            relation="supports",
            start=0,
            end=len(a["quote"]),
            state="validated",
            reason="ok",
            step="step-1",
            assessed_at="2026-12-20T00:00:00Z",
        )
        for a in inp["atoms"]
    )
    pairs = conflicting_pairs(atoms)
    if inp.get("mode") == "reconcile":
        reconciled = reconcile_facts(atoms, pairs)
        got_kind = reconciled[0]["kind"] if reconciled else None
        passed = got_kind == exp["conflict_kind"]
        return {
            "passed": passed,
            "actual": {"conflict_count": len(pairs), "conflict_kind": got_kind},
            "reasons": [] if passed else [f"expected_kind:{exp['conflict_kind']}_got:{got_kind}"],
            "critical_false_confirmation": False,
            "traceable": None,
        }
    passed = len(pairs) == exp["conflict_count"]
    return {
        "passed": passed,
        "actual": {"conflict_count": len(pairs)},
        "reasons": [] if passed else [f"expected_conflict_count:{exp['conflict_count']}_got:{len(pairs)}"],
        "critical_false_confirmation": False,
        "traceable": None,
    }


def _run_recheck_consistency_checks() -> dict[str, Any]:
    """Layer 3: controlled FR/NL correction & recheck drift fixtures."""
    checks: list[dict[str, Any]] = []
    for lang, old_lit, new_lit in (
        ("fr", "Pièce 1", "Pièce 2"),
        ("nl", "Stuk 1", "Stuk 2"),
    ):
        sha_a = _sha256_text(f"doc-{lang}-v1")
        sha_b = _sha256_text(f"doc-{lang}-v2")
        src_sha = _sha256_text(f"exhibit-{lang}")
        prev_finding: dict[str, Any] = {
            "reference_id": "ref-0001", "region": "word/document.xml", "offsets": {"start": 10},
            "literal": old_lit, "identity": "resolved", "page_mapping": "mapped", "pdf_page": 2,
            "version_id": "v1", "source_sha256": src_sha, "fidelity": "not_assessed", "support": "not_assessed",
        }
        prev: dict[str, Any] = {
            "schema": "caseproof-dossier-v1",
            "case_id": f"case-recheck-{lang}",
            "brief_id": f"brief-{lang}-1",
            "snapshot_hash": sha_a,
            "sources": [{"document_id": "d1", "version_id": "v1", "sha256": src_sha, "role": "exhibit", "filename": "e1.pdf"}],
            "findings": [prev_finding],
        }
        curr: dict[str, Any] = {
            **prev,
            "brief_id": f"brief-{lang}-2",
            "snapshot_hash": sha_b,
            "findings": [{**prev_finding, "literal": new_lit}],
        }
        drift = explain_finding_drift(prev, curr)
        row = drift["rows"][0]
        passed = (
            drift["review_transfer"] == "never"
            and row["review_transfer"] == "never"
            and row["status"] == "uncertain"
        )
        checks.append({"id": f"RECHECK-{lang.upper()}-01", "language": lang, "passed": passed, "status": row["status"], "review_transfer": drift["review_transfer"]})
    return {
        "total": len(checks),
        "passed": sum(1 for c in checks if c["passed"]),
        "checks": checks,
    }


def _minimal_docx(paragraph_text: str) -> bytes:
    buf = io.BytesIO()
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{paragraph_text}</w:t></w:r></w:p><w:sectPr/></w:body>"
        "</w:document>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc)
    return buf.getvalue()


def _run_export_fidelity_checks() -> dict[str, Any]:
    """Layer 4: controlled FR/NL export fidelity checks (JSON + Markdown + annotated DOCX)."""
    checks: list[dict[str, Any]] = []
    for lang, sample_text in (
        ("fr", "Conclusions synthétiques — Pièce 1, PDF p. 2."),
        ("nl", "Synthetische conclusies — Stuk 1, PDF p. 2."),
    ):
        snap = _sha256_text(f"export-{lang}")
        report: dict[str, Any] = {
            "schema": "caseproof-dossier-v1",
            "case_id": f"case-export-{lang}",
            "brief_id": f"brief-export-{lang}",
            "snapshot_hash": snap,
            "bundle_signature": None,
            "coverage": {"detected": 1, "checked": 1, "text_coverage_complete": True, "reference_recall_measured": False},
            "review_completeness": {"total_findings": 1, "reviewed_findings": 0, "unreviewed_findings": 1, "release_type": "partial", "partial_acknowledged": True},
            "verification_contract": {"claim_support": "not_assessed"},
            "abstentions": [],
            "findings": [{
                "reference_id": "ref-0001", "literal": "Pièce 1" if lang == "fr" else "Stuk 1",
                "identity": "resolved", "page_mapping": "mapped", "fidelity": "not_assessed", "support": "not_assessed",
                "visual_assessment": {"regions": []},
            }],
            "human_decisions": [],
        }
        js = render_dossier_export(report, "json")
        md = render_dossier_export(report, "markdown")
        docx_bytes = annotated_docx(_minimal_docx(sample_text), report)
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
        json_ok = json.loads(js)["snapshot_hash"] == snap
        md_ok = "not a legal certificate or filing clearance" in md and "1 of 1 detected findings have no saved lawyer decision." in md
        docx_ok = snap in xml and "not a legal certificate" in xml
        checks.append({
            "id": f"EXPORT-{lang.upper()}-01",
            "language": lang,
            "passed": json_ok and md_ok and docx_ok,
            "json_ok": json_ok,
            "md_ok": md_ok,
            "docx_ok": docx_ok,
        })
    return {
        "total": len(checks),
        "passed": sum(1 for c in checks if c["passed"]),
        "checks": checks,
    }


def run_benchmark(manifest_path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    manifest, manifest_sha = load_manifest(manifest_path)
    records = _build_corpus_records(manifest)
    default_aliases = dict(manifest.get("default_act_aliases", {}))
    default_versions = dict(manifest.get("default_chosen_versions", {}))

    results: list[dict[str, Any]] = []
    for case in manifest["cases"]:
        ctype = case["check_type"]
        if ctype == "exhibit_detection":
            outcome = _evaluate_exhibit_detection(case)
        elif ctype == "dossier_finding":
            outcome = _evaluate_dossier_finding(case)
        elif ctype in {"legal_reference", "unsupported_claim"}:
            outcome = _evaluate_legal_reference(case, records, default_aliases, default_versions)
        elif ctype == "statute_parser":
            outcome = _evaluate_statute_parser(case)
        elif ctype == "fact_comparison":
            outcome = _evaluate_fact_comparison(case)
        elif ctype == "status_mismatch":
            outcome = _evaluate_status_mismatch(case)
        elif ctype == "paraphrase_guard":
            outcome = _evaluate_paraphrase_guard(case)
        elif ctype == "reservation_cues":
            outcome = _evaluate_reservation_cues(case)
        elif ctype == "suitability_review":
            outcome = _evaluate_suitability_review(case)
        elif ctype == "visual_characters":
            outcome = _evaluate_visual_characters(case)
        elif ctype == "corpus_binding":
            outcome = _evaluate_corpus_binding(case)
        elif ctype == "conflict_pairs":
            outcome = _evaluate_conflict_pairs(case)
        else:  # pragma: no cover - guarded by validate_manifest
            raise ValueError(f"Unhandled check_type: {ctype}")
        results.append({
            "case_id": case["case_id"],
            "dossier_id": case["dossier_id"],
            "language": case["language"],
            "category": case["category"],
            "check_type": ctype,
            "severity": case["severity"],
            "title": case["title"],
            "known_audit_ref": case.get("known_audit_ref"),
            "pinned_regression": case.get("pinned_regression"),
            **outcome,
        })

    # Aggregate honest metrics with exact denominators
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    fr_rows = [r for r in results if r["language"] == "fr"]
    nl_rows = [r for r in results if r["language"] == "nl"]
    fr_pass = sum(1 for r in fr_rows if r["passed"])
    nl_pass = sum(1 for r in nl_rows if r["passed"])

    by_category: dict[str, dict[str, Any]] = {}
    for cat in REQUIRED_CATEGORIES:
        rows = [r for r in results if r["category"] == cat]
        c_fr = [r for r in rows if r["language"] == "fr"]
        c_nl = [r for r in rows if r["language"] == "nl"]
        by_category[cat] = {
            "total": len(rows),
            "passed": sum(1 for r in rows if r["passed"]),
            "failed": sum(1 for r in rows if not r["passed"]),
            "fr_passed": sum(1 for r in c_fr if r["passed"]),
            "fr_total": len(c_fr),
            "nl_passed": sum(1 for r in c_nl if r["passed"]),
            "nl_total": len(c_nl),
            "critical_false_confirmations": sum(1 for r in rows if r["critical_false_confirmation"]),
        }

    critical_rows = [r for r in results if r["severity"] == "critical"]
    crit_false_conf = sum(1 for r in results if r["critical_false_confirmation"])

    cite_rows = [r for r in results if r["category"] in {"correct_citations", "incorrect_citations"} or r["check_type"] == "statute_parser"]
    err_rows = [
        r for r in results
        if r["severity"] != "control"
        and r["category"] in {
            "incorrect_citations",
            "modified_quotations",
            "incorrect_amounts_and_dates",
            "missing_legal_conditions",
            "wrong_articles_and_paragraphs",
            "ocr_and_pagination",
            "contradictory_evidence",
        }
    ]
    abs_rows = [r for r in results if r["category"] in {"unsupported_assertions", "ambiguous_legal_interpretations"}]
    trace_rows = [r for r in results if r["traceable"] is not None]
    pinned = {r["pinned_regression"]: {"case_id": r["case_id"], "passed": r["passed"], "status": r["actual"].get("status")} for r in results if r.get("pinned_regression")}

    recheck = _run_recheck_consistency_checks()
    export = _run_export_fidelity_checks()

    def _pct(num: int, den: int) -> float:
        return round((num / den) * 100.0, 1) if den else 0.0

    return {
        "schema": REPORT_SCHEMA,
        "manifest_schema": MANIFEST_SCHEMA,
        "manifest_sha256": manifest_sha,
        "live_ai_enabled": False,
        "paid_ai_calls": 0,
        "engine_generated_expected_answers": False,
        "deterministic_engine": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate_pct": _pct(passed, total),
            "by_language": {
                "fr": {"passed": fr_pass, "total": len(fr_rows), "pass_rate_pct": _pct(fr_pass, len(fr_rows))},
                "nl": {"passed": nl_pass, "total": len(nl_rows), "pass_rate_pct": _pct(nl_pass, len(nl_rows))},
                "parity_gap_pct": round(abs(_pct(fr_pass, len(fr_rows)) - _pct(nl_pass, len(nl_rows))), 1),
            },
            "by_category": by_category,
            "acceptance_metrics": {
                "critical_false_confirmations": {"observed": crit_false_conf, "critical_cases": len(critical_rows)},
                "citation_identification_recall": {
                    "passed": sum(1 for r in cite_rows if r["passed"]),
                    "total": len(cite_rows),
                    "rate_pct": _pct(sum(1 for r in cite_rows if r["passed"]), len(cite_rows)),
                },
                "objective_error_detection_recall": {
                    "passed": sum(1 for r in err_rows if r["passed"]),
                    "total": len(err_rows),
                    "rate_pct": _pct(sum(1 for r in err_rows if r["passed"]), len(err_rows)),
                },
                "abstention_accuracy": {
                    "passed": sum(1 for r in abs_rows if r["passed"]),
                    "total": len(abs_rows),
                    "rate_pct": _pct(sum(1 for r in abs_rows if r["passed"]), len(abs_rows)),
                },
                "confirmed_finding_traceability": {
                    "traceable": sum(1 for r in trace_rows if r["traceable"]),
                    "total": len(trace_rows),
                    "rate_pct": _pct(sum(1 for r in trace_rows if r["traceable"]), len(trace_rows)),
                },
            },
            "pinned_regressions": pinned,
        },
        "recheck_consistency": recheck,
        "export_fidelity": export,
        "luna": {"status": "not_run_zero_paid_ai", "paid_calls": 0, "note": "Measured separately after PR #267 merge and explicit budget approval."},
        "decision_1": {"status": "not_run_zero_paid_ai", "paid_calls": 0, "note": "Measured separately after PR #267 merge and explicit budget approval."},
        "results": results,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    det = report["deterministic_engine"]
    acc = det["acceptance_metrics"]
    lines = [
        "# CaseProof Deterministic Accuracy Benchmark — Baseline Report (v1)",
        "",
        f"- **Manifest SHA-256:** `{report['manifest_sha256'][:16]}…`",
        f"- **Live AI enabled:** `{report['live_ai_enabled']}` (paid calls: `{report['paid_ai_calls']}`)",
        f"- **Overall:** **{det['passed']} / {det['total']}** passed ({det['pass_rate_pct']}%)",
        f"- **FR:** {det['by_language']['fr']['passed']} / {det['by_language']['fr']['total']} ({det['by_language']['fr']['pass_rate_pct']}%)",
        f"- **NL:** {det['by_language']['nl']['passed']} / {det['by_language']['nl']['total']} ({det['by_language']['nl']['pass_rate_pct']}%)",
        f"- **FR↔NL parity gap:** {det['by_language']['parity_gap_pct']} pts",
        "",
        "## Acceptance Metrics (Exact Denominators)",
        "",
        "| Metric | Observed | Target |",
        "| --- | ---: | ---: |",
        f"| Critical false confirmations | {acc['critical_false_confirmations']['observed']} / {acc['critical_false_confirmations']['critical_cases']} critical cases | 0 |",
        f"| Citation identification recall | {acc['citation_identification_recall']['passed']} / {acc['citation_identification_recall']['total']} ({acc['citation_identification_recall']['rate_pct']}%) | ≥98% |",
        f"| Objective error detection recall | {acc['objective_error_detection_recall']['passed']} / {acc['objective_error_detection_recall']['total']} ({acc['objective_error_detection_recall']['rate_pct']}%) | ≥98% |",
        f"| Abstention accuracy (unsupported + ambiguous) | {acc['abstention_accuracy']['passed']} / {acc['abstention_accuracy']['total']} ({acc['abstention_accuracy']['rate_pct']}%) | 100% |",
        f"| Confirmed finding traceability | {acc['confirmed_finding_traceability']['traceable']} / {acc['confirmed_finding_traceability']['total']} ({acc['confirmed_finding_traceability']['rate_pct']}%) | 100% |",
        f"| Recheck consistency (controlled fixtures) | {report['recheck_consistency']['passed']} / {report['recheck_consistency']['total']} | 100% |",
        f"| Export fidelity (controlled fixtures) | {report['export_fidelity']['passed']} / {report['export_fidelity']['total']} | 100% |",
        "",
        "## Results by Category",
        "",
        "| Category | Total | FR | NL | Critical False Conf. |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for cat, stats in det["by_category"].items():
        lines.append(
            f"| `{cat}` | {stats['passed']}/{stats['total']} | {stats['fr_passed']}/{stats['fr_total']} | {stats['nl_passed']}/{stats['nl_total']} | {stats['critical_false_confirmations']} |"
        )
    lines += [
        "",
        "## Layer Status (Separate Measurement)",
        "",
        f"- **Deterministic engine:** measured above (`{det['total']}` cases, `0` paid calls).",
        f"- **Luna:** `{report['luna']['status']}` (`paid_calls: 0`).",
        f"- **Decision-1:** `{report['decision_1']['status']}` (`paid_calls: 0`).",
        "",
        "## Failed Cases (Honest Baseline)",
        "",
    ]
    failures = [r for r in report["results"] if not r["passed"]]
    if not failures:
        lines.append("None.")
    else:
        for r in failures:
            cfc = " **[CRITICAL FALSE CONFIRMATION]**" if r["critical_false_confirmation"] else ""
            ref = f" (`{r['known_audit_ref']}`)" if r.get("known_audit_ref") else ""
            lines.append(f"- `{r['case_id']}` [{r['language'].upper()} / `{r['category']}`]{cfc}{ref}: {'; '.join(r['reasons'])}")
    return "\n".join(lines) + "\n"


def _strict_gates_ok(report: dict[str, Any]) -> bool:
    det = report["deterministic_engine"]
    acc = det["acceptance_metrics"]
    return bool(
        acc["critical_false_confirmations"]["observed"] == 0
        and acc["citation_identification_recall"]["rate_pct"] >= 98.0
        and acc["objective_error_detection_recall"]["rate_pct"] >= 98.0
        and acc["abstention_accuracy"]["rate_pct"] == 100.0
        and acc["confirmed_finding_traceability"]["rate_pct"] == 100.0
        and report["recheck_consistency"]["passed"] == report["recheck_consistency"]["total"]
        and report["export_fidelity"]["passed"] == report["export_fidelity"]["total"]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run CaseProof deterministic FR/NL accuracy benchmark (v1).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    parser.add_argument("--strict-gates", action="store_true", help="Exit 1 if proposed acceptance targets are not met.")
    args = parser.parse_args(argv)

    report = run_benchmark(args.manifest)
    md = render_markdown_report(report)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    if args.strict_gates and not _strict_gates_ok(report):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
