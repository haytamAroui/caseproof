"""Offline statutory verification measurements. No acquisition, provider or release authority."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from application.litigation.legal_decision_contract import (
    RUBRIC_VERSION_V6,
    SourceRelevanceUnclear,
    parse_legal_decision_answers,
)
from application.litigation.private_statutory_scoring import (
    CurrentReviewedSources,
    has_current_source,
    private_target,
)
from application.litigation.semantic_reliability_benchmark import WARN_DISPOSITIONS, model_input
from application.litigation.statutory_occurrence import UnassessedArticleInventory

SCHEMA = "caseproof-statutory-benchmark-v1"
DEFAULT = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "be_law_review_v1"
CASE_PIN = "883465016fbe72118ab135fbbb2e2b7b1e123776217202799763b104a674cceb"
LABEL_PIN = "9916e10156f669e11532ce4d9d2a745fb06778fde327d1378a295ce68d88bc31"
LANES = ("engine", "raw_ai", "combined", "human")
OUTCOMES = {"no_issue_suggested", "warning", "abstain"}
STATUSES = {"PASS", "FAIL", "UNVERIFIED", "UNDETERMINED", "UNASSESSED"}
AVAILABILITY = {"evaluated", "refused", "skipped", "failed"}
_HEX = re.compile("[0-9a-f]{64}")
_ID = re.compile("[A-Za-z0-9_.-]{1,72}")


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_pinned(path: Path, expected: str) -> dict[str, Any]:
    raw = path.read_bytes()
    if not _HEX.fullmatch(expected) or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"{path.name}: manifest digest mismatch")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("invalid manifest")
    return value


def input_id(case: Mapping[str, Any]) -> str:
    # Binding changes on a wording, locale, edition, rollout schema or rubric change.
    return digest([SCHEMA, RUBRIC_VERSION_V6, case["id"], case["language"], case["input"]])


def blind_payload(case: Mapping[str, Any]) -> dict[str, Any]:
    return model_input({"case_id": case["id"], "claim_quote": case["input"]["claim_quote"],
                        "source_paragraphs": case["input"]["source_paragraphs"]})


def _span(row: Mapping[str, Any]) -> tuple[str, int, int]:
    if not (isinstance(row.get("region"), str) and row["region"] and type(row.get("start")) is int
            and type(row.get("end")) is int and 0 <= row["start"] < row["end"]):
        raise ValueError("invalid occurrence")
    return row["region"], row["start"], row["end"]


def _index(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for row in rows:
        cid = row.get("id")
        if not isinstance(cid, str) or not _ID.fullmatch(cid) or cid in result:
            raise ValueError("invalid or duplicate case ID")
        result[cid] = row
    return result


def freeze(inputs: dict[str, Any], labels: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if inputs.get("schema") != "be-statutory-input-v1" or labels.get("schema") != "be-statutory-label-v1":
        raise ValueError("unknown manifest schema")
    origin = inputs.get("origin")
    if origin not in {"development_synthetic", "private_for_review"} or labels.get("origin") != origin:
        raise ValueError("invalid or mismatched cohort")
    if not isinstance(inputs.get("cases"), list) or not isinstance(labels.get("labels"), list):
        raise ValueError("case and label arrays required")
    by_id, gold = _index(inputs["cases"]), _index(labels["labels"])
    if not by_id or by_id.keys() != gold.keys():
        raise ValueError("every case must have a label record, including disputed cases")
    pairs: dict[str, list[str]] = {}
    for cid, c in by_id.items():
        lab = gold[cid]
        if (set(c) != {"id", "language", "pair", "input"} or c["language"] not in {"fr", "nl"}
                or not isinstance(c["pair"], str) or not _ID.fullmatch(c["pair"])):
            raise ValueError("invalid paired case")
        pairs.setdefault(c["pair"], []).append(c["language"])
        inp = c["input"]
        if (not isinstance(inp, dict) or set(inp) != {"claim_quote", "source_paragraphs", "pack_sha256", "region", "source_mode"}
                or not isinstance(inp["claim_quote"], str) or not inp["claim_quote"].strip()
                or not isinstance(inp["region"], str) or not inp["region"] or not _HEX.fullmatch(inp["pack_sha256"])
                or not isinstance(inp["source_paragraphs"], dict)
                or not all(isinstance(s, str) and s.strip() for s in inp["source_paragraphs"].values())):
            raise ValueError("invalid blind input")
        if (origin == "development_synthetic" and lab.get("review_status") != "developer_synthetic") or (
            origin == "private_for_review" and lab.get("review_status") not in {"adjudicated", "disputed", "pending"}
        ):
            raise ValueError("invalid reviewer provenance")
        if lab["review_status"] == "adjudicated" and (not isinstance(lab.get("adjudication_receipt"), str)
                or not _HEX.fullmatch(lab["adjudication_receipt"])):
            raise ValueError("independent adjudication receipt reference required")
        if lab.get("advice") not in OUTCOMES | {"not_applicable"} or not isinstance(lab.get("targets"), list):
            raise ValueError("invalid advisory or occurrence labels")
        spans = set()
        for row in lab["targets"]:
            span = _span(row)
            if (span in spans or span[0] != inp["region"] or span[2] > len(inp["claim_quote"])
                    or row["target"] not in STATUSES or not isinstance(row.get("article"), str)):
                raise ValueError("invalid expected occurrence")
            if row["target"] in {"PASS", "FAIL"} and (not isinstance(row.get("derived_sha256"), str)
                    or not _HEX.fullmatch(row["derived_sha256"]) or not row.get("edition")):
                raise ValueError("missing expected source identity")
            if origin == "private_for_review" and lab["review_status"] == "adjudicated" and row["target"] in {"PASS", "FAIL"}:
                private_target(row, c["language"])
                if not isinstance(lab.get("matter_id"), str) or not _ID.fullmatch(lab["matter_id"]):
                    raise ValueError("adjudicated private matter identity required")
            spans.add(span)
    if any(sorted(languages) != ["fr", "nl"] for languages in pairs.values()):
        raise ValueError("exactly one FR and one NL required per pair")
    return list(by_id.values()), gold


def holdout_check(cases: Sequence[dict[str, Any]], development: Sequence[dict[str, Any]]) -> None:
    def norm(text: str) -> str:
        return " ".join(text.casefold().split())

    def claim(c: dict[str, Any]) -> str:
        return norm(c["input"]["claim_quote"])

    def sources(rows: Sequence[dict[str, Any]]) -> set[str]:
        return {norm(text) for c in rows for text in c["input"]["source_paragraphs"].values()}

    if {claim(c) for c in cases} & {claim(c) for c in development}:
        raise ValueError("held-out claim duplicates development wording")
    if sources(cases) & sources(development):
        raise ValueError("held-out evidence duplicates development source content")


def _rate(n: int, total: int) -> dict[str, Any]:
    if not total:
        return {"numerator": n, "denominator": 0, "pct": None, "wilson95_pct": None}
    p, z = n / total, 1.959963984540054
    scale = 1 + z*z/total
    centre = (p + z*z/(2*total)) / scale
    margin = z * math.sqrt(p*(1-p)/total + z*z/(4*total*total)) / scale
    return {"numerator": n, "denominator": total, "pct": round(p*100, 2),
            "wilson95_pct": [round(max(0., centre-margin)*100, 2), round(min(1., centre+margin)*100, 2)]}


def _raw(case: dict[str, Any], record: dict[str, Any]) -> str:
    if record.get("state") == "not_evaluated" and record.get("reason") == "insufficient_context":
        return "abstain"
    result = record.get("answers")
    if not isinstance(result, dict):
        raise ValueError("missing raw Decision-1 answers")
    try:
        advisory = parse_legal_decision_answers(record, blind_payload(case)["source_options"], rubric_version=RUBRIC_VERSION_V6)
    except SourceRelevanceUnclear:
        return "abstain"
    value = advisory["disposition"]
    if value in WARN_DISPOSITIONS:
        return "warning"
    if value in {"insufficient_context", "source_unclear"}:
        return "abstain"
    if value == "no_issue_suggested":
        return value
    raise ValueError("unsupported Decision-1 disposition")


def _engine(
    lab: dict[str, Any], result: dict[str, Any], *, private: bool, language: str,
    library: CurrentReviewedSources | None, observed_matter: str | None,
) -> dict[str, Any]:
    if not isinstance(result.get("rows"), list) or result.get("status") not in {
        "checked_scope", "partial_scope", "not_configured", "corpus_unavailable"
    }:
        raise ValueError("invalid engine observation")
    expected = {_span(r): r for r in lab["targets"]}
    observed: dict[tuple[str, int, int], dict[str, Any]] = {}
    for r in result["rows"]:
        key = _span(r)
        if key in observed or r.get("status") not in STATUSES - {"UNASSESSED"}:
            raise ValueError("duplicate or invalid engine occurrence")
        observed[key] = r
    unavailable = result["status"] in {"not_configured", "corpus_unavailable"}
    if unavailable and observed:
        raise ValueError("unavailable engine returned evaluated occurrences")
    inventory = result.get("unassessed_article_inventory")
    unassessed: set[tuple[str, int, int]] = set()
    limited_inventory = False
    if inventory is not None:
        if not unavailable:
            raise ValueError("source-less inventory cannot replace a checked source")
        scanned = UnassessedArticleInventory.model_validate(inventory)
        limited_inventory = bool(scanned.omitted_locations or scanned.skipped_regions)
        for location in scanned.locations:
            as_row = location.model_dump()
            key = _span(as_row)
            unassessed.add(key)
            observed[key] = {**as_row, "status": "UNASSESSED"}
    common = set(expected) & set(observed)
    matches = {k for k in common if observed[k].get("article") == expected[k]["article"]}
    clear = {k for k, row in observed.items() if row["status"] == "PASS"}
    decisive = {k for k, row in expected.items() if row["target"] in {"PASS", "FAIL"}}
    # A missing source is not a substituted one. A positively evaluated row must bind the right edition.
    checked = {k for k in matches if observed[k]["status"] in {"PASS", "FAIL"}}
    substitutions = {k for k in checked & decisive if (
        observed[k].get("source_sha256") != expected[k]["derived_sha256"]
        or observed[k].get("corpus_version") != expected[k]["edition"] or (
            expected[k].get("edition_source") is not None
            and expected[k]["edition_source"] != observed[k].get("edition_source")) or (
            private and observed[k].get("edition_resolution") is not None
            and expected[k].get("edition_resolution") != observed[k]["edition_resolution"]))}
    untrusted = {k for k in checked & decisive if private and not has_current_source(
        library=library, matter=lab.get("matter_id"), observed_matter=observed_matter,
        target=expected[k], row=observed[k], check=result, language=language,
    )}
    correct = {k for k in matches if observed[k]["status"] == expected[k]["target"]} - substitutions - untrusted
    # The inventory confirms only draft syntax. Refusal credit requires an expected,
    # explicit, anchored occurrence: an empty/legacy unavailable header alone is not enough.
    return {"tp": len(matches), "detected": len(observed), "expected": len(expected), "matched": len(correct),
            "false_clear": bool(clear - {k for k in matches if expected[k]["target"] == "PASS"} or clear & (substitutions | untrusted)),
            "authority_unproven": bool(untrusted),
            "substitution": bool(substitutions), "scope_unavailable": unavailable,
            "correct_source_abstentions": len(correct & unassessed), "located_without_source": len(unassessed),
            "correct_decisive": len(correct & decisive), "missed": len(expected) - len(matches),
            "extra": len(observed) - len(matches),
            "scope_partial": limited_inventory or result["status"] == "partial_scope" or bool(result.get("omitted_rows"))}


def evaluate(
    cases: Sequence[dict[str, Any]], gold: Mapping[str, dict[str, Any]], observations: Sequence[dict[str, Any]],
    *, origin: str, current_sources: CurrentReviewedSources | None = None,
) -> dict[str, Any]:
    cohort_statuses = {"development_synthetic": {"developer_synthetic"},
                       "private_for_review": {"adjudicated", "pending", "disputed"}}
    if origin not in cohort_statuses or any(gold[c["id"]]["review_status"] not in cohort_statuses[origin] for c in cases):
        raise ValueError("unapproved score cohort or mismatched label provenance")
    index = {c["id"]: c for c in cases}
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for row in observations:
        cid, lane = row.get("id"), row.get("lane")
        if not isinstance(cid, str) or not isinstance(lane, str) or cid not in index or lane not in LANES or (cid, lane) in seen:
            raise ValueError("unexpected/duplicate observation")
        if row.get("input_sha256") != input_id(index[cid]) or row.get("state") not in AVAILABILITY:
            raise ValueError("stale input, wrong rubric, or invalid observation state")
        if row["state"] == "evaluated" and (not isinstance(row.get("result"), dict)
                or not isinstance(row.get("evidence_ref"), str) or not _HEX.fullmatch(row["evidence_ref"])):
            raise ValueError("evaluated observation requires result and capture digest")
        seen[(cid, lane)] = row
    report: dict[str, Any] = {"schema": SCHEMA, "origin": origin, "release_approved": False,
        "practitioner_signoff_verified": False, "cases": len(cases), "lanes": {}, "excluded": []}
    for lane in LANES:
        groups: dict[str, Any] = {}
        for lang in ("fr", "nl"):
            count: Counter[str] = Counter()
            false_clears: list[str] = []
            substitutions: list[str] = []
            unproven: list[str] = []
            missed: list[str] = []
            extra: list[str] = []
            pairs: dict[str, bool] = {}
            for c in cases:
                if c["language"] != lang:
                    continue
                cid, label = c["id"], gold[c["id"]]
                if label["review_status"] in {"disputed", "pending"}:
                    if lane == "engine":
                        report["excluded"].append({"id": cid, "reason": label["review_status"]})
                    count["unadjudicated"] += 1
                    continue
                expected = label["advice"]
                obs = seen.get((cid, lane))
                state = obs["state"] if obs else "missing"
                count[state] += 1
                if lane == "engine":
                    count["expected_total"] += len(label["targets"])
                    count["expected_decisive"] += sum(r["target"] in {"PASS", "FAIL"} for r in label["targets"])
                    count["expected_source_abstentions"] += sum(r["target"] == "UNASSESSED" for r in label["targets"])
                    if label["targets"] and state != "evaluated":
                        missed.append(cid)
                if expected == "warning":
                    count["all_expected_warning"] += 1
                if state != "evaluated":
                    continue
                assert obs is not None
                if lane == "engine":
                    if obs["result"].get("claim_support") != "not_assessed":
                        raise ValueError("the objective engine must not adjudicate legal support")
                    if obs["result"].get("status") in {"checked_scope", "partial_scope"} and (
                        obs["result"].get("corpus_pack_sha256") != c["input"]["pack_sha256"]
                    ):
                        raise ValueError("engine observed a different pack from the pinned input")
                    result = _engine(label, obs["result"], private=origin == "private_for_review",
                                     language=lang, library=current_sources, observed_matter=obs.get("matter_id"))
                    if result["authority_unproven"]:
                        unproven.append(cid)
                    count["critical_evaluated"] += not label["targets"] or any(r["target"] != "PASS" for r in label["targets"])
                    for name in ("tp", "detected", "expected", "matched", "scope_unavailable", "scope_partial",
                                 "correct_source_abstentions", "located_without_source", "correct_decisive"):
                        count[name] += result[name]
                    if result["false_clear"]:
                        false_clears.append(cid)
                    if result["substitution"]:
                        substitutions.append(cid)
                    if result["missed"]:
                        missed.append(cid)
                    if result["extra"]:
                        extra.append(cid)
                    pairs[c["pair"]] = (result["matched"] == result["expected"] == result["detected"]
                                         and not result["substitution"] and not result["scope_partial"]
                                         and (not result["scope_unavailable"] or
                                              result["correct_source_abstentions"] == result["expected"] > 0))
                elif expected != "not_applicable":
                    value = _raw(c, obs["result"]) if lane == "raw_ai" else obs["result"].get("disposition")
                    if value not in OUTCOMES:
                        raise ValueError("unsupported review outcome")
                    count["scored"] += 1
                    count["critical_evaluated"] += expected != "no_issue_suggested"
                    count["correct"] += value == expected
                    count["abstentions"] += value == "abstain"
                    count["expected_warning"] += expected == "warning"
                    count["warning_hit"] += expected == "warning" and value == "warning"
                    count["expected_no_concern"] += expected == "no_issue_suggested"
                    count["unjustified_warning"] += expected == "no_issue_suggested" and value == "warning"
                    if expected != "no_issue_suggested" and value == "no_issue_suggested":
                        false_clears.append(cid)
                    pairs[c["pair"]] = value == expected
            item: dict[str, Any] = {"states": {k: count[k] for k in (*sorted(AVAILABILITY), "missing", "unadjudicated")},
                "critical_false_clear_ids": false_clears,
                "false_clear_cases_per_evaluated": _rate(len(false_clears), count["evaluated"] if lane == "engine" else count["scored"]),
                "evaluated_critical_cases": count["critical_evaluated"], "per_pair": pairs}
            if lane == "engine":
                item.update({"citation_precision": _rate(count["tp"], count["detected"]),
                    "citation_recall_all_labeled": _rate(count["tp"], count["expected_total"]),
                    "exact_engine_outcome_all_targets": _rate(count["matched"], count["expected_total"]),
                    "missed_occurrence_case_ids": missed, "extra_occurrence_case_ids": extra,
                    "exact_decisive_source_outcome_all_decisive_targets": _rate(count["correct_decisive"], count["expected_decisive"]),
                    "correct_unavailable_source_abstentions_all_expected": _rate(count["correct_source_abstentions"], count["expected_source_abstentions"]),
                    "locations_identified_without_source": count["located_without_source"],
                    "source_edition_substitution_ids": substitutions, "unavailable_scope_count": count["scope_unavailable"],
                    "partial_scope_count": count["scope_partial"]})
                if origin == "private_for_review":
                    item["decisive_source_authority_unproven_ids"] = unproven
            else:
                item.update({"evaluated_outcome_accuracy": _rate(count["correct"], count["scored"]),
                    "warning_recall_evaluated": _rate(count["warning_hit"], count["expected_warning"]),
                    "warning_recall_all_labeled": _rate(count["warning_hit"], count["all_expected_warning"]),
                    "unjustified_warning_rate": _rate(count["unjustified_warning"], count["expected_no_concern"]),
                    "abstentions": count["abstentions"]})
            groups[lang] = item
        fr, nl = (groups[lang].pop("per_pair") for lang in ("fr", "nl"))
        comparable = fr.keys() & nl.keys()
        groups["matched_pairs"] = {"evaluated_both": len(comparable), "without_both": len({c["pair"] for c in cases})-len(comparable),
            "asymmetric_errors": sorted(k for k in comparable if fr[k] != nl[k]),
            "absolute_accuracy_gap_pp": round(abs(sum(fr[k] - nl[k] for k in comparable))*100 / len(comparable), 2)
                                       if comparable else None}
        report["lanes"][lane] = groups
    return report
