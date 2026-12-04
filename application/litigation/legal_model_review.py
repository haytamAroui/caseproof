"""Non-authoritative, destination-scoped input and exact anchors for a legal verifier."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from application.litigation.content_release import ContentRelease

MAX_DRAFT_CONTEXT = 1000

Verdict = Literal[
    "possible_overstatement", "possibly_unsupported", "no_issue_suggested"
]
_VERDICTS = {"possible_overstatement", "possibly_unsupported", "no_issue_suggested"}


@dataclass(frozen=True, slots=True)
class LegalReviewInput:
    case_id: str
    brief_id: str
    snapshot_hash: str
    reference_id: str
    draft_context: str
    article_text: str
    article_text_sha256: str
    corpus_pack_sha256: str
    destination: str

    def provider_payload(self) -> dict[str, str]:
        """No bearer, release grant, URLs, other cases, or stored client identifiers."""
        return {"draft_context": self.draft_context, "article_text": self.article_text}


def prepare_legal_review_input(
    *,
    report: dict[str, Any],
    reference_id: str,
    bearer: str,
    release: ContentRelease,
    destination: str,
    now: datetime,
) -> LegalReviewInput:
    """Trusted caller supplies the authorized frozen report, never a request body."""
    case, brief, snapshot = (report.get(k) for k in ("case_id", "brief_id", "snapshot_hash"))
    if not isinstance(case, str) or not isinstance(brief, str) or not isinstance(snapshot, str):
        raise ValueError("frozen report scope required")
    if (
        not case
        or not brief
        or release.reference_id != reference_id
        or not release.permits(
            bearer=bearer,
            case_id=case,
            brief_id=brief,
            snapshot_hash=snapshot,
            reference_id=reference_id,
            destination=destination,
            now=now,
        )
    ):
        raise ValueError("model destination release not authorized")
    legal = report.get("legal_check")
    entries = legal.get("rows") if isinstance(legal, dict) else None
    if not isinstance(legal, dict) or not isinstance(entries, list) or not all(isinstance(r, dict) for r in entries):
        raise ValueError("invalid frozen legal reference table")
    rows = [r for r in entries if r.get("reference_id") == reference_id]
    if len(rows) != 1:
        raise ValueError("unknown or ambiguous frozen legal reference")
    row = rows[0]
    draft = row.get("draft_context")
    article = row.get("article_excerpt")
    digest = row.get("source_sha256")
    pack = legal.get("corpus_pack_sha256")
    # Old reports and clipped previews cannot prove that qualifications were preserved.
    if row.get("draft_context_truncated") is not False:
        raise ValueError("complete draft passage not present in bounded report")
    # Verification also requires the full stored article and its matching hash.
    if (
        not isinstance(draft, str)
        or not 1 <= len(draft) <= MAX_DRAFT_CONTEXT
        or not draft.strip()
        or not isinstance(article, str)
        or not 1 <= len(article) <= 1800
        or not article.strip()
        or row.get("article_excerpt_truncated") is not False
        or not isinstance(pack, str)
        or re.fullmatch(r"[a-f0-9]{64}", pack) is None
        or not isinstance(digest, str)
        or hashlib.sha256(article.encode()).hexdigest() != digest
    ):
        raise ValueError("pinned full source not present in bounded report")
    return LegalReviewInput(case, brief, snapshot, reference_id, draft, article, digest, pack, destination)


def _anchor(span: object, text: str) -> dict[str, Any]:
    if not isinstance(span, dict) or set(span) != {"start", "end", "quote"}:
        raise ValueError("exact anchor required")
    start, end, quote = span["start"], span["end"], span["quote"]
    if (
        type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(text)
        or not isinstance(quote, str)
        or not quote.strip()
        or text[start:end] != quote
    ):
        raise ValueError("candidate passage does not match preserved text")
    return {"start": start, "end": end, "quote": quote}


def accept_legal_review_candidate(
    context: LegalReviewInput,
    result: dict[str, Any],
) -> dict[str, Any]:
    """Validate a provider response without modifying findings, receipts or release."""
    if set(result) != {"disposition", "draft_span", "source_span"}:
        raise ValueError("model cannot write authority fields")
    verdict = result["disposition"]
    if not isinstance(verdict, str) or verdict not in _VERDICTS:
        raise ValueError("unknown advisory disposition")
    draft_span = _anchor(result["draft_span"], context.draft_context)
    if draft_span["quote"] != context.draft_context.strip():
        raise ValueError("draft anchor omits preserved context")
    return {
        "schema": "caseproof-legal-model-advisory-v1",
        "snapshot_hash": context.snapshot_hash,
        "reference_id": context.reference_id,
        "article_text_sha256": context.article_text_sha256,
        "corpus_pack_sha256": context.corpus_pack_sha256,
        "disposition": verdict,
        "draft_span": draft_span,
        "source_span": _anchor(result["source_span"], context.article_text),
        "legal_support_verified": False,
        "release_authorized": False,
    }
