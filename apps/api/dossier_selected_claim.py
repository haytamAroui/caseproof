"""Rebind a cached, server-created review lead to the original Word and frozen source."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_review import MAX_DRAFT_CONTEXT
from application.litigation.luna_multipass_orchestrator import (
    anchored_claim_id,
    quote_omits_qualifier,
    resolve_claim_tier1_context,
)
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.requesty_multipass_adapter import extract_indexed_paragraphs


class SelectionUnavailable(ValueError):
    """The frozen inputs cannot prove the identity of this selected pair."""


def rebound_quote(item: dict[str, Any], original: bytes, report: dict[str, Any], queue_id: str) -> str:
    paragraphs, _ = extract_indexed_paragraphs(original)
    selected = [
        p for p in paragraphs if p.ordinal == item.get("paragraph_ordinal") and p.part == item.get("part")
    ]
    text, start, end = item.get("exact_quote"), item.get("start"), item.get("end")
    draft_digest = hashlib.sha256(original).hexdigest()
    if (
        item.get("queue_item_id") != queue_id
        or item.get("draft_sha256") != draft_digest
        or anchored_claim_id(case_id=report["case_id"], brief_id=report["brief_id"],
                             draft_sha256=draft_digest, claim=item) != queue_id
        or item.get("snapshot_hash") != report["snapshot_hash"]
        or item.get("brief_id") != report["brief_id"]
        or len(selected) != 1
        or selected[0].region_start != item.get("paragraph_region_start")
        or selected[0].text_sha256 != item.get("paragraph_sha256")
        or item.get("containing_paragraph") != selected[0].text
        or not isinstance(text, str) or not text.strip() or len(text) > MAX_DRAFT_CONTEXT
        or type(start) is not int or type(end) is not int
        or not 0 <= start < end <= len(selected[0].text)
        or selected[0].text[start:end] != text
        or quote_omits_qualifier(selected[0].text, start, end) != item.get("quote_omits_paragraph_qualifier")
        or selected[0].text.find(text) != start or selected[0].text.rfind(text) != start
    ):
        raise SelectionUnavailable
    fresh_ctx, eligible = resolve_claim_tier1_context(
        paragraph=selected[0], claim_start=start, claim_end=end,
        invoked_reference_raw=item.get("invoked_reference_raw"), frozen_report=report,
    )
    if fresh_ctx != item.get("tier1_context") or eligible != item.get("decision1_eligibility"):
        raise SelectionUnavailable
    return text


def frozen_source(
    item: dict[str, Any], report: dict[str, Any], kind: str, reference: str
) -> dict[str, Any]:
    ctx = item["tier1_context"]
    legal = report.get("legal_check", {})
    rows = legal.get("rows", []) if kind == "law" and isinstance(legal, dict) else report.get("findings", [])
    if not isinstance(rows, list):
        raise SelectionUnavailable
    matches = [
        row for row in rows if isinstance(row, dict) and row.get("reference_id") == reference
        and (kind == "law" or row.get("finding_kind") != "legal")
    ]
    if len(matches) != 1 or not ctx.get("source_sha256") or ctx["source_sha256"] != matches[0].get("source_sha256"):
        raise SelectionUnavailable
    row = matches[0]
    if kind == "law":
        if (
            row.get("region") != item.get("part") or row.get("draft_context") != item["containing_paragraph"]
            or not ctx.get("corpus_pack_sha256") or ctx["corpus_pack_sha256"] != legal.get("corpus_pack_sha256")
            or ctx.get("article") != row.get("article") or ctx.get("corpus_version") != row.get("corpus_version")
            or row.get("article_excerpt_truncated") is not False or row.get("draft_context_truncated") is not False
            or not isinstance(row.get("article_excerpt"), str)
            or hashlib.sha256(row["article_excerpt"].encode()).hexdigest() != ctx["source_sha256"]
        ):
            raise SelectionUnavailable
    else:
        page = row.get("source_text_context")
        if (
            not ctx.get("version_id") or ctx["version_id"] != row.get("version_id")
            or type(ctx.get("pdf_page")) is not int or ctx["pdf_page"] != row.get("pdf_page")
            or row.get("source_text_context_partial") is not False or not isinstance(page, str)
            or not page.strip() or hashlib.sha256(page.encode()).hexdigest() != ctx.get("source_text_sha256")
        ):
            raise SelectionUnavailable
    return row


def once_per_selection(
    *, ledger: ReviewRunLedger, key: str, policy: str, confirm: Callable[[], ContentRelease],
    compute: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """One dispatch per selected pair. Only a currently authorized caller may receive a replay."""
    release = confirm()
    state, cached = ledger.inspect(key, release.caller_digest, policy, start=True)
    if state == "done" and cached is not None:
        confirm()
        return cached
    if state != "leader":
        confirm()
        return {"state": "not_evaluated", "reason": state}
    try:
        result = compute()
        confirm()
        if result.get("reason") in {"verifier_unavailable", "extractor_unavailable"}:
            # Unknown receipt: never retry or silently mark a complete review.
            ledger.finish(key, None)
            return {"state": "not_evaluated", "reason": "outcome_unknown"}
        ledger.finish(key, result)
        return result
    except Exception:
        ledger.finish(key, None)
        raise
