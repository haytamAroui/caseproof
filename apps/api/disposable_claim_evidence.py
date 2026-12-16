"""Disposable Ed25519 adapter candidate; never use as a mounted write authority."""

from __future__ import annotations

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from application.litigation.claim_evidence_statement import ClaimEvidenceScope, ClaimEvidenceStatement


def sign_claim_evidence(statement: ClaimEvidenceStatement, issuer_key: Ed25519PrivateKey) -> bytes:
    """Only for a private verifier that independently reconstructed this statement."""
    return issuer_key.sign(statement.canonical_bytes())


def verify_claim_evidence(
    statement: ClaimEvidenceStatement,
    signature: bytes,
    issuer_key: Ed25519PublicKey,
    *,
    current: ClaimEvidenceScope | None,
    now: int,
) -> bool:
    """Compare fresh signed scope before checking cryptographic provenance.

    A future transaction still needs to check access, rights and currentness,
    and must append the human decision and audit record together.
    """
    if not statement.matches_current_scope(current, now) or type(signature) is not bytes or len(signature) != 64:
        return False
    try:
        issuer_key.verify(signature, statement.canonical_bytes())
    except InvalidSignature:
        return False
    return True
