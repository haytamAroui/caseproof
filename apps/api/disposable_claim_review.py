"""Unmounted composition for one review write inside a trusted transaction."""

from __future__ import annotations

from typing import Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from application.litigation.claim_evidence_statement import ClaimEvidenceScope, ClaimEvidenceStatement
from application.litigation.claim_review_record import ClaimReviewIntent, RecordedClaimReview
from apps.api.disposable_claim_evidence import verify_claim_evidence


class ClaimReviewUnavailable(ValueError):
    """The selected request is no longer available for review."""


class ClaimReviewConflict(ValueError):
    """A current request ID was already used for a different intent."""


class LockedClaimReview(Protocol):
    """Implement inside the matter lock, with signed actor and rights checks."""

    def current_scope(self, selection: ClaimEvidenceScope) -> ClaimEvidenceScope | None: ...
    def now(self) -> int: ...
    def by_request(self, scope: ClaimEvidenceScope) -> RecordedClaimReview | None: ...
    def append_with_audit(self, record: RecordedClaimReview) -> None: ...


def record_claim_review(
    tx: LockedClaimReview,
    statement: ClaimEvidenceStatement,
    signature: bytes,
    intent: ClaimReviewIntent,
    *,
    issuer_key: Ed25519PublicKey,
) -> RecordedClaimReview:
    """The adapter must not return success until transaction commit.

    The issuer key is trusted configuration, not part of a user command.
    Current authorization and evidence verification precede even a retry.
    A fresh proof can recover the same unchanged request after expiry.
    """
    current = tx.current_scope(statement.scope)
    now = tx.now()
    if current is None or not verify_claim_evidence(statement, signature, issuer_key, current=current, now=now):
        raise ClaimReviewUnavailable("claim review unavailable")
    prior = tx.by_request(current)
    if prior is not None:
        if prior.scope != current or prior.intent != intent:
            raise ClaimReviewConflict("claim review request already used")
        return prior
    record = RecordedClaimReview(current, intent, now)
    tx.append_with_audit(record)
    return record
