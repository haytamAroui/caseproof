"""Offline, fixed-register evaluation of the CaseProof pleading review queue."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from docx import Document

from infrastructure.parsers.docx_claim_discovery import ClaimCandidate, discover_docx_claim_candidates

REGISTER = Path(__file__).resolve().parents[1] / "tests/fixtures/pleading_triage_benchmark_v1.json"
SLOTS_PER_DOSSIER = 3
LABELS = {"material_gap", "other_layer", "control"}


def _document(paragraphs: list[dict[str, str]]) -> tuple[bytes, str, list[tuple[int, int, str]]]:
    word = Document()
    start = 0
    anchors = []
    for row in paragraphs:
        text = row["text"]
        word.add_paragraph(text)
        end = start + len(text)
        anchors.append((start, end, row["id"]))
        start = end + 1
    stream = BytesIO()
    word.save(stream)
    return stream.getvalue(), "\n".join(row["text"] for row in paragraphs), anchors


def _anchor(candidate: ClaimCandidate, text: str, spans: list[tuple[int, int, str]]) -> str | None:
    if candidate.region != "word/document.xml" or text[candidate.start:candidate.end] != candidate.text:
        return None
    ids = [row for start, end, row in spans if start <= candidate.start < candidate.end <= end]
    return ids[0] if len(ids) == 1 else None


def _score(
    queue: list[tuple[ClaimCandidate, str | None]], labels: dict[str, str],
) -> dict[str, Any]:
    used = queue[:SLOTS_PER_DOSSIER]
    targets = {key for key, label in labels.items() if label == "material_gap"}
    hits: set[str] = set()
    non_targets: Counter[str] = Counter()
    for _, row in used:
        if row is not None and row in targets and row not in hits:
            hits.add(row)
        elif row is not None and row in targets:
            non_targets["repeat_target"] += 1
        else:
            non_targets[labels[row] if row is not None else "unlocated"] += 1
    return {
        "hits": len(hits),
        "misses": len(targets - hits),
        "slots_used": len(used),
        "non_target_slots": sum(non_targets.values()),
        "other_layer_slots": non_targets["other_layer"],
        "control_slots": non_targets["control"],
        "unlocated_slots": non_targets["unlocated"],
        "repeat_target_slots": non_targets["repeat_target"],
        "missed_paragraph_ids": sorted(targets - hits),
    }


def _priority(item: tuple[ClaimCandidate, str | None]) -> tuple[bool, bool]:
    """Match the visible stable UI sort, not the gold labels."""
    row = item[0]
    return not row.review_cues, bool(row.nearby_reference_ids)


def _totals(results: list[dict[str, Any]], method: str) -> dict[str, int]:
    return {
        key: sum(result[method][key] for result in results)
        for key in ("hits", "misses", "slots_used", "non_target_slots", "other_layer_slots",
                    "control_slots", "unlocated_slots", "repeat_target_slots")
    }


def measure() -> dict[str, Any]:
    raw = REGISTER.read_bytes()
    register = json.loads(raw)
    results = []
    ids: set[str] = set()
    elapsed = []
    total_labels: Counter[str] = Counter()
    for dossier in register:
        dossier_id = dossier["id"]
        language = dossier["lang"]
        paragraphs = dossier["paragraphs"]
        labels = {row["id"]: row["label"] for row in paragraphs}
        if (
            dossier_id in ids or language not in {"fr", "nl"} or len(labels) != len(paragraphs)
            or not set(labels.values()) <= LABELS
            or any(not row["rationale"].strip() or "\n" in row["text"] for row in paragraphs)
        ):
            raise ValueError("Invalid benchmark register")
        ids.add(dossier_id)
        total_labels.update(labels.values())
        original, text, spans = _document(paragraphs)
        start = perf_counter()
        discovery = discover_docx_claim_candidates(original)
        elapsed.append((perf_counter() - start) * 1000)
        anchored = [(row, _anchor(row, text, spans)) for row in discovery.candidates]
        queued = [(row, key) for row, key in anchored if row.reference_hint == "not_detected"]
        targets = {key for key, label in labels.items() if label == "material_gap"}
        queued_targets = targets & {key for _, key in queued}
        cues_by_label = Counter(labels[key] if key else "unlocated" for row, key in queued if row.review_cues)
        results.append({
            "id": dossier_id,
            "language": language,
            "package_scan_partial": discovery.coverage["status"] == "partial",
            "unscanned_parts": discovery.coverage["unscanned_parts"],
            "omitted_candidate_segments": discovery.coverage["omitted_candidate_segments"],
            "paragraphs_without_matched_candidate": sorted(set(labels) - {key for _, key in anchored}),
            "unlocated_candidate_count": sum(key is None for _, key in anchored),
            "queued_passages": len(queued),
            "queued_target_paragraphs": len(queued_targets),
            "cues_by_label": dict(cues_by_label),
            "document_order": _score(queued, labels),
            "review_priority": _score(sorted(queued, key=_priority), labels),
        })
    return {
        "scope": "author_labelled_synthetic_pleading_triage_not_legal_verification",
        "register_sha256": hashlib.sha256(raw).hexdigest(),
        "dossier_count": len(results),
        "paragraphs_by_label": dict(total_labels),
        "slots_per_dossier": SLOTS_PER_DOSSIER,
        "queued_target_paragraphs": sum(r["queued_target_paragraphs"] for r in results),
        "dossiers_with_partial_scan": sum(row["package_scan_partial"] for row in results),
        "cue_counts_by_label": {
            label: sum(r["cues_by_label"].get(label, 0) for r in results) for label in sorted(LABELS)
        },
        "document_order": _totals(results, "document_order"),
        "review_priority": _totals(results, "review_priority"),
        "by_language": {
            lang: {
                method: _totals([r for r in results if r["language"] == lang], method)
                for method in ("document_order", "review_priority")
            }
            for lang in ("fr", "nl")
        },
        "median_local_scan_ms": round(median(elapsed), 2),
        "practitioner_review_minutes": None,
        "dossiers": results,
    }


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
