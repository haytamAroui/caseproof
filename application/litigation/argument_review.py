"""Bounded FR/NL notice-to-termination leads; never legal or factual decisions."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from typing import Any, Protocol


class ArgumentPassage(Protocol):
    @property
    def claim_id(self) -> str: ...
    @property
    def region(self) -> str: ...
    @property
    def start(self) -> int: ...
    @property
    def end(self) -> int: ...
    @property
    def text(self) -> str: ...

_JOIN = re.compile(r",\s+(?P<fr>donc|par\s+conséquent)\s+|,\s+(?P<nl>dus|daarom)\s+", re.IGNORECASE)
_NOTICE = {
    "fr": re.compile(r"(?:la notification|le préavis|l'avis)\s+a\s+été\s+envoyé[e]?(?:\s+\(pièce\s+\d+\))?", re.IGNORECASE),
    "nl": re.compile(r"(?:de kennisgeving|de opzegbrief)\s+is\s+verzonden(?:\s+\(stuk\s+\d+\))?", re.IGNORECASE),
}
_EFFECT = {
    "fr": re.compile(r"(?:le contrat peut être résilié immédiatement|la résiliation immédiate est possible)", re.IGNORECASE),
    "nl": re.compile(r"(?:de overeenkomst kan onmiddellijk worden beëindigd|onmiddellijke beëindiging is mogelijk)", re.IGNORECASE),
}
_CITATION = {
    "fr": re.compile(r"\s+\(article\s+\d+(?:\.\d+)*\s+du\s+code\s+civil\)\.?$", re.IGNORECASE),
    "nl": re.compile(r"\s+\(artikel\s+\d+(?:\.\d+)*\s+van\s+het\s+burgerlijk\s+wetboek\)\.?$", re.IGNORECASE),
}
_SOURCE = {
    "fr": re.compile(
        r"le contrat ne peut être résilié qu['’]après un préavis de (?P<days>[1-9][0-9]{0,2}) jours\.",
        re.IGNORECASE,
    ),
    "nl": re.compile(
        r"de overeenkomst kan pas worden beëindigd na een opzegtermijn van (?P<days>[1-9][0-9]{0,2}) dagen\.",
        re.IGNORECASE,
    ),
}


def build_argument_pairs(candidates: Iterable[ArgumentPassage], report: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep provenance on the two subspans and optionally show one pinned source."""
    legal = report.get("legal_check")
    rows = legal.get("rows", []) if isinstance(legal, dict) else []
    pairs: list[dict[str, Any]] = []
    for candidate in candidates:
        if candidate.region != "word/document.xml":
            continue
        splits = list(_JOIN.finditer(candidate.text))
        if len(splits) != 1:
            continue
        join = splits[0]
        lang = "fr" if join.group("fr") else "nl"
        premise, conclusion = candidate.text[:join.start()], candidate.text[join.end():]
        reference = _CITATION[lang].search(conclusion)
        effect = conclusion[:reference.start()] if reference else conclusion.removesuffix(".")
        if not _NOTICE[lang].fullmatch(premise) or not _EFFECT[lang].fullmatch(effect):
            continue
        effect_start = candidate.start + join.end()
        evidence = None
        if reference:
            cite_start = effect_start + reference.start()
            matches = [
                row for row in rows
                if row.get("region") == candidate.region
                and type(row.get("start")) is int and type(row.get("end")) is int
                and cite_start <= row["start"] < row["end"] <= candidate.end
            ]
            if len(matches) == 1:
                row = matches[0]
                source = row.get("article_excerpt")
                digest = row.get("source_sha256")
                if (
                    row.get("reason") == "article_exists_in_corpus_no_quotation_checked_claim_not_verified"
                    and row.get("article_excerpt_truncated") is False
                    and isinstance(source, str)
                    and _SOURCE[lang].fullmatch(source.strip())
                    and digest == hashlib.sha256(source.encode()).hexdigest()
                ):
                    evidence = {"source_text": source, "source_sha256": digest, "reference_id": row["reference_id"]}
        pairs.append({
            "candidate_id": candidate.claim_id,
            "premise_end": candidate.start + join.start(),
            "conclusion_start": effect_start,
            "factual_reference_detected": bool(re.search(r"\s+\(", premise)),
            "legal_reference_detected": reference is not None,
            "possible_condition_conflict": evidence,
        })
    return pairs
