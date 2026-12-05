"""Candidate binding for a future signed claim review; never a decision receipt."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from application.litigation.claim_exhibit_candidates import ExhibitPage, PassageLead

_SHA = re.compile(r"[0-9a-f]{64}")
_CLAIM = re.compile(r"claim-[0-9a-f]{24}")


@dataclass(frozen=True, slots=True)
class ClaimEvidenceBinding:
    snapshot: str
    draft_sha256: str
    claim_id: str
    version_id: str
    original_sha256: str
    pdf_page: int
    page_text_sha256: str
    start: int
    end: int

    @property
    def fingerprint(self) -> str:
        # Deliberately include snapshot and page representation, not only the quote.
        key = json.dumps([
            "caseproof-claim-evidence-binding-v1",
            self.snapshot, self.draft_sha256, self.claim_id, self.version_id,
            self.original_sha256, self.pdf_page, self.page_text_sha256, self.start, self.end,
        ], ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(key.encode("utf-8")).hexdigest()


def bind_claim_evidence(
    *, snapshot: str, draft_sha256: str, claim_id: str, candidate: PassageLead, current: ExhibitPage,
) -> ClaimEvidenceBinding:
    """Bind only a server-resolved claim and a server-reread exhibit span.

    The caller must enforce matter authorization and atomic snapshot
    freshness in the existing dossier transaction. A fingerprint is
    an integrity reference, not a permission or a human signature.
    """
    if not (_SHA.fullmatch(snapshot) and _SHA.fullmatch(draft_sha256) and _CLAIM.fullmatch(claim_id)):
        raise ValueError("invalid claim review scope")
    text = current.text
    if (
        not text
        or current.version_id != candidate.version_id
        or current.original_sha256 != candidate.original_sha256
        or current.pdf_page != candidate.pdf_page
        or hashlib.sha256(text.encode("utf-8")).hexdigest() != candidate.page_text_sha256
        or not 0 <= candidate.start < candidate.end <= len(text)
        or text[candidate.start:candidate.end] != candidate.excerpt
    ):
        raise ValueError("exhibit passage changed or is unavailable")
    return ClaimEvidenceBinding(
        snapshot=snapshot, draft_sha256=draft_sha256, claim_id=claim_id,
        version_id=candidate.version_id, original_sha256=candidate.original_sha256,
        pdf_page=candidate.pdf_page, page_text_sha256=candidate.page_text_sha256,
        start=candidate.start, end=candidate.end,
    )
