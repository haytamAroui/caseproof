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
    r"\b\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?\s*(?:€|EUR|%|jours?|dagen|mois|maanden|ans?|jaar)\b"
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
    r"|niettemin|voor\s+zover)\b",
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

    def __post_init__(self) -> None:
        if type(self.ordinal) is not int or self.ordinal < 1:
            raise ValueError("paragraph ordinal must be a positive integer")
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


def _span_iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    if inter == 0:
        return 0.0
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union > 0 else 0.0


def _span_contained(inner: tuple[int, int], outer: tuple[int, int]) -> bool:
    return outer[0] <= inner[0] and inner[1] <= outer[1]


def _quote_omits_qualifier(paragraph_text: str, start: int, end: int) -> bool:
    for match in _RESERVATION_CUE.finditer(paragraph_text):
        if match.end() <= start or match.start() >= end:
            return True
    return False


def _find_tier1_context(
    *,
    paragraph_text: str,
    invoked_reference_raw: str | None,
    frozen_report: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, Decision1Eligibility]:
    """Read-only join with immutable Tier-1 legal rows and exhibit findings."""
    legal = frozen_report.get("legal_check")
    legal_rows = legal.get("rows", []) if isinstance(legal, Mapping) else []
    stripped_para = paragraph_text.strip()

    matched_legal: Mapping[str, Any] | None = None
    for row in legal_rows:
        if not isinstance(row, Mapping):
            continue
        draft_ctx = row.get("draft_context")
        if isinstance(draft_ctx, str) and draft_ctx.strip() == stripped_para:
            # Prefer a row that actually bound an article over an unbound quote row.
            if matched_legal is None or (
                matched_legal.get("article") is None and row.get("article") is not None
            ):
                matched_legal = row

    if matched_legal is not None:
        status = str(matched_legal.get("status") or "UNDETERMINED")
        reason = str(matched_legal.get("reason") or "")
        article_excerpt = matched_legal.get("article_excerpt")
        source_sha = matched_legal.get("source_sha256")
        untruncated_article = (
            matched_legal.get("article_excerpt_truncated") is False
            and isinstance(article_excerpt, str)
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
            "tier1_status": status,
            "tier1_reason": reason,
            "source_sha256": source_sha if isinstance(source_sha, str) else None,
            "source_excerpt": article_excerpt if untruncated_article else None,
            "tier1_rejected_must_remain_visible": tier1_rejected,
            "tier1_override_permitted": False,
        }
        if reason in _BLOCKED_LEGAL_REASONS or not untruncated_article:
            return context, "blocked_no_verified_source"
        if matched_legal.get("draft_context_truncated") is not False:
            return context, "blocked_no_verified_source"
        return context, "eligible_on_selection"

    findings = frozen_report.get("findings", [])
    if isinstance(findings, Sequence):
        ref_norm = (invoked_reference_raw or "").strip().casefold()
        for finding in findings:
            if not isinstance(finding, Mapping) or finding.get("finding_kind") == "legal":
                continue
            raw_cite = str(finding.get("raw_citation") or finding.get("literal_citation") or "").strip()
            quoted = str(finding.get("quoted_text") or "").strip()
            matches_para = (
                (bool(raw_cite) and raw_cite.casefold() in stripped_para.casefold())
                or (bool(quoted) and quoted in stripped_para)
                or (bool(ref_norm) and bool(raw_cite) and ref_norm in raw_cite.casefold())
            )
            if not matches_para:
                continue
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
                "tier1_rejected_must_remain_visible": tier1_rejected,
                "tier1_override_permitted": False,
            }
            if (
                fidelity == "ocr_unreliable"
                or visual_state == "ocr_unreliable"
                or visual_reason == "scan_without_independent_text_layer"
            ):
                return exhibit_ctx, "blocked_unreliable_source"
            if page_mapping != "mapped" or fidelity == "quote_not_found":
                return exhibit_ctx, "skipped_tier1_already_caught"
            if fidelity == "representation_conflict" or visual_state == "representation_conflict":
                return exhibit_ctx, "blocked_unreliable_source"
            if (
                finding.get("identity") == "resolved"
                and finding.get("source_text_context_partial") is False
                and isinstance(finding.get("source_text_context"), str)
                and bool(finding["source_text_context"].strip())
            ):
                return exhibit_ctx, "eligible_on_selection"
            return exhibit_ctx, "blocked_no_verified_source"

    if invoked_reference_raw:
        return (
            {
                "finding_kind": "unresolved_reference",
                "reference_id": None,
                "raw_citation": invoked_reference_raw,
                "tier1_status": "UNVERIFIED",
                "tier1_reason": "invoked_reference_not_resolved_in_frozen_report",
                "source_sha256": None,
                "tier1_rejected_must_remain_visible": False,
                "tier1_override_permitted": False,
            },
            "blocked_no_verified_source",
        )
    return None, "uncited_claim_human_review"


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

    tier1_ctx, eligibility = _find_tier1_context(
        paragraph_text=para.text,
        invoked_reference_raw=invoked_clean,
        frozen_report=snapshot.frozen_report,
    )
    identity_payload = (
        QUEUE_SCHEMA,
        snapshot.snapshot_hash,
        snapshot.draft_sha256,
        para.part,
        para.ordinal,
        para.text_sha256,
        first,
        end,
        quote,
    )
    queue_item_id = "lclaim-" + _sha256_text(_canonical_json(identity_payload))[:32]
    omits_qualifier = _quote_omits_qualifier(para.text, first, end)

    return (
        {
            "queue_item_id": queue_item_id,
            "snapshot_hash": snapshot.snapshot_hash,
            "brief_id": snapshot.brief_id,
            "part": para.part,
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
        },
        None,
    )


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
            if not _is_heading_only(para.text) and (len(para.text.strip()) >= 25 or bool(uncovered_cues)):
                targets.append((para, uncovered_cues or ["uncovered_paragraph"]))
        elif uncovered_cues:
            targets.append((para, uncovered_cues))
    return targets


def _merge_pass2_claim(
    candidate: dict[str, Any],
    existing_for_para: list[dict[str, Any]],
) -> bool:
    """Return True if candidate is a duplicate/near-duplicate of an existing span."""
    cand_span = (candidate["start"], candidate["end"])
    for item in existing_for_para:
        ex_span = (item["start"], item["end"])
        if cand_span == ex_span:
            return True
        if _span_contained(cand_span, ex_span) or _span_iou(cand_span, ex_span) >= 0.8:
            return True
        if _span_contained(ex_span, cand_span):
            # Keep the fuller verbatim span without duplicating the queue entry.
            item["start"] = candidate["start"]
            item["end"] = candidate["end"]
            item["exact_quote"] = candidate["exact_quote"]
            item["quote_omits_paragraph_qualifier"] = candidate["quote_omits_paragraph_qualifier"]
            return True
    return False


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
        if not oversize:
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
                existing["start"] == anchored["start"] and existing["end"] == anchored["end"]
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
