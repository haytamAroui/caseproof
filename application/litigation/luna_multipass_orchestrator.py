"""Optional two-pass Luna claim inventory & omission sweep orchestrator.

Pure application port: zero I/O, zero FastAPI/ORM/LLM SDK imports, strictly outside
``packages.evidence_kernel``. Produces non-authoritative review leads bound to one
immutable dossier snapshot; never mutates Tier-1 findings, receipts, or signed exports,
and never lets an AI opinion clear or mask a Tier-1 rejection.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from application.litigation.legal_model_review import MAX_DRAFT_CONTEXT
from domains.disputes.dossier_verification import PAGE_AFTER_REFERENCE

QUEUE_SCHEMA = "caseproof-luna-multipass-queue-v1"
PASS1_MODE = "luna_pass1_inventory_v1"
PASS2_MODE = "luna_pass2_omission_sweep_v1"

MAX_PARAGRAPH_CHARS = 4_096
MAX_BLOCK_PARAGRAPHS = 8
MAX_BLOCK_CHARS = 3_600
MAX_CLAIMS_PER_BLOCK = 12
MAX_TOTAL_CLAIMS = 120
HARD_MAX_CALLS_CAP = 40
DEFAULT_MAX_CALLS_TOTAL = 16
DEFAULT_MAX_PASS1_CALLS = 12
DEFAULT_MAX_PASS2_CALLS = 4

_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")

MultipassStage = Literal["luna_pass1", "luna_pass2"]
ParagraphState = Literal["analyzed_by_luna", "not_examined", "analysis_interrupted"]
Pass1Status = Literal[
    "done",
    "skipped_budget",
    "skipped_oversize",
    "interrupted_provider",
    "interrupted_consent",
    "not_run",
]
Pass2Status = Literal[
    "done",
    "not_targeted",
    "skipped_budget",
    "skipped_after_interrupt",
    "disabled",
    "interrupted_provider",
    "interrupted_consent",
]
Decision1Eligibility = Literal[
    "eligible_on_selection",
    "skipped_tier1_already_caught",
    "blocked_unreliable_source",
    "blocked_no_verified_source",
    "uncited_claim_human_review",
]
ClaimKind = Literal["factual", "quantified", "legal_reasoning", "procedural", "dispositive"]

ALLOWED_CLAIM_KINDS: frozenset[str] = frozenset(
    {"factual", "quantified", "legal_reasoning", "procedural", "dispositive"}
)

_NUMBER_CUE = re.compile(
    r"\b\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?\s*(?:[€%](?!\w)|(?:EUR|jours?|dagen|mois|maanden|ans?|jaar)\b)"
    r"|\b\d{1,3}(?:[.\s\u00a0]\d{3})+,\d{2}\b",
    re.IGNORECASE,
)
_DATE_CUE = re.compile(
    r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b"
    r"|\b\d{1,2}(?:er)?\s+"
    r"(?:janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre"
    r"|januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december)"
    r"\s+\d{4}\b",
    re.IGNORECASE,
)
_RESERVATION_CUE = re.compile(
    r"\b(?:sauf|hormis|sous\s+r[ée]serve|sans\s+pr[ée]judice|n[ée]anmoins|toutefois|cependant"
    r"|à\s+condition|pour\s+autant|behoudens|tenzij|onverminderd|onder\s+voorbehoud|echter"
    r"|niettemin|mits|in\s+zoverre|voor\s+zover|à\s+moins\s+que|excepté|à\s+l[’\x27]exception)\b",
    re.IGNORECASE,
)
_STATUS_SHIFT_CUE = re.compile(
    r"\b(?:envoy[ée]e?\s+pour\s+signature|projet|non\s+sign[ée]e?|pas\s+encore\s+sign[ée]e?"
    r"|contest[ée]e?|all[ée]gu[ée]e?|ontwerp|ter\s+ondertekening|niet\s+ondertekend"
    r"|nog\s+niet\s+ondertekend|betwist|beweerd)\b",
    re.IGNORECASE,
)
_DISPOSITIVE_CUE = re.compile(
    r"\b(?:il\s+en\s+r[ée]sulte|par\s+cons[ée]quent|d[èe]s\s+lors|renverse\s+automatiquement"
    r"|condamner|d[ée]bouter|daaruit\s+volgt|derhalve|bijgevolg|keert\s+automatisch"
    r"|veroordelen|afwijzen)\b",
    re.IGNORECASE,
)
_HEADING_ONLY = re.compile(
    r"^(?:point|punt|section|chapitre|hoofdstuk|titre|titel|partie|deel|[ivxlcdm]+\.?|\d+\.?)\s*\d*[\s.:–-]*$",
    re.IGNORECASE,
)

_BLOCKED_LEGAL_REASONS: frozenset[str] = frozenset(
    {
        "article_absent_from_chosen_corpus",
        "requested_version_absent_from_chosen_corpus",
        "draft_version_not_resolved",
        "sub_article_locator_not_checked_in_corpus",
        "quotation_not_bound_to_a_checked_reference",
    }
)


class BudgetExhaustedError(RuntimeError):
    """Hard server-side budget ceiling reached before dispatching an external call."""


class ConsentRevokedError(RuntimeError):
    """Authorization or content release was absent or revoked for this snapshot."""


@dataclass(frozen=True, slots=True)
class IndexedParagraph:
    ordinal: int
    text: str
    part: str = "word/document.xml"
    text_sha256: str = ""
    region_start: int | None = None  # Unicode offset in this exact Word part, before filtering blank lines

    def __post_init__(self) -> None:
        if type(self.ordinal) is not int or self.ordinal < 1:
            raise ValueError("paragraph ordinal must be a positive integer")
        if self.region_start is not None and (type(self.region_start) is not int or self.region_start < 0):
            raise ValueError("invalid Word paragraph offset")
        if not isinstance(self.text, str):
            raise ValueError("paragraph text must be a string")
        computed = hashlib.sha256(self.text.encode("utf-8")).hexdigest()
        if not self.text_sha256:
            object.__setattr__(self, "text_sha256", computed)
        elif self.text_sha256 != computed:
            raise ValueError("paragraph text_sha256 mismatch")


@dataclass(frozen=True, slots=True)
class MultipassBudget:
    max_calls_total: int = DEFAULT_MAX_CALLS_TOTAL
    max_pass1_calls: int = DEFAULT_MAX_PASS1_CALLS
    max_pass2_calls: int = DEFAULT_MAX_PASS2_CALLS
    max_block_paragraphs: int = MAX_BLOCK_PARAGRAPHS
    max_block_chars: int = MAX_BLOCK_CHARS
    max_claims_per_block: int = MAX_CLAIMS_PER_BLOCK
    max_total_claims: int = MAX_TOTAL_CLAIMS
    enable_pass2: bool = True

    def __post_init__(self) -> None:
        if type(self.max_calls_total) is not int or not 0 <= self.max_calls_total <= HARD_MAX_CALLS_CAP:
            raise ValueError("max_calls_total out of allowed bounds")
        if type(self.max_pass1_calls) is not int or not 0 <= self.max_pass1_calls <= self.max_calls_total:
            raise ValueError("max_pass1_calls out of allowed bounds")
        if type(self.max_pass2_calls) is not int or not 0 <= self.max_pass2_calls <= self.max_calls_total:
            raise ValueError("max_pass2_calls out of allowed bounds")
        if type(self.max_block_paragraphs) is not int or not 1 <= self.max_block_paragraphs <= 16:
            raise ValueError("max_block_paragraphs out of bounds")
        if type(self.max_block_chars) is not int or not 200 <= self.max_block_chars <= 8_000:
            raise ValueError("max_block_chars out of bounds")
        if type(self.max_claims_per_block) is not int or not 1 <= self.max_claims_per_block <= 32:
            raise ValueError("max_claims_per_block out of bounds")
        if type(self.max_total_claims) is not int or not 1 <= self.max_total_claims <= 250:
            raise ValueError("max_total_claims out of bounds")


class AtomicCallBudget:
    """Thread-safe hard server-side call counter with zero refunds.

    Every external provider attempt — Pass 1, Pass 2, any future retry, or any
    fallback — must reserve a slot BEFORE network dispatch. A timeout or error
    after reservation never returns the slot to the pool.
    """

    def __init__(
        self,
        max_calls_total: int,
        *,
        stage_limits: Mapping[str, int] | None = None,
    ) -> None:
        if type(max_calls_total) is not int or not 0 <= max_calls_total <= HARD_MAX_CALLS_CAP:
            raise ValueError("max_calls_total out of allowed bounds")
        self._lock = threading.Lock()
        self._limit = max_calls_total
        self._stage_limits: dict[str, int] = dict(stage_limits or {})
        self._used = 0
        self._by_stage: dict[str, int] = {}
        self._denied = 0

    def reserve(self, stage: str) -> bool:
        """Atomically reserve one call slot before external dispatch. Never refunds."""
        with self._lock:
            if self._used >= self._limit:
                self._denied += 1
                return False
            stage_cap = self._stage_limits.get(stage)
            stage_used = self._by_stage.get(stage, 0)
            if stage_cap is not None and stage_used >= stage_cap:
                self._denied += 1
                return False
            self._used += 1
            self._by_stage[stage] = stage_used + 1
            return True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "limit": self._limit,
                "used": self._used,
                "remaining": self._limit - self._used,
                "by_stage": dict(self._by_stage),
                "denied": self._denied,
            }


@dataclass(frozen=True, slots=True)
class BlockScope:
    stage: MultipassStage
    block_index: int
    paragraph_ordinals: tuple[int, ...]
    char_count: int
    payload_sha256: str


Payload = dict[str, Any]
BlockCall = Callable[[Payload], Payload]
BeforeBlockCall = Callable[[BlockScope], None]


@dataclass(frozen=True, slots=True)
class DossierReviewSnapshot:
    case_id: str
    brief_id: str
    snapshot_hash: str
    draft_sha256: str
    paragraphs: tuple[IndexedParagraph, ...]
    unscanned_parts: tuple[str, ...]
    frozen_report: Mapping[str, Any]
    destination: str
    model: str

    def __post_init__(self) -> None:
        if not self.case_id or not self.brief_id:
            raise ValueError("case_id and brief_id required")
        if _HEX_SHA256.fullmatch(self.snapshot_hash) is None:
            raise ValueError("valid 64-char hex snapshot_hash required")
        if _HEX_SHA256.fullmatch(self.draft_sha256) is None:
            raise ValueError("valid 64-char hex draft_sha256 required")
        for name in ("case_id", "brief_id", "snapshot_hash"):
            if name in self.frozen_report and self.frozen_report[name] != getattr(self, name):
                raise ValueError("frozen report scope mismatch")
        if not self.destination or len(self.destination) > 128:
            raise ValueError("valid destination label required")
        if not self.model or len(self.model) > 128:
            raise ValueError("valid model identifier required")


def _canonical_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _detect_deterministic_cues(text: str) -> list[tuple[str, int, int]]:
    cues: list[tuple[str, int, int]] = []
    for label, pattern in (
        ("amount_or_number", _NUMBER_CUE),
        ("date", _DATE_CUE),
        ("reservation_or_exception", _RESERVATION_CUE),
        ("status_shift", _STATUS_SHIFT_CUE),
        ("dispositive_conclusion", _DISPOSITIVE_CUE),
    ):
        for match in pattern.finditer(text):
            cues.append((label, match.start(), match.end()))
    return cues


def _is_heading_only(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if _HEADING_ONLY.fullmatch(stripped):
        return True
    if len(stripped) < 40 and stripped.isupper() and not any(ch in stripped for ch in ".?!:;0123456789"):
        return True
    return False


def _chunk_paragraphs(
    paragraphs: Sequence[IndexedParagraph],
    *,
    max_paragraphs: int,
    max_chars: int,
) -> list[list[IndexedParagraph]]:
    blocks: list[list[IndexedParagraph]] = []
    current: list[IndexedParagraph] = []
    current_chars = 0
    for para in paragraphs:
        size = len(para.text)
        if current and (len(current) >= max_paragraphs or current_chars + size > max_chars):
            blocks.append(current)
            current = []
            current_chars = 0
        current.append(para)
        current_chars += size
    if current:
        blocks.append(current)
    return blocks


def quote_omits_qualifier(paragraph_text: str, start: int, end: int) -> bool:
    for match in _RESERVATION_CUE.finditer(paragraph_text):
        if match.end() <= start or match.start() >= end:
            return True
    return False


def _sha(value: object) -> bool:
    return isinstance(value, str) and _HEX_SHA256.fullmatch(value) is not None


def _unique_reference_start(para: str, invoked: str, start: int, end: int) -> int | None:
    """Match the exact declared reference inside this claim, on whole-token boundaries.

    Inspect boundaries in the full paragraph: an LLM can truncate 'Pièce 10'
    to 'Pièce 1' even in an otherwise verbatim substring.
    """
    pattern = re.compile(r"(?<!\w)" + re.escape(invoked) + r"(?!\w|[./-]\d)")
    hits = [m.start() for m in pattern.finditer(para) if start <= m.start() and m.end() <= end]
    return hits[0] if len(hits) == 1 else None


def _frozen_rows(value: object) -> list[Mapping[str, Any]]:
    return [r for r in value if isinstance(r, Mapping)] if isinstance(value, list) else []


def _matches_row(
    row: Mapping[str, Any],
    *,
    legal: bool,
    paragraph: IndexedParagraph,
    invoked: str,
    rel_start: int,
    claim_end: int,
) -> bool:
    """Join canonical frozen Word coordinates; missing evidence never borrows a sibling."""
    if legal:
        if row.get("draft_context") != paragraph.text or not row.get("article"):
            return False
        literal = row.get("citation")
        # Luna may include the French determiner preceding the statutory span.
        # Move only the join cursor, preserving the original quote and Word offsets.
        if (
            isinstance(literal, str)
            and not literal.startswith(invoked[:2])
            and re.match(r"[lL]['’](?=(?:article|art\.)\s*\d)", invoked, re.I)
        ):
            invoked = invoked[2:]
            rel_start += 2
        start, end = row.get("start"), row.get("end")
    else:
        literal = row.get("literal") or row.get("raw_citation") or row.get("literal_citation")
        pos = row.get("offsets")
        start, end = (pos.get("start"), pos.get("end")) if isinstance(pos, Mapping) else (None, None)
    if not isinstance(literal, str) or not literal:
        return False
    # Legal check can bind "Article 8.5 du Code civil" while the model
    # returns its verbatim short form "Article 8.5". No partial identifier.
    short_article = (
        legal
        and re.fullmatch(r"(?:art\.|article|artikel)\s*\d+(?:[./]\d+)*", invoked, re.I)
        and literal.startswith(invoked + " ")
    )
    if literal != invoked and not short_article:
        if legal or not invoked.startswith(literal):
            return False
        # The frozen exhibit offsets cover its label only. Accept an explicitly
        # named physical PDF page iff its verbatim suffix matches the engine's
        # own parse, and its requested + mapped pages agree. Never infer pages.
        page_match = PAGE_AFTER_REFERENCE.fullmatch(invoked[len(literal) :])
        requested = row.get("requested_page")
        if (
            page_match is None
            or (page_match[1] or "").lower() != "pdf"
            or not isinstance(requested, Mapping)
            or requested.get("space") != "pdf"
            or requested.get("kind") != "single"
            or requested.get("label") != page_match[2]
            or type(row.get("pdf_page")) is not int
            or str(row["pdf_page"]) != page_match[2]
        ):
            return False
    if rel_start + len(literal) > claim_end or not paragraph.text.startswith(literal, rel_start):
        return False
    region = row.get("region")
    base = paragraph.region_start
    if base is None and paragraph.ordinal == 1:
        base = 0
    return (
        base is not None
        and region == paragraph.part
        and type(start) is int
        and type(end) is int
        and start == base + rel_start
        and end == start + len(literal)
    )


def _unresolved(invoked: str, reason: str) -> tuple[dict[str, Any], Decision1Eligibility]:
    return {
        "finding_kind": "unresolved_reference",
        "reference_id": None,
        "raw_citation": invoked,
        "tier1_status": "UNVERIFIED",
        "tier1_reason": reason,
        "source_sha256": None,
        "tier1_rejected_must_remain_visible": False,
        "tier1_override_permitted": False,
    }, "blocked_no_verified_source"


def resolve_claim_tier1_context(
    *,
    paragraph: IndexedParagraph,
    claim_start: int,
    claim_end: int,
    invoked_reference_raw: str | None,
    frozen_report: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, Decision1Eligibility]:
    """Only join the unique frozen Tier-1 occurrence named inside the selected claim."""
    if not invoked_reference_raw:
        return None, "uncited_claim_human_review"
    rel = _unique_reference_start(paragraph.text, invoked_reference_raw, claim_start, claim_end)
    if rel is None:
        return _unresolved(invoked_reference_raw, "invoked_reference_not_unique_in_claim")
    legal = frozen_report.get("legal_check")
    legal_rows = _frozen_rows(legal.get("rows")) if isinstance(legal, Mapping) else []
    findings = [r for r in _frozen_rows(frozen_report.get("findings")) if r.get("finding_kind") != "legal"]
    matches = []
    for is_legal, rows in ((True, legal_rows), (False, findings)):
        for row in rows:
            match = _matches_row(
                row,
                legal=is_legal,
                paragraph=paragraph,
                invoked=invoked_reference_raw,
                rel_start=rel,
                claim_end=claim_end,
            )
            if match:
                matches.append((is_legal, row))
    if len(matches) != 1:
        return _unresolved(invoked_reference_raw, "invoked_reference_not_unique_in_frozen_report")
    is_legal, matched = matches[0]
    ref_id = matched.get("reference_id")
    if (
        not isinstance(ref_id, str)
        or not ref_id
        or sum(1 for row in (*legal_rows, *findings) if row.get("reference_id") == ref_id) != 1
    ):
        return _unresolved(invoked_reference_raw, "missing_or_duplicate_reference_id")
    matched_legal = matched if is_legal else None
    if matched_legal is not None:
        status = str(matched_legal.get("status") or "UNDETERMINED")
        reason = str(matched_legal.get("reason") or "")
        article_excerpt = matched_legal.get("article_excerpt")
        source_sha = matched_legal.get("source_sha256")
        untruncated_article = (
            matched_legal.get("article_excerpt_truncated") is False
            and isinstance(article_excerpt, str)
            and 1 <= len(article_excerpt) <= 1800
            and bool(article_excerpt.strip())
            and isinstance(source_sha, str)
            and _sha256_text(article_excerpt) == source_sha
        )
        tier1_rejected = status == "FAIL"
        context: dict[str, Any] = {
            "finding_kind": "legal",
            "reference_id": matched_legal.get("reference_id"),
            "article": matched_legal.get("article"),
            "corpus_version": matched_legal.get("corpus_version"),
            "corpus_pack_sha256": legal.get("corpus_pack_sha256") if isinstance(legal, Mapping) else None,
            "tier1_status": status,
            "tier1_reason": reason,
            "source_sha256": source_sha if isinstance(source_sha, str) else None,
            "source_excerpt": article_excerpt if untruncated_article else None,
            "tier1_rejected_must_remain_visible": tier1_rejected,
            "tier1_override_permitted": False,
        }
        if reason in _BLOCKED_LEGAL_REASONS or not untruncated_article:
            return context, "blocked_no_verified_source"
        if (
            matched_legal.get("draft_context_truncated") is not False
            or not _sha(context["corpus_pack_sha256"])
            or not context["corpus_version"]
            or status not in {"PASS", "FAIL", "UNDETERMINED"}
        ):
            return context, "blocked_no_verified_source"
        # A locator or a literal reproduction contains no separate inference.
        # Keep the original result visible; only a distinct assertion merits advice.
        selected = paragraph.text[claim_start:claim_end]
        citation = str(matched_legal["citation"])
        if re.match(r"[lL]['’](?=(?:article|art\.)\s*\d)", selected, re.I) and selected[2:].startswith(citation):
            selected = selected[2:]
        remainder = selected.replace(citation, "", 1).strip(" .,:;–-\t\n")
        literal_quote = matched_legal.get("quote")
        if not remainder or (
            status in {"PASS", "FAIL"} and isinstance(literal_quote, str) and literal_quote.strip()
            and remainder.strip('«»“”" ').strip().rstrip(".") == literal_quote.strip().rstrip(".")
        ):
            return context, "skipped_tier1_already_caught"
        return context, "eligible_on_selection"

    finding = matched
    raw_cite = finding.get("literal") or finding.get("raw_citation") or finding.get("literal_citation")
    fidelity = str(finding.get("fidelity") or "not_assessed")
    visual = finding.get("visual_assessment")
    visual_state = str(visual.get("state") or "") if isinstance(visual, Mapping) else ""
    visual_reason = str(visual.get("reason") or "") if isinstance(visual, Mapping) else ""
    page_mapping = str(finding.get("page_mapping") or "unmapped")
    tier1_rejected = fidelity in {"quote_not_found", "mismatch", "representation_conflict"}
    exhibit_ctx: dict[str, Any] = {
        "finding_kind": "exhibit",
        "reference_id": finding.get("reference_id"),
        "raw_citation": raw_cite or None,
        "page_mapping": page_mapping,
        "pdf_page": finding.get("pdf_page"),
        "tier1_status": fidelity,
        "tier1_reason": visual_reason or page_mapping,
        "source_sha256": finding.get("source_sha256"),
        "version_id": finding.get("version_id"),
        "source_text_sha256": None,
        "tier1_rejected_must_remain_visible": tier1_rejected,
        "tier1_override_permitted": False,
    }
    if (
        fidelity == "ocr_unreliable"
        or visual_state == "ocr_unreliable"
        or visual_reason
        in {
            "scan_without_independent_text_layer",
            "source_scan_ocr_unavailable",
            "ocr_unreliable",
            "unreliable_ocr_scan",
        }
    ):
        return exhibit_ctx, "blocked_unreliable_source"
    origin = finding.get("source_text_origin")
    if origin == "reliable_ocr_scan":
        ocr_quality = finding.get("ocr_quality")
        if (
            not isinstance(ocr_quality, Mapping)
            or ocr_quality.get("basis") != "reliable_ocr_scan"
            or ocr_quality.get("eligible_for_decision1") is not True
        ):
            return exhibit_ctx, "blocked_unreliable_source"
        exhibit_ctx["source_text_origin"] = "reliable_ocr_scan"
    if page_mapping != "mapped" or fidelity == "quote_not_found":
        return exhibit_ctx, "skipped_tier1_already_caught"
    if "representation_conflict" in (fidelity, visual_state, visual_reason):
        return exhibit_ctx, "blocked_unreliable_source"
    text = finding.get("source_text_context")
    version = finding.get("version_id")
    page = finding.get("pdf_page")
    sources = [r for r in _frozen_rows(frozen_report.get("sources")) if r.get("version_id") == version]
    if (
        finding.get("identity") == "resolved"
        and isinstance(version, str)
        and bool(version)
        and _sha(finding.get("source_sha256"))
        and type(page) is int
        and page >= 1
        and len(sources) == 1
        and sources[0].get("role") == "exhibit"
        and sources[0].get("sha256") == finding["source_sha256"]
        and type(sources[0].get("page_count")) is int
        and page <= sources[0]["page_count"]
        and sources[0].get("readback") != "integrity_mismatch"
        and isinstance(sources[0].get("filename"), str)
        and sources[0]["filename"].strip()
        and finding.get("source_text_context_partial") is False
        and isinstance(text, str)
        and 1 <= len(text) <= 1800
        and text.strip()
        and finding.get("fidelity") in {"exact_match", "not_assessed"}
    ):
        exhibit_ctx["source_text_sha256"] = _sha256_text(text)
        if paragraph.text[claim_start:claim_end].strip(" .,:;") == invoked_reference_raw.strip(" .,:;"):
            return exhibit_ctx, "skipped_tier1_already_caught"
        return exhibit_ctx, "eligible_on_selection"
    return exhibit_ctx, "blocked_no_verified_source"


def _anchor_candidate(
    *,
    raw_item: object,
    block_by_ordinal: Mapping[int, IndexedParagraph],
    snapshot: DossierReviewSnapshot,
    discovered_by: Literal["pass1", "pass2_omission_recovery"],
) -> tuple[dict[str, Any] | None, str | None]:
    """Strictly verify a single model-proposed claim against the exact block bytes."""
    if not isinstance(raw_item, Mapping):
        return None, "malformed_claim_object"
    ordinal = raw_item.get("paragraph_ordinal")
    quote = raw_item.get("exact_quote")
    invoked = raw_item.get("invoked_reference_raw")
    kind = raw_item.get("claim_kind", "factual")

    if type(ordinal) is not int or ordinal not in block_by_ordinal:
        return None, "paragraph_ordinal_out_of_block"
    if not isinstance(quote, str) or not quote.strip() or len(quote) > MAX_DRAFT_CONTEXT:
        return None, "invalid_or_oversize_quote"
    if invoked is not None and (not isinstance(invoked, str) or len(invoked) > 256):
        return None, "invalid_invoked_reference"
    invoked_clean = invoked.strip() if isinstance(invoked, str) and invoked.strip() else None
    if not isinstance(kind, str) or kind not in ALLOWED_CLAIM_KINDS:
        return None, "unknown_claim_kind"

    para = block_by_ordinal[ordinal]
    first = para.text.find(quote)
    if first < 0:
        return None, "quote_not_found_in_paragraph"
    if para.text.find(quote, first + 1) >= 0:
        return None, "ambiguous_quote_anchor"
    end = first + len(quote)
    if para.text[first:end] != quote:
        return None, "quote_offset_mismatch"

    tier1_ctx, eligibility = resolve_claim_tier1_context(
        paragraph=para,
        claim_start=first,
        claim_end=end,
        invoked_reference_raw=invoked_clean,
        frozen_report=snapshot.frozen_report,
    )
    if eligibility == "eligible_on_selection" and not all(
        key in snapshot.frozen_report for key in ("case_id", "brief_id", "snapshot_hash")
    ):
        eligibility = "blocked_no_verified_source"
    omits_qualifier = quote_omits_qualifier(para.text, first, end)

    claim: dict[str, Any] = {
        "snapshot_hash": snapshot.snapshot_hash,
        "brief_id": snapshot.brief_id,
        "part": para.part,
        "draft_sha256": snapshot.draft_sha256,
        "paragraph_region_start": para.region_start
        if para.region_start is not None
        else (0 if ordinal == 1 else None),
        "paragraph_ordinal": para.ordinal,
        "paragraph_sha256": para.text_sha256,
        "start": first,
        "end": end,
        "exact_quote": quote,
        "containing_paragraph": para.text,
        "invoked_reference_raw": invoked_clean,
        "claim_kind": kind,
        "discovered_by": discovered_by,
        "quote_omits_paragraph_qualifier": omits_qualifier,
        "tier1_context": tier1_ctx,
        "decision1_eligibility": eligibility,
        "tier1_override_permitted": False,
        "legal_support_verified": False,
        "release_authorized": False,
    }
    claim["queue_item_id"] = anchored_claim_id(
        case_id=snapshot.case_id, brief_id=snapshot.brief_id, draft_sha256=snapshot.draft_sha256, claim=claim
    )
    return claim, None


def anchored_claim_id(*, case_id: str, brief_id: str, draft_sha256: str, claim: Mapping[str, Any]) -> str:
    """Identity of immutable draft span, requested reference and frozen evidence (not model opinion)."""
    ctx = claim.get("tier1_context")
    binding = (
        tuple(
            ctx.get(k)
            for k in (
                "finding_kind",
                "reference_id",
                "corpus_pack_sha256",
                "corpus_version",
                "version_id",
                "source_sha256",
                "pdf_page",
                "source_text_sha256",
            )
        )
        if isinstance(ctx, Mapping)
        else None
    )
    payload = (
        "luna-claim-binding-v2",
        case_id,
        brief_id,
        draft_sha256,
        *(
            claim.get(k)
            for k in (
                "snapshot_hash",
                "part",
                "paragraph_region_start",
                "paragraph_ordinal",
                "paragraph_sha256",
                "start",
                "end",
                "exact_quote",
                "invoked_reference_raw",
                "claim_kind",
            )
        ),
        binding,
    )
    return "lclaim-" + _sha256_text(_canonical_json(payload))[:32]


def _select_pass2_targets(
    *,
    paragraphs: Sequence[IndexedParagraph],
    para_state: Mapping[int, dict[str, Any]],
    accepted_by_ordinal: Mapping[int, list[dict[str, Any]]],
) -> list[tuple[IndexedParagraph, list[str]]]:
    """Deterministically target ONLY paragraphs with uncovered content or high-risk cues."""
    targets: list[tuple[IndexedParagraph, list[str]]] = []
    for para in paragraphs:
        row = para_state[para.ordinal]
        if row["state"] != "analyzed_by_luna":
            continue
        existing = accepted_by_ordinal.get(para.ordinal, [])
        existing_spans = [(item["start"], item["end"]) for item in existing]
        cues = _detect_deterministic_cues(para.text)
        uncovered_cues = sorted(
            {
                label
                for label, c_start, c_end in cues
                if not any(s <= c_start and c_end <= e for s, e in existing_spans)
            }
        )
        row["uncovered_deterministic_cues"] = uncovered_cues
        if not existing:
            if uncovered_cues or (not _is_heading_only(para.text) and len(para.text.strip()) >= 25):
                targets.append((para, uncovered_cues or ["uncovered_paragraph"]))
        elif uncovered_cues:
            targets.append((para, uncovered_cues))
    return targets


def _merge_pass2_claim(
    candidate: dict[str, Any],
    existing_for_para: list[dict[str, Any]],
) -> bool:
    """Deduplicate identical anchors only. A wider quote is a different immutable proposal."""
    return any(item["queue_item_id"] == candidate["queue_item_id"] for item in existing_for_para)


def combine_tier1_and_ai_advisory(
    *,
    tier1_finding: Mapping[str, Any],
    ai_advisory_response: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Project Tier-1 verdict and optional AI opinion strictly side by side.

    Non-negotiable invariant: an AI advisory (even ``no_issue_suggested``) can
    NEVER replace, upgrade, or hide a Tier-1 rejection or unverified status.
    """
    tier1_status = str(tier1_finding.get("status") or tier1_finding.get("fidelity") or "UNDETERMINED")
    tier1_reason = str(tier1_finding.get("reason") or "")
    tier1_rejected = tier1_status in {"FAIL", "quote_not_found", "mismatch", "representation_conflict"}
    tier1_unverified = tier1_status in {"UNVERIFIED", "UNDETERMINED", "ocr_unreliable", "not_assessed"}

    ai_state = None
    ai_disposition = None
    if isinstance(ai_advisory_response, Mapping):
        ai_state = ai_advisory_response.get("state")
        advisory = ai_advisory_response.get("advisory")
        if isinstance(advisory, Mapping):
            ai_disposition = advisory.get("disposition")

    ai_conflict_with_tier1_rejection = bool(
        tier1_rejected and ai_state == "advisory_only" and ai_disposition == "no_issue_suggested"
    )
    return {
        "tier1_status": tier1_status,
        "tier1_reason": tier1_reason,
        "tier1_rejected": tier1_rejected,
        "tier1_unverified": tier1_unverified,
        "tier1_verdict_unchanged": True,
        "ai_state": ai_state,
        "ai_disposition": ai_disposition,
        "ai_conflict_with_tier1_rejection": ai_conflict_with_tier1_rejection,
        "tier1_override_permitted": False,
        "legal_support_verified": False,
        "release_authorized": False,
    }


def run_luna_multipass_review(
    snapshot: DossierReviewSnapshot,
    *,
    budget: MultipassBudget,
    call_budget: AtomicCallBudget,
    pass1_extract: BlockCall,
    pass2_omissions: BlockCall | None = None,
    before_call: BeforeBlockCall | None = None,
    host_reserve: Callable[[BlockScope], bool] | None = None,
    after_call: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Execute optional Luna Pass 1 + targeted Pass 2 on one frozen snapshot.

    Guarantees:
    - Tier-1 frozen report is read-only and never mutated.
    - Hard server-side budget reserved atomically BEFORE every external call.
    - Every paragraph ends in ``analyzed_by_luna``, ``not_examined``, or ``analysis_interrupted``.
    - Provider failure or budget exhaustion leaves remaining paragraphs ``not_examined``.
    - Zero raw client text appears in ``transmission_manifest``.
    """
    para_state: dict[int, dict[str, Any]] = {}
    eligible_paragraphs: list[IndexedParagraph] = []
    for para in snapshot.paragraphs:
        if not para.text.strip():
            continue
        oversize = len(para.text) > MAX_PARAGRAPH_CHARS
        para_state[para.ordinal] = {
            "ordinal": para.ordinal,
            "part": para.part,
            "paragraph_sha256": para.text_sha256,
            "state": "not_examined",
            "pass1_status": "skipped_oversize" if oversize else "not_run",
            "pass2_status": "disabled" if not budget.enable_pass2 else "not_targeted",
            "claims_pass1": 0,
            "claims_pass2": 0,
            "uncovered_deterministic_cues": [],
        }
        # Exclude only unambiguous numbered structural labels. Uppercase
        # statements and standalone numbers can themselves be material.
        if not oversize and re.fullmatch(
            r"(?:point|punt|section|chapitre|hoofdstuk|titre|titel|partie|deel)\s+\d+[.:]?",
            para.text.strip(), re.IGNORECASE,
        ):
            para_state[para.ordinal]["pass1_status"] = "skipped_heading"
        elif not oversize:
            eligible_paragraphs.append(para)

    accepted_by_ordinal: dict[int, list[dict[str, Any]]] = {}
    transmission_manifest: list[dict[str, Any]] = []
    rejected_unanchored = 0
    rejected_reasons: dict[str, int] = {}
    truncated_claims = 0
    pass2_duplicates_merged = 0
    pass1_calls_used = 0
    pass2_calls_used = 0
    pass1_halted_reason: str | None = None
    pass2_halted_reason: str | None = None

    def _record_rejection(reason: str) -> None:
        nonlocal rejected_unanchored
        rejected_unanchored += 1
        rejected_reasons[reason] = rejected_reasons.get(reason, 0) + 1

    def _total_accepted() -> int:
        return sum(len(rows) for rows in accepted_by_ordinal.values())

    # ---------------- PASS 1: Whole-pleading claim inventory by blocks ----------------
    pass1_blocks = _chunk_paragraphs(
        eligible_paragraphs,
        max_paragraphs=budget.max_block_paragraphs,
        max_chars=budget.max_block_chars,
    )
    for block_idx, block in enumerate(pass1_blocks):
        if pass1_halted_reason is not None:
            if pass1_halted_reason == "budget_exhausted":
                for para in block:
                    para_state[para.ordinal]["pass1_status"] = "skipped_budget"
            continue

        payload: Payload = {
            "mode": PASS1_MODE,
            "paragraphs": [{"ordinal": p.ordinal, "text": p.text} for p in block],
        }
        serialized = _canonical_json(payload)
        scope = BlockScope(
            stage="luna_pass1",
            block_index=block_idx,
            paragraph_ordinals=tuple(p.ordinal for p in block),
            char_count=len(serialized),
            payload_sha256=_sha256_text(serialized),
        )
        try:
            if before_call is not None:
                before_call(scope)
        except ConsentRevokedError:
            pass1_halted_reason = "consent_revoked"
            for para in block:
                para_state[para.ordinal]["state"] = "analysis_interrupted"
                para_state[para.ordinal]["pass1_status"] = "interrupted_consent"
            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "interrupted_consent",
                }
            )
            continue
        except BudgetExhaustedError:
            pass1_halted_reason = "budget_exhausted"
            for para in block:
                para_state[para.ordinal]["pass1_status"] = "skipped_budget"
            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "denied_budget",
                }
            )
            continue

        if (
            pass1_calls_used >= budget.max_pass1_calls
            or (pass1_calls_used + pass2_calls_used) >= budget.max_calls_total
            or not call_budget.reserve("luna_pass1")
            or (host_reserve is not None and host_reserve(scope) is not True)
        ):
            pass1_halted_reason = "budget_exhausted"
            for para in block:
                para_state[para.ordinal]["pass1_status"] = "skipped_budget"
            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "denied_budget",
                }
            )
            continue

        pass1_calls_used += 1

        try:
            response = pass1_extract(payload)
            if after_call is not None:
                after_call()
        except ConsentRevokedError:
            pass1_halted_reason = "consent_revoked"
            for para in block:
                para_state[para.ordinal]["state"] = "analysis_interrupted"
                para_state[para.ordinal]["pass1_status"] = "interrupted_consent"
            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "interrupted_consent",
                }
            )
            continue
        except Exception:
            pass1_halted_reason = "provider_error"
            for para in block:
                para_state[para.ordinal]["state"] = "analysis_interrupted"
                para_state[para.ordinal]["pass1_status"] = "interrupted_provider"
            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "provider_error",
                }
            )
            continue

        if not isinstance(response, Mapping) or not isinstance(response.get("claims"), list):
            pass1_halted_reason = "invalid_response"
            for para in block:
                para_state[para.ordinal]["state"] = "analysis_interrupted"
                para_state[para.ordinal]["pass1_status"] = "interrupted_provider"
            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "invalid_schema",
                }
            )
            continue

        raw_claims = response["claims"]
        if len(raw_claims) > budget.max_claims_per_block:
            truncated_claims += len(raw_claims) - budget.max_claims_per_block
            raw_claims = raw_claims[: budget.max_claims_per_block]

        block_map = {p.ordinal: p for p in block}
        for raw_item in raw_claims:
            if _total_accepted() >= budget.max_total_claims:
                truncated_claims += 1
                continue
            anchored, err = _anchor_candidate(
                raw_item=raw_item,
                block_by_ordinal=block_map,
                snapshot=snapshot,
                discovered_by="pass1",
            )
            if anchored is None:
                _record_rejection(err or "rejected")
                continue
            bucket = accepted_by_ordinal.setdefault(anchored["paragraph_ordinal"], [])
            if any(
                existing["queue_item_id"] == anchored["queue_item_id"]
                for existing in bucket
            ):
                continue
            bucket.append(anchored)
            para_state[anchored["paragraph_ordinal"]]["claims_pass1"] += 1

        for para in block:
            para_state[para.ordinal]["state"] = "analyzed_by_luna"
            para_state[para.ordinal]["pass1_status"] = "done"

        transmission_manifest.append(
            {
                "stage": scope.stage,
                "block_index": scope.block_index,
                "paragraph_ordinals": list(scope.paragraph_ordinals),
                "char_count": scope.char_count,
                "payload_sha256": scope.payload_sha256,
                "outcome": "ok",
            }
        )

    # ---------------- PASS 2: Targeted omission sweep (no re-voting) ----------------
    pass2_targets_count = 0
    if budget.enable_pass2 and pass2_omissions is not None and pass1_halted_reason is None:
        targeted = _select_pass2_targets(
            paragraphs=eligible_paragraphs,
            para_state=para_state,
            accepted_by_ordinal=accepted_by_ordinal,
        )
        pass2_targets_count = len(targeted)
        target_paragraphs = [item[0] for item in targeted]
        pass2_blocks = _chunk_paragraphs(
            target_paragraphs,
            max_paragraphs=budget.max_block_paragraphs,
            max_chars=budget.max_block_chars,
        )
        for block_idx, block in enumerate(pass2_blocks):
            if pass2_halted_reason is not None:
                status_after: Pass2Status = (
                    "skipped_budget"
                    if pass2_halted_reason == "budget_exhausted"
                    else "skipped_after_interrupt"
                )
                for para in block:
                    para_state[para.ordinal]["pass2_status"] = status_after
                continue

            p2_payload: Payload = {
                "mode": PASS2_MODE,
                "paragraphs": [
                    {
                        "ordinal": p.ordinal,
                        "text": p.text,
                        "already_extracted_quotes": [
                            c["exact_quote"] for c in accepted_by_ordinal.get(p.ordinal, [])
                        ],
                    }
                    for p in block
                ],
            }
            p2_serialized = _canonical_json(p2_payload)
            scope = BlockScope(
                stage="luna_pass2",
                block_index=block_idx,
                paragraph_ordinals=tuple(p.ordinal for p in block),
                char_count=len(p2_serialized),
                payload_sha256=_sha256_text(p2_serialized),
            )
            try:
                if before_call is not None:
                    before_call(scope)
            except ConsentRevokedError:
                pass2_halted_reason = "consent_revoked"
                for para in block:
                    para_state[para.ordinal]["state"] = "analysis_interrupted"
                    para_state[para.ordinal]["pass2_status"] = "interrupted_consent"
                transmission_manifest.append(
                    {
                        "stage": scope.stage,
                        "block_index": scope.block_index,
                        "paragraph_ordinals": list(scope.paragraph_ordinals),
                        "char_count": scope.char_count,
                        "payload_sha256": scope.payload_sha256,
                        "outcome": "interrupted_consent",
                    }
                )
                continue
            except BudgetExhaustedError:
                pass2_halted_reason = "budget_exhausted"
                for para in block:
                    para_state[para.ordinal]["pass2_status"] = "skipped_budget"
                transmission_manifest.append(
                    {
                        "stage": scope.stage,
                        "block_index": scope.block_index,
                        "paragraph_ordinals": list(scope.paragraph_ordinals),
                        "char_count": scope.char_count,
                        "payload_sha256": scope.payload_sha256,
                        "outcome": "denied_budget",
                    }
                )
                continue

            if (
                pass2_calls_used >= budget.max_pass2_calls
                or (pass1_calls_used + pass2_calls_used) >= budget.max_calls_total
                or not call_budget.reserve("luna_pass2")
                or (host_reserve is not None and host_reserve(scope) is not True)
            ):
                pass2_halted_reason = "budget_exhausted"
                for para in block:
                    para_state[para.ordinal]["pass2_status"] = "skipped_budget"
                transmission_manifest.append(
                    {
                        "stage": scope.stage,
                        "block_index": scope.block_index,
                        "paragraph_ordinals": list(scope.paragraph_ordinals),
                        "char_count": scope.char_count,
                        "payload_sha256": scope.payload_sha256,
                        "outcome": "denied_budget",
                    }
                )
                continue

            pass2_calls_used += 1

            try:
                response = pass2_omissions(p2_payload)
                if after_call is not None:
                    after_call()
            except ConsentRevokedError:
                pass2_halted_reason = "consent_revoked"
                for para in block:
                    para_state[para.ordinal]["state"] = "analysis_interrupted"
                    para_state[para.ordinal]["pass2_status"] = "interrupted_consent"
                transmission_manifest.append(
                    {
                        "stage": scope.stage,
                        "block_index": scope.block_index,
                        "paragraph_ordinals": list(scope.paragraph_ordinals),
                        "char_count": scope.char_count,
                        "payload_sha256": scope.payload_sha256,
                        "outcome": "interrupted_consent",
                    }
                )
                continue
            except Exception:
                pass2_halted_reason = "provider_error"
                for para in block:
                    para_state[para.ordinal]["state"] = "analysis_interrupted"
                    para_state[para.ordinal]["pass2_status"] = "interrupted_provider"
                transmission_manifest.append(
                    {
                        "stage": scope.stage,
                        "block_index": scope.block_index,
                        "paragraph_ordinals": list(scope.paragraph_ordinals),
                        "char_count": scope.char_count,
                        "payload_sha256": scope.payload_sha256,
                        "outcome": "provider_error",
                    }
                )
                continue

            if not isinstance(response, Mapping) or not isinstance(response.get("claims"), list):
                pass2_halted_reason = "invalid_response"
                for para in block:
                    para_state[para.ordinal]["state"] = "analysis_interrupted"
                    para_state[para.ordinal]["pass2_status"] = "interrupted_provider"
                transmission_manifest.append(
                    {
                        "stage": scope.stage,
                        "block_index": scope.block_index,
                        "paragraph_ordinals": list(scope.paragraph_ordinals),
                        "char_count": scope.char_count,
                        "payload_sha256": scope.payload_sha256,
                        "outcome": "invalid_schema",
                    }
                )
                continue

            raw_omissions = response["claims"]
            if len(raw_omissions) > budget.max_claims_per_block:
                truncated_claims += len(raw_omissions) - budget.max_claims_per_block
                raw_omissions = raw_omissions[: budget.max_claims_per_block]

            block_map = {p.ordinal: p for p in block}
            for raw_item in raw_omissions:
                if _total_accepted() >= budget.max_total_claims:
                    truncated_claims += 1
                    continue
                anchored, err = _anchor_candidate(
                    raw_item=raw_item,
                    block_by_ordinal=block_map,
                    snapshot=snapshot,
                    discovered_by="pass2_omission_recovery",
                )
                if anchored is None:
                    _record_rejection(err or "rejected")
                    continue
                bucket = accepted_by_ordinal.setdefault(anchored["paragraph_ordinal"], [])
                if _merge_pass2_claim(anchored, bucket):
                    pass2_duplicates_merged += 1
                    continue
                bucket.append(anchored)
                para_state[anchored["paragraph_ordinal"]]["claims_pass2"] += 1

            for para in block:
                para_state[para.ordinal]["pass2_status"] = "done"

            transmission_manifest.append(
                {
                    "stage": scope.stage,
                    "block_index": scope.block_index,
                    "paragraph_ordinals": list(scope.paragraph_ordinals),
                    "char_count": scope.char_count,
                    "payload_sha256": scope.payload_sha256,
                    "outcome": "ok",
                }
            )

    # ---------------- Deterministic serialization & coverage ledger ----------------
    ordered_claims: list[dict[str, Any]] = []
    for ordinal in sorted(accepted_by_ordinal):
        ordered_claims.extend(
            sorted(
                accepted_by_ordinal[ordinal],
                key=lambda item: (item["start"], item["end"], item["queue_item_id"]),
            )
        )

    ordered_paragraphs = [para_state[k] for k in sorted(para_state)]
    analyzed_count = sum(1 for row in ordered_paragraphs if row["state"] == "analyzed_by_luna")
    not_examined_count = sum(1 for row in ordered_paragraphs if row["state"] == "not_examined")
    interrupted_count = sum(1 for row in ordered_paragraphs if row["state"] == "analysis_interrupted")

    pass1_claims_count = sum(1 for c in ordered_claims if c["discovered_by"] == "pass1")
    pass2_new_claims_count = sum(
        1 for c in ordered_claims if c["discovered_by"] == "pass2_omission_recovery"
    )
    budget_state = call_budget.snapshot()

    return {
        "schema": QUEUE_SCHEMA,
        "case_id": snapshot.case_id,
        "brief_id": snapshot.brief_id,
        "snapshot_hash": snapshot.snapshot_hash,
        "draft_sha256": snapshot.draft_sha256,
        "destination": snapshot.destination,
        "model": snapshot.model,
        "claims": ordered_claims,
        "coverage": {
            "total_paragraphs": len(ordered_paragraphs),
            "analyzed_by_luna_count": analyzed_count,
            "not_examined_count": not_examined_count,
            "analysis_interrupted_count": interrupted_count,
            "unscanned_docx_parts": list(snapshot.unscanned_parts),
            "analyzed_means_verified": False,
            "pass1_halted_reason": pass1_halted_reason,
            "pass2_halted_reason": pass2_halted_reason,
            "paragraphs": ordered_paragraphs,
        },
        "metrics": {
            "enable_pass2": budget.enable_pass2,
            "pass1_calls_used": pass1_calls_used,
            "pass2_calls_used": pass2_calls_used,
            "total_calls_used": pass1_calls_used + pass2_calls_used,
            "budget_calls_limit": budget_state["limit"],
            "budget_calls_used_total": budget_state["used"],
            "budget_calls_denied": budget_state["denied"],
            "pass1_claims_count": pass1_claims_count,
            "pass2_targets_count": pass2_targets_count,
            "pass2_new_claims_count": pass2_new_claims_count,
            "pass2_duplicates_merged": pass2_duplicates_merged,
            "rejected_unanchored_count": rejected_unanchored,
            "rejected_reasons": dict(sorted(rejected_reasons.items())),
            "truncated_claims_count": truncated_claims,
            "uncited_claims_count": sum(
                1 for c in ordered_claims if c["decision1_eligibility"] == "uncited_claim_human_review"
            ),
            "eligible_decision1_count": sum(
                1 for c in ordered_claims if c["decision1_eligibility"] == "eligible_on_selection"
            ),
            "skipped_tier1_count": sum(
                1 for c in ordered_claims if c["decision1_eligibility"] == "skipped_tier1_already_caught"
            ),
            "blocked_source_count": sum(
                1
                for c in ordered_claims
                if c["decision1_eligibility"] in {"blocked_unreliable_source", "blocked_no_verified_source"}
            ),
        },
        "authority_boundaries": {
            "tier1_mutated": False,
            "tier1_override_permitted": False,
            "legal_support_verified": False,
            "release_authorized": False,
            "analyzed_means_verified": False,
        },
        "transmission_manifest": transmission_manifest,
    }
