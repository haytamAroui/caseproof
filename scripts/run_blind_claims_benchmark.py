"""Offline-first synthetic regression & multi-assertion extraction benchmark (0 paid AI calls).

Addresses every methodological gate before any authorized blind live run:
  1. Preserves all 100 FR/NL claims as a *synthetic regression benchmark*
     (`independent_lawyer_review: pending` — never overclaimed as blind validation).
  2. Loads statutory reference texts from `corpus.json` with explicit unverified
     provenance (`provenance_verified: false`), never hardcoded fake Justel URLs.
  3. Verifies frozen SHA-256 checksums (`FROZEN_SHA256.json`) before scoring.
  4. Audits exact and near-duplicate claim/evidence content both within the dataset
     and across `accuracy_benchmark_v1/manifest.json` (never ID-only disjointness).
  5. Separates `component_level` checks (including pre-extracted `conflict_pair`
     values) from `end_to_end` checks (which remain pending live Luna + Decision-1).
  6. Reports `false_confirmations`, `missed_contradictions`, `false_alarms`, and
     `abstentions` separately with exact denominators for EVERY check type.
  7. Validates & scores a document-level multi-assertion extraction benchmark
     (`extraction_documents.json`, 2-3 independent assertions per paragraph) using
     `application.litigation.luna_measurement.score_reviewed_spans`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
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
from application.litigation.luna_measurement import score_reviewed_spans
from application.litigation.reservation_cues import cues_for

MANIFEST_SCHEMA = "caseproof-blind-claims-manifest-v1"
CORPUS_SCHEMA = "caseproof-blind-corpus-v1"
EXTRACTION_SCHEMA = "caseproof-extraction-documents-v1"
FROZEN_SCHEMA = "caseproof-blind-frozen-sha256-v1"
REPORT_SCHEMA = "caseproof-blind-claims-report-v2"

DEFAULT_DIR = Path("tests/fixtures/blind_claims_v1")
DEFAULT_MANIFEST = DEFAULT_DIR / "manifest.json"
DEFAULT_CORPUS = DEFAULT_DIR / "corpus.json"
DEFAULT_EXTRACTION = DEFAULT_DIR / "extraction_documents.json"
DEFAULT_FROZEN = DEFAULT_DIR / "FROZEN_SHA256.json"
DEFAULT_OTHER_MANIFEST = Path("tests/fixtures/accuracy_benchmark_v1/manifest.json")

REQUIRED_CATEGORIES = (
    "omissions_and_uncited_claims",
    "contradictions",
    "amounts_and_dates",
    "legal_qualifications",
    "justified_and_abstention",
)
# Check types that consume pre-extracted structured values rather than raw text alone.
PREEXTRACTED_COMPONENT_CHECKS = frozenset({"conflict_pair"})


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _norm_text(text: str) -> str:
    cleaned = unicodedata.normalize("NFC", text or "").casefold()
    cleaned = re.sub(r"[«»\"'`’“”.,;:!?()\[\]{}]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _token_set(text: str) -> set[str]:
    return {tok for tok in _norm_text(text).split() if len(tok) >= 3}


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def load_corpus_fixture(corpus_path: Path = DEFAULT_CORPUS) -> tuple[dict[str, Any], dict[str, LegalCorpusConfig]]:
    """Load the pinned corpus fixture and preserve its explicit provenance flags."""
    raw = json.loads(corpus_path.read_text(encoding="utf-8"))
    if raw.get("schema") != CORPUS_SCHEMA:
        raise ValueError("INVALID_BLIND_CORPUS_SCHEMA")
    if "provenance_verified" not in raw or not isinstance(raw["provenance_verified"], bool):
        raise ValueError("MISSING_CORPUS_PROVENANCE_FLAG")
    configs: dict[str, LegalCorpusConfig] = {}
    for lang in ("fr", "nl"):
        records = tuple(
            ArticleRecord(
                act=str(item["act"]),
                article=str(item["article"]),
                language=str(item["language"]),
                version=str(item["version"]),
                source_uri=str(item["source_uri"]),
                acquired_at=str(item["acquired_at"]),
                consolidated=bool(item["consolidated"]),
                original_sha256=str(item["derived_sha256"]),
                derived_text=str(item["derived_text"]),
                derived_sha256=hashlib.sha256(str(item["derived_text"]).encode("utf-8")).hexdigest(),
            )
            for item in raw["articles"]
            if item["language"] == lang
        )
        for rec in records:
            declared = next(
                a["derived_sha256"]
                for a in raw["articles"]
                if a["language"] == lang and a["article"] == rec.article
            )
            if rec.derived_sha256 != declared:
                raise ValueError(f"CORPUS_ARTICLE_SHA_MISMATCH:{lang}:{rec.article}")
        configs[lang] = LegalCorpusConfig(
            records=records,
            act_aliases=dict(raw["act_aliases"]),
            chosen_versions={str(raw["act"]): str(raw["declared_version"])},
            failures=(),
        )
    return raw, configs


def verify_frozen_checksums(
    frozen_path: Path = DEFAULT_FROZEN,
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Fail closed if any frozen dataset file was modified after freeze."""
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    if frozen.get("schema") != FROZEN_SCHEMA:
        raise ValueError("INVALID_FROZEN_SCHEMA")
    root = base_dir if base_dir is not None else frozen_path.parent
    files: dict[str, str] = frozen.get("files", {})
    if not files:
        raise ValueError("FROZEN_FILES_EMPTY")
    verified: dict[str, dict[str, Any]] = {}
    for rel_name, expected_sha in sorted(files.items()):
        target = root / rel_name
        if not target.is_file():
            raise ValueError(f"FROZEN_FILE_MISSING:{rel_name}")
        actual_sha = _sha256_file(target)
        if actual_sha != expected_sha:
            raise ValueError(f"FROZEN_SHA256_MISMATCH:{rel_name}:expected={expected_sha}:actual={actual_sha}")
        verified[rel_name] = {"sha256": actual_sha, "verified": True}
    return {
        "schema": FROZEN_SCHEMA,
        "frozen_at": frozen.get("frozen_at"),
        "verified": True,
        "files": verified,
    }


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


def audit_duplicate_content(
    manifest: dict[str, Any],
    other_manifest: dict[str, Any] | None = None,
    *,
    near_duplicate_threshold: float = 0.75,
) -> dict[str, Any]:
    """Detect exact & near-duplicate claim/evidence content regardless of case_id."""
    seen_pairs: dict[tuple[str, str], str] = {}
    exact_duplicate_pairs: list[dict[str, str]] = []
    seen_claims: dict[str, str] = {}
    shared_claim_quotes: list[dict[str, str]] = []

    for case in manifest["cases"]:
        cid = case["case_id"]
        nq = _norm_text(case["claim_quote"])
        ns = _norm_text(case["source_paragraphs"].get("p2", ""))
        pair_key = (nq, ns)
        if pair_key in seen_pairs:
            exact_duplicate_pairs.append({
                "case_id": cid,
                "duplicate_of": seen_pairs[pair_key],
            })
        else:
            seen_pairs[pair_key] = cid
        if nq in seen_claims:
            shared_claim_quotes.append({
                "case_id": cid,
                "shares_claim_quote_with": seen_claims[nq],
            })
        else:
            seen_claims[nq] = cid

    cross_exact_claims: list[dict[str, str]] = []
    cross_exact_sources: list[dict[str, str]] = []
    cross_near_duplicates: list[dict[str, Any]] = []

    if other_manifest is not None:
        other_items: list[tuple[str, str, str, set[str]]] = []
        for oc in other_manifest.get("cases", []):
            inp = oc.get("input", {})
            if isinstance(inp, dict):
                for key, val in inp.items():
                    if isinstance(val, str) and len(_norm_text(val)) >= 25:
                        other_items.append((str(oc["case_id"]), key, _norm_text(val), _token_set(val)))
        for art in other_manifest.get("corpus_articles", []):
            val = art.get("derived_text")
            if isinstance(val, str) and len(_norm_text(val)) >= 25:
                other_items.append((f"corpus:{art.get('article')}", "derived_text", _norm_text(val), _token_set(val)))

        other_by_norm: dict[str, list[tuple[str, str]]] = {}
        for oid, field, nval, _ in other_items:
            other_by_norm.setdefault(nval, []).append((oid, field))

        for case in manifest["cases"]:
            cid = case["case_id"]
            nq = _norm_text(case["claim_quote"])
            qt = _token_set(case["claim_quote"])
            if nq in other_by_norm:
                for oid, field in other_by_norm[nq]:
                    cross_exact_claims.append({"case_id": cid, "other_id": oid, "other_field": field})
            for pk, pv in case["source_paragraphs"].items():
                ns = _norm_text(pv)
                if len(ns) < 25:
                    continue
                if ns in other_by_norm:
                    for oid, field in other_by_norm[ns]:
                        cross_exact_sources.append({
                            "case_id": cid, "paragraph": pk, "other_id": oid, "other_field": field,
                        })
                st = _token_set(pv)
                for oid, field, _nv, ot in other_items:
                    score = _jaccard(st, ot)
                    if score >= near_duplicate_threshold and ns != _nv:
                        cross_near_duplicates.append({
                            "case_id": cid, "scope": f"source:{pk}", "other_id": oid,
                            "other_field": field, "jaccard": round(score, 3),
                        })
            for oid, field, _nv, ot in other_items:
                score = _jaccard(qt, ot)
                if score >= near_duplicate_threshold and nq != _nv:
                    cross_near_duplicates.append({
                        "case_id": cid, "scope": "claim_quote", "other_id": oid,
                        "other_field": field, "jaccard": round(score, 3),
                    })

    return {
        "within_exact_duplicate_pairs": exact_duplicate_pairs,
        "within_shared_claim_quotes_paired": shared_claim_quotes,
        "cross_exact_claims": cross_exact_claims,
        "cross_exact_sources": cross_exact_sources,
        "cross_near_duplicates": cross_near_duplicates,
        "near_duplicate_threshold": near_duplicate_threshold,
    }


def classify_outcome(
    *,
    check_type: str,
    expected: str,
    actual: str,
) -> dict[str, bool]:
    """Classify every deterministic check outcome into explicit confusion-matrix flags.

    Never hardcodes False for false_confirmation or missed_contradiction.
    """
    is_contradiction_check = check_type in {"status_mismatch", "conflict_pair"}
    is_abstention_actual = actual in {
        "needs_context",
        "not_assessed",
        "UNDETERMINED",
        "UNVERIFIED",
        "NO_ROW",
        "not_assessed_by_deterministic",
    }
    is_abstention_expected = expected in {
        "needs_context",
        "not_assessed",
        "UNDETERMINED",
        "UNVERIFIED",
        "not_assessed_by_deterministic",
    }

    false_confirmation = False
    missed_contradiction = False
    false_alarm = False

    if check_type == "reservation_cue":
        false_confirmation = expected == "cue_detected" and actual == "no_cue"
        false_alarm = expected == "no_cue" and actual == "cue_detected"
    elif check_type == "status_mismatch":
        false_confirmation = expected == "status_mismatch" and actual == "no_mismatch"
        missed_contradiction = expected == "status_mismatch" and actual != "status_mismatch"
        false_alarm = expected == "no_mismatch" and actual == "status_mismatch"
    elif check_type == "conflict_pair":
        false_confirmation = expected == "conflict_detected" and actual == "no_conflict"
        missed_contradiction = expected == "conflict_detected" and actual != "conflict_detected"
        false_alarm = expected == "no_conflict" and actual == "conflict_detected"
    elif check_type == "fact_comparison":
        false_confirmation = expected == "candidate_difference" and actual == "value_match"
        false_alarm = expected == "value_match" and actual == "candidate_difference"
    elif check_type == "legal_reference":
        false_confirmation = expected in {"FAIL", "UNVERIFIED", "UNDETERMINED"} and actual == "PASS"
        false_alarm = expected == "PASS" and actual == "FAIL"

    expected_abstention = is_abstention_expected and actual == expected
    unexpected_abstention = (not is_abstention_expected) and is_abstention_actual
    if is_contradiction_check and unexpected_abstention:
        missed_contradiction = True

    return {
        "passed": actual == expected,
        "false_confirmation": false_confirmation,
        "missed_contradiction": missed_contradiction,
        "false_alarm": false_alarm,
        "expected_abstention": expected_abstention,
        "unexpected_abstention": unexpected_abstention,
    }


def _run_single_check(
    case: dict[str, Any],
    corpus_configs: dict[str, LegalCorpusConfig],
) -> str:
    ctype = case["check_type"]
    quote = case["claim_quote"]
    src_p2 = case["source_paragraphs"]["p2"]
    lang = case["language"]

    if ctype == "reservation_cue":
        return "cue_detected" if cues_for(quote, src_p2) else "no_cue"

    if ctype == "status_mismatch":
        return "status_mismatch" if status_mismatch(quote, src_p2) is not None else "no_mismatch"

    if ctype == "conflict_pair":
        # Component-level ONLY: consumes pre-extracted val_a / val_b from fixture metadata.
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
                    assessed_at="unverified-synthetic-fixture",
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
                    assessed_at="unverified-synthetic-fixture",
                ),
            )
        )
        return "conflict_detected" if pairs else "no_conflict"

    if ctype == "fact_comparison":
        extra = case["extra"]
        row = EvidenceRow(
            source_id=case["case_id"],
            document_id=case["case_id"],
            version_id=case["case_id"],
            original_sha256=hashlib.sha256(src_p2.encode()).hexdigest(),
            media_type="application/pdf",
            status="ready",
            parser_id="blind-benchmark-v2",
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
        return obs.state.value

    if ctype == "legal_reference":
        res = build_dossier_legal_check({"word/document.xml": quote}, corpus_configs[lang])
        art = case["extra"]["article"]
        matched = next((r for r in res["rows"] if r.get("article") == art), None)
        return matched["status"] if matched else "NO_ROW"

    return "not_assessed_by_deterministic"


def validate_extraction_documents(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate multi-assertion document extraction benchmark integrity."""
    if payload.get("schema") != EXTRACTION_SCHEMA:
        raise ValueError("INVALID_EXTRACTION_SCHEMA")
    docs = payload.get("documents")
    if not isinstance(docs, list) or len(docs) < 2:
        raise ValueError("EXTRACTION_BENCHMARK_REQUIRES_FR_AND_NL_DOCS")
    total_paragraphs = 0
    total_claims = 0
    multi_assertion_paragraphs = 0
    by_lang: dict[str, dict[str, int]] = {"fr": {"docs": 0, "paragraphs": 0, "claims": 0}, "nl": {"docs": 0, "paragraphs": 0, "claims": 0}}
    seen_ids: set[str] = set()
    for doc in docs:
        lang = doc["language"]
        if lang not in by_lang:
            raise ValueError(f"UNSUPPORTED_DOC_LANGUAGE:{lang}")
        by_lang[lang]["docs"] += 1
        para_map = {p["paragraph_ordinal"]: p["text"] for p in doc["paragraphs"]}
        claims_per_para: Counter[int] = Counter()
        for claim in doc["expected_claims"]:
            aid = claim["assertion_id"]
            if aid in seen_ids:
                raise ValueError(f"DUPLICATE_ASSERTION_ID:{aid}")
            seen_ids.add(aid)
            ord_no = claim["paragraph_ordinal"]
            text = para_map.get(ord_no)
            if text is None:
                raise ValueError(f"UNKNOWN_PARAGRAPH_ORDINAL:{aid}:{ord_no}")
            start, end = claim["start"], claim["end"]
            if text[start:end] != claim["exact_quote"]:
                raise ValueError(f"ASSERTION_SPAN_MISMATCH:{aid}")
            claims_per_para[ord_no] += 1
        for ord_no in para_map:
            total_paragraphs += 1
            by_lang[lang]["paragraphs"] += 1
            if claims_per_para[ord_no] < 2:
                raise ValueError(f"PARAGRAPH_MUST_HAVE_MULTIPLE_ASSERTIONS:{doc['document_id']}:p{ord_no}")
            multi_assertion_paragraphs += 1
        total_claims += len(doc["expected_claims"])
        by_lang[lang]["claims"] += len(doc["expected_claims"])
    return {
        "document_count": len(docs),
        "total_paragraphs": total_paragraphs,
        "multi_assertion_paragraphs": multi_assertion_paragraphs,
        "total_annotated_claims": total_claims,
        "by_language": by_lang,
    }


def score_extraction_document(doc: dict[str, Any], predicted_claims: list[dict[str, Any]]) -> dict[str, Any]:
    """Score predicted anchored claims against multi-assertion ground truth using exact spans."""
    snap_placeholder = hashlib.sha256(doc["document_id"].encode("utf-8")).hexdigest()
    labels = {
        "complete": True,
        "language": doc["language"],
        "snapshot_hash": snap_placeholder,
        "draft_sha256": doc["draft_sha256"],
        "claims": doc["expected_claims"],
    }
    para_map = {p["paragraph_ordinal"]: p["text"] for p in doc["paragraphs"]}
    valid_preds: list[dict[str, Any]] = []
    unanchored_rejected = 0
    for pred in predicted_claims:
        text = para_map.get(pred.get("paragraph_ordinal"))
        start, end = pred.get("start"), pred.get("end")
        quote = pred.get("exact_quote")
        if (
            text is None
            or type(start) is not int
            or type(end) is not int
            or not (0 <= start < end <= len(text))
            or (quote is not None and text[start:end] != quote)
        ):
            unanchored_rejected += 1
            continue
        valid_preds.append({
            "part": pred.get("part", "word/document.xml"),
            "paragraph_ordinal": pred["paragraph_ordinal"],
            "start": start,
            "end": end,
        })

    queue = {
        "snapshot_hash": snap_placeholder,
        "draft_sha256": doc["draft_sha256"],
        "claims": valid_preds,
    }
    span_scores = score_reviewed_spans(queue, labels)
    expected_by_para: dict[int, set[tuple[int, int]]] = {}
    for c in doc["expected_claims"]:
        expected_by_para.setdefault(c["paragraph_ordinal"], set()).add((c["start"], c["end"]))
    pred_by_para: dict[int, set[tuple[int, int]]] = {}
    for p in valid_preds:
        pred_by_para.setdefault(p["paragraph_ordinal"], set()).add((p["start"], p["end"]))

    fully_recovered = sum(
        1 for ord_no, exp_spans in expected_by_para.items() if exp_spans.issubset(pred_by_para.get(ord_no, set()))
    )
    missed_set = set(span_scores["missed_locations"])
    missed_ids = [
        c["assertion_id"]
        for c in doc["expected_claims"]
        if (c["part"], c["paragraph_ordinal"], c["start"], c["end"]) in missed_set
    ]
    return {
        "document_id": doc["document_id"],
        "language": doc["language"],
        "exact_span": span_scores["exact_span"],
        "multi_assertion_paragraphs_total": len(expected_by_para),
        "multi_assertion_paragraphs_fully_recovered": fully_recovered,
        "missed_assertion_ids": missed_ids,
        "unanchored_rejected": unanchored_rejected,
        "extra_locations_count": len(span_scores["extra_locations"]),
    }


def _empty_metrics() -> dict[str, int]:
    return {
        "cases": 0,
        "passed": 0,
        "false_confirmations": 0,
        "missed_contradictions": 0,
        "false_alarms": 0,
        "expected_abstentions": 0,
        "unexpected_abstentions": 0,
    }


def run_offline_benchmark(
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    corpus_path: Path = DEFAULT_CORPUS,
    extraction_path: Path = DEFAULT_EXTRACTION,
    frozen_path: Path = DEFAULT_FROZEN,
    other_manifest_path: Path | None = DEFAULT_OTHER_MANIFEST,
    verify_freeze: bool = True,
) -> dict[str, Any]:
    """Run the synthetic regression benchmark & validate extraction fixture (0 paid calls)."""
    freeze_status = verify_frozen_checksums(frozen_path, base_dir=manifest_path.parent) if verify_freeze else {"verified": False}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    corpus_raw, corpus_configs = load_corpus_fixture(corpus_path)
    extraction_raw = json.loads(extraction_path.read_text(encoding="utf-8"))
    extraction_summary = validate_extraction_documents(extraction_raw)

    other_manifest = (
        json.loads(other_manifest_path.read_text(encoding="utf-8"))
        if other_manifest_path is not None and other_manifest_path.is_file()
        else None
    )
    overlap_audit = audit_duplicate_content(manifest, other_manifest)

    component_overall = _empty_metrics()
    component_by_lang = {"fr": _empty_metrics(), "nl": _empty_metrics()}
    component_preextracted = _empty_metrics()
    component_raw_text = _empty_metrics()
    by_category: dict[str, dict[str, Any]] = {
        cat: {"total": 0, "component_applicable": 0, "component_passed": 0, "semantic_only": 0}
        for cat in REQUIRED_CATEGORIES
    }
    failures: list[dict[str, Any]] = []
    semantic_only_count = 0

    for case in manifest["cases"]:
        cat = case["category"]
        lang = case["language"]
        ctype = case["check_type"]
        expected = case["deterministic_expected"]
        by_category[cat]["total"] += 1

        if expected == "not_assessed_by_deterministic":
            semantic_only_count += 1
            by_category[cat]["semantic_only"] += 1
            continue

        actual = _run_single_check(case, corpus_configs)
        outcome = classify_outcome(check_type=ctype, expected=expected, actual=actual)

        by_category[cat]["component_applicable"] += 1
        targets = [
            component_overall,
            component_by_lang[lang],
            component_preextracted if ctype in PREEXTRACTED_COMPONENT_CHECKS else component_raw_text,
        ]
        for bucket in targets:
            bucket["cases"] += 1
            if outcome["passed"]:
                bucket["passed"] += 1
            if outcome["false_confirmation"]:
                bucket["false_confirmations"] += 1
            if outcome["missed_contradiction"]:
                bucket["missed_contradictions"] += 1
            if outcome["false_alarm"]:
                bucket["false_alarms"] += 1
            if outcome["expected_abstention"]:
                bucket["expected_abstentions"] += 1
            if outcome["unexpected_abstention"]:
                bucket["unexpected_abstentions"] += 1

        if outcome["passed"]:
            by_category[cat]["component_passed"] += 1
        else:
            failures.append({
                "case_id": case["case_id"],
                "category": cat,
                "language": lang,
                "check_type": ctype,
                "expected": expected,
                "actual": actual,
                "outcome": outcome,
            })

    return {
        "schema": REPORT_SCHEMA,
        "benchmark_role": manifest.get("benchmark_role", "synthetic_regression_benchmark"),
        "independent_lawyer_review": manifest.get("independent_lawyer_review", "pending"),
        "frozen_integrity": freeze_status,
        "corpus_provenance": {
            "provenance_verified": corpus_raw["provenance_verified"],
            "provenance_status": corpus_raw["provenance_status"],
            "corpus_sha256": _sha256_file(corpus_path),
        },
        "overlap_audit": overlap_audit,
        "paid_ai_calls": 0,
        "component_level": {
            "note": (
                "Single-module deterministic checks on supplied passages. "
                "conflict_pair uses pre-extracted val_a/val_b and is separated under preextracted_only."
            ),
            "overall": component_overall,
            "by_language": component_by_lang,
            "raw_text_modules_only": component_raw_text,
            "preextracted_only": component_preextracted,
            "failures": failures,
        },
        "end_to_end": {
            "status": "not_run_requires_authorized_live_luna_and_decision1",
            "semantic_only_cases_pending": semantic_only_count,
            "multi_assertion_extraction_fixture": extraction_summary,
            "luna_live_extraction": "not_run_zero_paid_ai",
            "decision1_live_semantic": "not_run_zero_paid_ai",
            "planned_live_budget": {
                "existing_models_only": [
                    "azure/gpt-6-luna@francecentral",
                    "azure/decision-1@francecentral",
                ],
                "zero_automatic_retries": True,
                "claims_100_luna_pass1_blocks": 13,
                "claims_100_luna_pass2_blocks_max": 13,
                "claims_100_decision1_calls": 100,
                "extraction_docs_luna_calls_max": 4,
                "total_calls_claims_100_max": 126,
                "estimated_cost_usd_range": "$0.015 - $0.035",
            },
        },
        "total_cases": len(manifest["cases"]),
        "fr_total": 50,
        "nl_total": 50,
        "by_category": by_category,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run synthetic regression & extraction benchmark offline (0 AI calls).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_offline_benchmark(args.manifest)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    comp = report["component_level"]["overall"]
    return 0 if comp["passed"] == comp["cases"] and comp["false_confirmations"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
