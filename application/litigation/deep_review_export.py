"""Four-compartment export projection separating Tier-1, AI leads, human decisions, and coverage.

Preserves existing signed exports untouched by default. When an authorized,
same-snapshot deep-review bundle is explicitly included, this serializer enforces
strict separation across four compartments:
1. Deterministic engine controls (Tier 1 — immutable)
2. Non-authoritative AI leads (Luna / Decision-1 — review hints only)
3. Persisted human lawyer decisions (never blended with AI)
4. Coverage & unexamined scope (including ``analyzed_means_verified = False``)
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from application.litigation.luna_multipass_orchestrator import QUEUE_SCHEMA, combine_tier1_and_ai_advisory

FOUR_COMPARTMENT_SCHEMA = "caseproof-four-compartment-export-v1"
CLIENT_ONE_LINER_FR = (
    "CaseProof vérifie les références et les pièces ; "
    "l’IA signale les raisonnements à relire ; vous décidez avant le dépôt."
)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _fenced_section(title: str, value: object) -> str:
    serialized = _canonical(value)
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", serialized)), default=0))
    return f"## {title}\n\n{fence}json\n{serialized}\n{fence}\n\n"


def build_four_compartment_export(
    *,
    frozen_report: Mapping[str, Any],
    luna_queue: Mapping[str, Any] | None = None,
    decision1_advisories: Sequence[Mapping[str, Any]] = (),
    revision_invalidation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble an immutable four-compartment export bound to one frozen snapshot."""
    snapshot_hash = frozen_report.get("snapshot_hash")
    case_id = frozen_report.get("case_id")
    brief_id = frozen_report.get("brief_id")
    if (
        not isinstance(snapshot_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", snapshot_hash)
        or not isinstance(case_id, str)
        or not case_id
        or not isinstance(brief_id, str)
        or not brief_id
    ):
        raise ValueError("frozen report scope required for four-compartment export")

    if luna_queue is not None:
        if (
            luna_queue.get("schema") != QUEUE_SCHEMA
            or luna_queue.get("snapshot_hash") != snapshot_hash
            or luna_queue.get("brief_id") != brief_id
            or luna_queue.get("case_id") != case_id
        ):
            raise ValueError("stale or mismatched Luna queue cannot be included in export")

    advisories_by_ref: dict[str, Mapping[str, Any]] = {}
    for adv in decision1_advisories:
        if not isinstance(adv, Mapping):
            raise ValueError("malformed Decision-1 advisory")
        adv_snap = adv.get("snapshot_hash")
        if adv_snap is not None and adv_snap != snapshot_hash:
            raise ValueError("stale Decision-1 advisory from another snapshot cannot be exported")
        ref = adv.get("reference_id") or adv.get("queue_item_id")
        if isinstance(ref, str) and ref:
            advisories_by_ref[ref] = adv

    # ---------------- Compartment 1: Deterministic Engine (Tier 1) ----------------
    compartment_1: dict[str, Any] = {
        "title": "1. Contrôle déterministe du moteur (Tier 1)",
        "tier1_mutated": False,
        "snapshot_hash": snapshot_hash,
        "findings": copy.deepcopy(frozen_report.get("findings", [])),
        "legal_check": copy.deepcopy(frozen_report.get("legal_check")),
        "abstentions": copy.deepcopy(frozen_report.get("abstentions", [])),
        "verification_contract": copy.deepcopy(frozen_report.get("verification_contract", {})),
    }

    # ---------------- Compartment 2: Non-Authoritative AI Leads ----------------
    ai_items: list[dict[str, Any]] = []
    tier1_conflicts: list[dict[str, Any]] = []
    if luna_queue is not None:
        for claim in luna_queue.get("claims", []):
            if not isinstance(claim, Mapping):
                continue
            tier1_ctx = claim.get("tier1_context")
            ref_id = (
                str(tier1_ctx["reference_id"])
                if isinstance(tier1_ctx, Mapping) and isinstance(tier1_ctx.get("reference_id"), str)
                else None
            )
            qid = str(claim.get("queue_item_id") or "")
            matched_adv = advisories_by_ref.get(qid) or (advisories_by_ref.get(ref_id) if ref_id else None)
            elig = str(claim.get("decision1_eligibility") or "")
            if matched_adv is not None:
                ui_status = (
                    "advisory_available"
                    if matched_adv.get("state") == "advisory_only"
                    else "insufficient_source"
                )
            elif elig == "skipped_tier1_already_caught":
                ui_status = "skipped_tier1_caught"
            else:
                ui_status = "no_ai_advice"

            tier1_finding_stub: Mapping[str, Any] = (
                {
                    "status": tier1_ctx.get("tier1_status"),
                    "reason": tier1_ctx.get("tier1_reason"),
                }
                if isinstance(tier1_ctx, Mapping)
                else {}
            )
            combined = combine_tier1_and_ai_advisory(
                tier1_finding=tier1_finding_stub,
                ai_advisory_response=matched_adv,
            )
            if combined["ai_conflict_with_tier1_rejection"]:
                tier1_conflicts.append(
                    {
                        "queue_item_id": qid,
                        "reference_id": ref_id,
                        "tier1_status": combined["tier1_status"],
                        "tier1_reason": combined["tier1_reason"],
                        "ai_disposition": combined["ai_disposition"],
                        "note": "Engine rejection remains authoritative; AI opinion cannot clear it.",
                    }
                )
            ai_items.append(
                {
                    "queue_item_id": qid,
                    "paragraph_ordinal": claim.get("paragraph_ordinal"),
                    "exact_quote": claim.get("exact_quote"),
                    "discovered_by": claim.get("discovered_by"),
                    "decision1_eligibility": elig,
                    "ui_status": ui_status,
                    "tier1_projection": combined,
                    "decision1_advisory": copy.deepcopy(matched_adv) if matched_adv is not None else None,
                    "tier1_override_permitted": False,
                    "legal_support_verified": False,
                    "release_authorized": False,
                }
            )

    compartment_2: dict[str, Any] = {
        "title": "2. Avis IA non décisionnels (Luna / Decision-1)",
        "enabled": luna_queue is not None or bool(advisories_by_ref),
        "notice": (
            "Pistes de relecture uniquement. Aucun avis IA ne valide une citation, ne modifie "
            "un rejet du moteur ni n’autorise le dépôt."
        ),
        "destination": luna_queue.get("destination") if luna_queue is not None else None,
        "model": luna_queue.get("model") if luna_queue is not None else None,
        "items": ai_items,
        "tier1_rejection_conflicts": tier1_conflicts,
        "tier1_override_permitted": False,
        "legal_support_verified": False,
        "release_authorized": False,
    }

    # ---------------- Compartment 3: Persisted Human Lawyer Decisions ----------------
    compartment_3: dict[str, Any] = {
        "title": "3. Décisions humaines enregistrées (avocat)",
        "human_decisions": copy.deepcopy(frozen_report.get("human_decisions", [])),
        "review_completeness": copy.deepcopy(frozen_report.get("review_completeness")),
        "release_acknowledgement": copy.deepcopy(frozen_report.get("release_acknowledgement")),
        "merged_with_ai_opinions": False,
    }

    # ---------------- Compartment 4: Coverage & Unexamined Scope ----------------
    det_cov = frozen_report.get("coverage")
    det_cov_copy = copy.deepcopy(det_cov) if isinstance(det_cov, Mapping) else {}
    unreadable_sources = [
        {
            "reference_id": f.get("reference_id"),
            "fidelity": f.get("fidelity"),
            "reason": (
                f.get("visual_assessment", {}).get("reason")
                if isinstance(f.get("visual_assessment"), Mapping)
                else None
            ),
        }
        for f in frozen_report.get("findings", [])
        if isinstance(f, Mapping)
        and (
            f.get("fidelity") in {"ocr_unreliable", "representation_conflict"}
            or (
                isinstance(f.get("visual_assessment"), Mapping)
                and f["visual_assessment"].get("state") in {"ocr_unreliable", "representation_conflict"}
            )
        )
    ]

    luna_cov = copy.deepcopy(luna_queue.get("coverage")) if luna_queue is not None else None
    luna_metrics = copy.deepcopy(luna_queue.get("metrics")) if luna_queue is not None else None
    transmission_manifest = (
        copy.deepcopy(luna_queue.get("transmission_manifest", [])) if luna_queue is not None else []
    )
    compartment_4: dict[str, Any] = {
        "title": "4. Couverture & éléments non examinés",
        "deterministic_coverage": det_cov_copy,
        "unreadable_or_conflicted_sources": unreadable_sources,
        "luna_coverage": luna_cov,
        "luna_metrics": luna_metrics,
        "analyzed_means_verified": False,
        "transmission_manifest": transmission_manifest,
        "revision_invalidation": copy.deepcopy(revision_invalidation) if revision_invalidation is not None else None,
    }

    return {
        "schema": FOUR_COMPARTMENT_SCHEMA,
        "case_id": case_id,
        "brief_id": brief_id,
        "snapshot_hash": snapshot_hash,
        "client_summary": CLIENT_ONE_LINER_FR,
        "compartment_1_deterministic_engine": compartment_1,
        "compartment_2_non_authoritative_ai_leads": compartment_2,
        "compartment_3_human_lawyer_decisions": compartment_3,
        "compartment_4_coverage_and_unexamined": compartment_4,
        "authority_boundaries": {
            "tier1_mutated": False,
            "tier1_override_permitted": False,
            "legal_support_verified": False,
            "release_authorized": False,
            "analyzed_means_verified": False,
        },
    }


def render_four_compartment_markdown(export_obj: Mapping[str, Any]) -> str:
    """Serialize a validated four-compartment export into safe fenced Markdown."""
    if export_obj.get("schema") != FOUR_COMPARTMENT_SCHEMA:
        raise ValueError("invalid four-compartment export schema")
    parts = [
        "# CaseProof — Export à quatre compartiments séparés\n\n",
        f"**Scope :** {CLIENT_ONE_LINER_FR}\n\n",
        f"**Snapshot SHA-256 :** `{export_obj['snapshot_hash']}`\n\n",
        _fenced_section(
            "1. Contrôle déterministe du moteur (Tier 1)",
            export_obj["compartment_1_deterministic_engine"],
        ),
        _fenced_section(
            "2. Avis IA non décisionnels (Luna / Decision-1)",
            export_obj["compartment_2_non_authoritative_ai_leads"],
        ),
        _fenced_section(
            "3. Décisions humaines enregistrées (avocat)",
            export_obj["compartment_3_human_lawyer_decisions"],
        ),
        _fenced_section(
            "4. Couverture & éléments non examinés",
            export_obj["compartment_4_coverage_and_unexamined"],
        ),
    ]
    return "".join(parts)
