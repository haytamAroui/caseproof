"""Dedicated trusted write authorization service for CaseProof pilot packaging (PR #284).

Isolates the Supabase service-role credential outside the API container behind
a signed internal HTTP boundary restricted to purpose-specific allowlisted RPCs:
- ``caseproof_reviewed_edition_commit`` (new review snapshot only)
- ``caseproof_dossier_draft_activate``
- ``caseproof_dossier_export_release`` (``p_action == "release"`` only)

Does NOT enable AI deep review or approve SEC-01..16.
"""
from __future__ import annotations

from apps.write_authorizer.audit import GENESIS_HASH, WriteAuditLogger, verify_audit_chain
from apps.write_authorizer.client import RemoteWriteAuthorizerClient, WriteAuthorizerPort
from apps.write_authorizer.signing import (
    HEADER_AUDIT_HASH,
    HEADER_BODY_SHA256,
    HEADER_NONCE,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    HEADER_USER_BEARER,
    PROTOCOL_VERSION,
    NonceReplayCache,
    OperationIdempotencyTracker,
    sign_write_request,
    validate_internal_authorizer_url,
    validate_shared_hmac_secret,
    verify_write_signature,
)
from apps.write_authorizer.supabase_gateway import (
    ALLOWED_PRIVILEGED_RPCS,
    ALLOWED_USER_RPCS,
    SupabaseWriteGateway,
    validate_service_key,
)

__all__ = [
    "ALLOWED_PRIVILEGED_RPCS",
    "ALLOWED_USER_RPCS",
    "GENESIS_HASH",
    "HEADER_AUDIT_HASH",
    "HEADER_BODY_SHA256",
    "HEADER_NONCE",
    "HEADER_SIGNATURE",
    "HEADER_TIMESTAMP",
    "HEADER_USER_BEARER",
    "NonceReplayCache",
    "OperationIdempotencyTracker",
    "PROTOCOL_VERSION",
    "RemoteWriteAuthorizerClient",
    "SupabaseWriteGateway",
    "WriteAuditLogger",
    "WriteAuthorizerPort",
    "sign_write_request",
    "validate_internal_authorizer_url",
    "validate_service_key",
    "validate_shared_hmac_secret",
    "verify_audit_chain",
    "verify_write_signature",
]
