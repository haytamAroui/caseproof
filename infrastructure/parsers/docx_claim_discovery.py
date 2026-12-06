"""Bounded claim-unit *candidates* from supported, preserved DOCX text regions.

This is deterministic discovery only; no sentence/proposition completeness,
original-page coordinate guarantee, semantic assessment or source support claim.
The DOCX original remains authoritative; text spans are representation-local.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from domains.disputes.reference_detection import detect_exhibit_references
from domains.disputes.statute_parser import extract_anchored_statute_citations
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions

CLAIM_DISCOVERY_VERSION = "caseproof-claim-candidates-v2"
SEGMENTATION_VERSION = "nl-fr-conservative-segments-v3"
MAX_CANDIDATES = 256
MAX_CANDIDATE_CHARS = 1200
MAX_RESPONSE_CHARS = 160_000
MAX_NEIGHBOR_GAP = 64

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ0-9])")
_PARAGRAPH = re.compile(r"[^\n]+")
_NUMBER = re.compile(r"(?<![\w])\d+(?:[.,]\d+)*(?![\w])")
# A marker can be present without resolving to a valid citation or authority.
_ARTICLE_MARKER = re.compile(r"(?<!\w)(?:articles?|artikel(?:en)?|art\.?)[ \t]*\d", re.IGNORECASE)
_EXHIBIT_MARKER = re.compile(r"(?<!\w)(?:pi[\u00e8e]ces?|stuk(?:ken)?|exhibits?)[ \t]+[A-Z0-9](?![A-Za-z])", re.IGNORECASE)
_DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{4})\b")
_NAME_CANDIDATE = re.compile(
    r"\b[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+(?:[-'][A-ZÀ-ÖØ-Þ]?[a-zà-öø-ÿ]+)?"
    r"(?:\s+[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+){1,2}\b"
)
_ABBREVIATIONS = frozenset({
    "art", "arts", "m", "mme", "mlle", "mr", "mrs", "me", "dr", "prof",
    "nr", "nrs", "no", "nos", "p", "pp", "blz", "pag", "par", "al",
    "bv", "bijv", "cf", "ref", "fig", "doc", "st", "etc", "dhr", "mevr",
})


ReviewCue = Literal["legal_effect", "factual_dispute", "factual_assertion"]
# Recognize wording for triage only. Quoted, conditional and negated wording
# may still be useful to review; none of these matches establishes a fact.
_LEGAL_EFFECT_CUE = re.compile(
    r"\b(?:"
    r"(?:demande|action|recours)\s+(?:est|serait|doit\s+[\u00ea]tre)\s+(?:ir)?recevable"
    r"|(?:responsabilit[\u00e9e])\s+(?:est|serait)\s+engag[\u00e9e]e"
    r"|(?:r[\u00e9e]siliation|notification)\s+(?:a\s+pris|prend)\s+effet"
    r"|charge\s+de\s+la\s+preuve"
    r"|(?:vordering|beroep|verzoek)\s+(?:is|zou\s+zijn)\s+(?:on)?ontvankelijk"
    r"|aansprakelijkheid\s+(?:staat\s+vast|is\s+vastgesteld)"
    r"|(?:opzegging|be[e\u00eb]indiging)\s+(?:heeft\s+uitwerking|treedt\s+in\s+werking)"
    r"|bewijslast"
    r"|(?:d[\u00e9e]lai|prescription)\s+(?:est|serait)\s+(?:expir[\u00e9e]|acquis)"
    r"|(?:termijn|verjaring)\s+(?:is|zou\s+zijn)\s+(?:verstreken|verkregen)"
    r")\b",
    re.IGNORECASE,
)
_FACTUAL_DISPUTE_CUE = re.compile(
    r"\b(?:"
    r"(?:conteste|contestent|contestons)\s+(?:que|la\s+r[\u00e9e]ception|l['\u2019]authenticit[\u00e9e])"
    r"|(?:fait|envoi|paiement|date|livraison|signature)\s+(?:(?:est|reste)\s+)?contest[\u00e9e]e?"
    r"|(?:betwist|betwisten)\s+(?:dat|de\s+ontvangst|de\s+echtheid)"
    r"|(?:feit|verzending|betaling|datum|levering|handtekening)\s+(?:is|wordt)\s+betwist"
    r")\b",
    re.IGNORECASE,
)
_FACTUAL_ASSERTION_CUE = re.compile(
    r"\b(?:"
    r"(?:contrat|document|annexe|courrier|lettre|notification|facture|marchandise)\b[^.!?\n]{0,80}"
    r"\b(?:a\s+[\u00e9e]t[\u00e9e]|n['\u2019]a\s+pas\s+[\u00e9e]t[\u00e9e])\s+"
    r"(?:sign[\u00e9e]e?|re[\u00e7c]ue?|envoy[\u00e9e]e?|livr[\u00e9e]e?|pay[\u00e9e]e?)"
    r"|(?:overeenkomst|document|bijlage|brief|kennisgeving|factuur|levering)\b[^.!?\n]{0,80}"
    r"\b(?:is|werd)\s+(?:niet\s+)?(?:ondertekend|ontvangen|verzonden|geleverd|betaald)"
    r")\b",
    re.IGNORECASE,
)


def _review_cues(statement: str) -> tuple[ReviewCue, ...]:
    cues: list[ReviewCue] = []
    if _LEGAL_EFFECT_CUE.search(statement):
        cues.append("legal_effect")
    if _FACTUAL_DISPUTE_CUE.search(statement):
        cues.append("factual_dispute")
    elif _FACTUAL_ASSERTION_CUE.search(statement):
        cues.append("factual_assertion")
    return tuple(cues)


@dataclass(frozen=True, slots=True)
class ClaimCandidate:
    claim_id: str
    region: str
    region_sha256: str
    segmentation_version: str
    start: int
    end: int
    text: str
    numbers: tuple[str, ...]
    dates: tuple[str, ...]
    name_candidates: tuple[str, ...]
    exhibit_references: tuple[str, ...]
    reference_hint: Literal["detected", "not_detected"]
    nearby_reference_ids: tuple[str, ...] = ()
    review_cues: tuple[ReviewCue, ...] = ()
    boundary_quality: str = "heuristic_not_adjudicated"
    claim_classification: str = "not_assessed"
    semantic_support: str = "not_assessed"
    source_link_status: str = "not_searched"


@dataclass(frozen=True, slots=True)
class ClaimDiscovery:
    original_sha256: str
    version: str
    candidates: tuple[ClaimCandidate, ...]
    coverage: dict[str, Any]

    def response(self) -> dict[str, Any]:
        return {
            "schema": self.version,
            "original_sha256": self.original_sha256,
            "segmentation_version": SEGMENTATION_VERSION,
            "candidates": [asdict(candidate) for candidate in self.candidates],
            "coverage": self.coverage,
        }


def _abbreviation_before_boundary(line: str, space_start: int) -> bool:
    """Don't split on known NL/FR abbreviations; never infer legal semantics."""
    prefix = line[:space_start].rstrip()
    if not prefix.endswith("."):
        return False
    token = re.search(r"([^\W\d_]+)\.$", prefix, re.UNICODE)
    return token is not None and token.group(1).casefold() in _ABBREVIATIONS


def _sentences(text: str) -> list[tuple[int, int]]:
    """Return derived-text region offsets with conservative legal punctuation."""
    spans: list[tuple[int, int]] = []
    for paragraph in _PARAGRAPH.finditer(text):
        line = paragraph.group(0)
        cuts = [0]
        for match in _SENTENCE_BREAK.finditer(line):
            # Keep leading list numbers with the statement, not as phantom gaps.
            if re.fullmatch(r"\s*\d{1,4}\.", line[:match.start()]):
                continue
            if not _abbreviation_before_boundary(line, match.start()):
                cuts.append(match.end())
        cuts.append(len(line))
        for first, last in zip(cuts, cuts[1:], strict=False):
            fragment = line[first:last]
            leading = len(fragment) - len(fragment.lstrip())
            trailing = len(fragment.rstrip())
            if trailing <= leading:
                continue
            start = paragraph.start() + first + leading
            end = paragraph.start() + first + trailing
            spans.append((start, end))
    return spans


def discover_docx_claim_candidates(payload: bytes, *, include_paragraphs: bool = False) -> ClaimDiscovery:
    """Return bounded candidate spans without promoting them to legal findings.

    A derived-text span is not an OOXML byte or Word range; source/parse changes
    require stale detection and independent review before citation insertion.
    """
    extracted = extract_docx_text_regions(payload, include_paragraphs=include_paragraphs)
    original_sha256 = hashlib.sha256(payload).hexdigest()
    candidates: list[ClaimCandidate] = []
    omitted = 0
    emitted_chars = 0
    for region in extracted.regions:
        region_sha256 = hashlib.sha256(region.text.encode()).hexdigest()
        previous: ClaimCandidate | None = None
        for start, end in _sentences(region.text):
            statement = region.text[start:end]
            if (len(statement) > MAX_CANDIDATE_CHARS
                    or len(candidates) >= MAX_CANDIDATES
                    or emitted_chars + len(statement) > MAX_RESPONSE_CHARS):
                omitted += 1
                previous = None  # An omitted passage breaks adjacency.
                continue
            identity = hashlib.sha256(
                f"{CLAIM_DISCOVERY_VERSION}\0{SEGMENTATION_VERSION}\0{original_sha256}"
                f"\0{region.part}\0{region_sha256}\0{start}\0{end}\0{statement}".encode()
            ).hexdigest()
            exhibits = tuple(r.raw for r in detect_exhibit_references(statement, region=region.part))
            has_marker = bool(
                exhibits or _ARTICLE_MARKER.search(statement) or _EXHIBIT_MARKER.search(statement)
                or extract_anchored_statute_citations(statement)
            )
            candidate = ClaimCandidate(
                claim_id="claim-" + identity[:24],
                region=region.part,
                region_sha256=region_sha256,
                segmentation_version=SEGMENTATION_VERSION,
                start=start,
                end=end,
                text=statement,
                numbers=tuple(m.group(0) for m in _NUMBER.finditer(statement)),
                dates=tuple(m.group(0) for m in _DATE.finditer(statement)),
                name_candidates=tuple(m.group(0) for m in _NAME_CANDIDATE.finditer(statement)),
                exhibit_references=exhibits,
                reference_hint="detected" if has_marker else "not_detected",
                review_cues=_review_cues(statement),
            )
            if previous is not None and 0 < start - previous.end <= MAX_NEIGHBOR_GAP:
                gap = region.text[previous.end:start]
                if gap.isspace() and "\n" not in gap and "\r" not in gap:
                    # Only adjacent returned passages in the same derived paragraph.
                    # IDs are context pointers, never a support or source link.
                    if has_marker and previous.reference_hint == "not_detected":
                        candidates[-1] = replace(
                            previous, nearby_reference_ids=(*previous.nearby_reference_ids, candidate.claim_id),
                        )
                    elif not has_marker and previous.reference_hint == "detected":
                        candidate = replace(candidate, nearby_reference_ids=(previous.claim_id,))
            candidates.append(candidate)
            previous = candidate
            emitted_chars += len(statement)
    manifest = extracted.manifest
    coverage: dict[str, Any] = {
        "status": "partial" if (not extracted.coverage_complete or omitted) else "text_scanned",
        "text_coverage_complete": extracted.coverage_complete,
        "factual_claim_recall_measured": False,
        "claim_review_coverage_measured": False,
        "claim_semantics_assessed": False,
        "candidate_count": len(candidates),
        "omitted_candidate_segments": omitted,
        "unscanned_parts": list(extracted.unscanned_parts),
        "regions_discovered": manifest.get("regions_discovered", 0),
        "regions_scanned": manifest.get("regions_scanned", 0),
        "scope": "supported_docx_text_regions_only",
        "boundary_quality": "heuristic_not_adjudicated",
    }
    if include_paragraphs:
        coverage["paragraph_inventory"] = {
            "scope": "encountered_in_supported_text_regions",
            "encountered": extracted.paragraphs_encountered,
            "not_listed": extracted.paragraphs_encountered - len(extracted.paragraph_rows),
            "rows": [asdict(row) for row in extracted.paragraph_rows],
        }
    return ClaimDiscovery(original_sha256, CLAIM_DISCOVERY_VERSION, tuple(candidates), coverage)
