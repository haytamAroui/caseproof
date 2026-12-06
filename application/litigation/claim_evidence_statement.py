"""Unmounted evidence-attestation statement for one human claim-review request.

The issuer must reopen the trusted snapshot and original bytes; the verifier
must resolve fresh signed scope and rights under the dossier transaction lock.
Neither this model nor the signature records a human decision.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from uuid import UUID

from application.litigation.claim_evidence_binding import ClaimEvidenceBinding

_SHA = re.compile(r"[0-9a-f]{64}")
_CLAIM = re.compile(r"claim-[0-9a-f]{24}")
_MAX_TTL_SECONDS = 120
_PURPOSE = "caseproof:verified-claim-exhibit:v1"


def _canonical_id(value: str) -> bool:
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return parsed.int != 0 and str(parsed) == value


@dataclass(frozen=True, slots=True)
class ClaimEvidenceScope:
    organization_id: str
    matter_id: str
    actor_id: str
    request_id: str
    inventory_confirmation_id: str
    draft_version_id: str
    exhibit_document_id: str
    binding: ClaimEvidenceBinding

    def __post_init__(self) -> None:
        b = self.binding
        if not isinstance(b, ClaimEvidenceBinding):
            raise ValueError("invalid claim evidence scope")
        if (
            not all(map(_canonical_id, (
                self.organization_id, self.matter_id, self.actor_id, self.request_id,
                self.inventory_confirmation_id, self.draft_version_id, self.exhibit_document_id,
                b.version_id,
            )))
            or not all(isinstance(value, str) and _SHA.fullmatch(value) for value in (
                b.snapshot, b.draft_sha256, b.original_sha256, b.page_text_sha256,
            ))
            or not isinstance(b.claim_id, str)
            or not _CLAIM.fullmatch(b.claim_id)
            or any(type(value) is not int for value in (b.pdf_page, b.start, b.end))
            or not 1 <= b.pdf_page <= 2_147_483_647
            or not 0 <= b.start < b.end <= 2_147_483_647
        ):
            raise ValueError("invalid claim evidence scope")


@dataclass(frozen=True, slots=True)
class ClaimEvidenceStatement:
    scope: ClaimEvidenceScope
    issued_at: int
    expires_at: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.scope, ClaimEvidenceScope)
            or type(self.issued_at) is not int
            or type(self.expires_at) is not int
            or not 0 < self.issued_at < self.expires_at <= 253_402_300_799
            or self.expires_at - self.issued_at > _MAX_TTL_SECONDS
        ):
            raise ValueError("invalid claim evidence statement lifetime")

    def canonical_bytes(self) -> bytes:
        s = self.scope
        b = s.binding
        return json.dumps([
            _PURPOSE, s.organization_id, s.matter_id, s.actor_id, s.request_id,
            s.inventory_confirmation_id, s.draft_version_id, s.exhibit_document_id,
            b.snapshot, b.draft_sha256, b.claim_id, b.version_id, b.original_sha256,
            b.pdf_page, b.page_text_sha256, b.start, b.end, self.issued_at, self.expires_at,
        ], separators=(",", ":"), ensure_ascii=True).encode("ascii")

    def matches_current_scope(self, current: ClaimEvidenceScope | None, now: int) -> bool:
        """A missing or stale transaction scope is never a successful retry."""
        return type(now) is int and self.issued_at <= now < self.expires_at and self.scope == current
