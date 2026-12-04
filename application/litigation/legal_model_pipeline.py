"""Two independent calls produce review leads, never signed dossier decisions."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from application.litigation.legal_model_review import (
    MAX_DRAFT_CONTEXT,
    LegalReviewInput,
    accept_legal_review_candidate,
)

Payload = dict[str, Any]
ProviderCall = Callable[[Payload], Payload]


def _quote_span(text: str, quote: object) -> Payload:
    # A literal substring can still reverse meaning by losing a qualifier.
    if not isinstance(quote, str) or not quote or len(text) > MAX_DRAFT_CONTEXT or quote != text.strip():
        raise ValueError("exact complete draft passage required")
    start = len(text) - len(text.lstrip())
    return {"start": start, "end": start + len(quote), "quote": quote}


def _source_choices(text: str) -> dict[str, Payload]:
    # Immutable offsets identify the exact occurrence selected by the verifier.
    # Split on paragraphs, not decimals or abbreviations in an article.
    return {
        f"p{i}": {"start": m.start(), "end": m.end(), "quote": m.group()}
        for i, m in enumerate(re.finditer(r"[^\r\n]+", text), 1)
        if m.group().strip()
    }


def run_legal_review(
    context: LegalReviewInput,
    *,
    extract: ProviderCall,
    decide: ProviderCall,
) -> Payload:
    """The extractor has no source or verdict; Decision chooses its own source span."""
    choices = _source_choices(context.article_text)
    if not 1 <= len(choices) <= 24:
        return {"state": "not_evaluated", "reason": "source_choice_budget"}
    try:
        candidate = extract({"draft_context": context.draft_context})
    except Exception:
        return {"state": "not_evaluated", "reason": "extractor_unavailable"}
    try:
        if not isinstance(candidate, dict) or set(candidate) != {"claim_quote"}:
            raise ValueError("unexpected extraction output")
        if candidate["claim_quote"] is None:
            return {"state": "not_evaluated", "reason": "no_claim_anchored"}
        draft = _quote_span(context.draft_context, candidate["claim_quote"])
    except ValueError:
        return {"state": "not_evaluated", "reason": "invalid_draft_anchor"}
    try:
        judgment = decide(
            {
                "draft_claim": draft["quote"],
                "draft_context": context.draft_context,
                "article_text": context.article_text,
                "source_options": {k: v["quote"] for k, v in choices.items()},
            }
        )
    except Exception:
        return {"state": "not_evaluated", "reason": "verifier_unavailable"}
    if not isinstance(judgment, dict) or set(judgment) != {"disposition", "source_option"}:
        return {"state": "not_evaluated", "reason": "invalid_verifier_response"}
    if judgment["disposition"] == "insufficient_context" and judgment["source_option"] == "none":
        return {"state": "not_evaluated", "reason": "insufficient_context"}
    key = judgment["source_option"]
    if not isinstance(key, str) or key not in choices:
        return {"state": "not_evaluated", "reason": "invalid_source_anchor"}
    try:
        advisory = accept_legal_review_candidate(
            context,
            {
                "disposition": judgment["disposition"],
                "draft_span": draft,
                "source_span": choices[key],
            },
        )
    except ValueError:
        return {"state": "not_evaluated", "reason": "invalid_verifier_response"}
    return {"state": "advisory_only", "advisory": advisory}
