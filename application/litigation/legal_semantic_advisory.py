"""One bounded bilingual comparison rule; findings are leads, not verdicts."""

from __future__ import annotations

import re
from typing import Any

_RULE = "burden_of_proof_automatic_vs_exceptional_v1"
_BURDEN = re.compile(r"\b(?:charge\s+de\s+la\s+preuve|bewijslast)\b", re.IGNORECASE)
_AUTOMATIC = r"(?:automatiquement|automatisch|de\s+plein\s+droit|van\s+rechtswege)"
_CHANGE = r"(?:renvers\w*|invers\w*|déplac\w*|omker\w*|omgekeer\w*|verschuiv\w*|verschov\w*)"
_DISCRETION = re.compile(
    r"\b(?:le\s+juge\s+peut|de\s+rechter\s+kan)\b.{0,150}"
    r"\b(?:circonstances\s+exceptionnelles|uitzonderlijke\s+omstandigheden)\b",
    re.IGNORECASE | re.DOTALL,
)
_EXCEPTION = re.compile(
    r"\b(?:circonstances\s+exceptionnelles|uitzonderlijke\s+omstandigheden)\b.{0,240}"
    r"\b(?:charge\s+de\s+(?:la\s+preuve|prouver)|bewijslast|moet\s+bewijzen)\b",
    re.IGNORECASE | re.DOTALL,
)
# Refuse attribution, quotation and negation rather than flag the opposite position.
_UNSAFE = re.compile(
    r"[\"«»“”„?]|\b(?:"
    r"ne|pas|jamais|nullement|niet|geen|nooit|"
    r"allègue|allèguent|prétend|prétendent|soutient|soutiennent|selon|"
    r"beweert|beweren|stelt|stellen|volgens|zou|zouden"
    r")\b",
    re.IGNORECASE,
)
_STANCE = re.compile(
    rf"(?:{_CHANGE}\s+{_AUTOMATIC}|{_AUTOMATIC}\s+{_CHANGE})\b",
    re.IGNORECASE,
)
_INFERENCE = (
    (re.compile(r"le\s+juge\s+peut\b", re.IGNORECASE),
     re.compile(r"il\s+en\s+résulte\s+que\s+", re.IGNORECASE)),
    (re.compile(r"de\s+rechter\s+kan\b", re.IGNORECASE),
     re.compile(r"daaruit\s+volgt\s+dat\s+", re.IGNORECASE)),
)
_QUALIFIER = re.compile(
    r"\b(?:si|lorsque|quand|sauf|après|seulement|uniquement|sous\s+réserve|à\s+condition|"
    r"als|indien|wanneer|tenzij|mits|na|enkel|alleen|zodra)\b",
    re.IGNORECASE,
)


def quoted_burden_modality_advisory(
    draft: str, *, start: int, end: int, article_text: str, quote: str,
) -> dict[str, Any] | None:
    """Compare only an explicit inference immediately after a complete matched quote."""
    lo = draft.rfind("\n", 0, start) + 1
    boundary = draft.find("\n", end)
    if boundary < 0 or draft[lo:start].strip():
        return None
    # Refuse trailing prose, a second quote or a citation interleaved with the quote.
    remainder = draft[end:boundary].strip()
    if not any(
        remainder.startswith(f": {left}") and remainder.endswith(right)
        and remainder[len(left) + 2:-len(right)].strip() == quote
        for left, right in (("«", "»"), ('"', '"'), ("“", "”"))
    ):
        return None
    if (
        not _DISCRETION.match(quote)
        or _UNSAFE.search(quote)
        or re.search(r"[.!?;]", quote.rstrip()[:-1])
        or article_text.count(quote) != 1
    ):
        return None
    claim_start = boundary + 1
    if not any(modal.match(quote) and inference.match(draft, claim_start)
               for modal, inference in _INFERENCE):
        return None
    lead = burden_modality_advisory(
        draft, start=claim_start, end=claim_start, article_text=article_text,
    )
    if lead is None or lead["source_passage"] != quote or _QUALIFIER.search(lead["draft_passage"]):
        return None
    return lead


def burden_modality_advisory(
    draft: str,
    *,
    start: int,
    end: int,
    article_text: str,
) -> dict[str, Any] | None:
    """Only raise a lead for a single, complete and unquoted paragraph."""
    lo = draft.rfind("\n", 0, start) + 1
    hi = draft.find("\n", end)
    hi = len(draft) if hi < 0 else hi
    text = draft[lo:hi]
    if not text or len(text) > 400 or not text.rstrip().endswith("."):
        return None
    # Count boundaries after removing article numbers and common citations.
    sentence_form = re.sub(r"(?<=\d)\.(?=\d)|\bart\.", "", text, flags=re.IGNORECASE)
    if re.search(r"[.!?;]", sentence_form.rstrip()[:-1]) or _UNSAFE.search(text):
        return None
    stance = _STANCE.search(text)
    topic = _BURDEN.search(text)
    if stance is None or topic is None or abs(stance.start() - topic.start()) > 75:
        return None
    source = next(
        (
            m
            for m in re.finditer(r"[^\r\n]+", article_text)
            if _DISCRETION.search(m.group()) and _EXCEPTION.search(m.group())
        ),
        None,
    )
    if source is None or len(source.group()) > 1500:
        return None
    return {
        "rule_id": _RULE,
        "disposition": "possible_overstatement",
        "draft_start": lo,
        "draft_end": hi,
        "draft_passage": text,
        "source_start": source.start(),
        "source_end": source.end(),
        "source_passage": source.group(),
    }
