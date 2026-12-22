"""Structured log redaction filter for packaged CaseProof services (SEC-07).

Removes bearer tokens, JWTs, API keys, passwords, shared proxy/worker secrets,
query strings, URL userinfo, and email addresses before log records emit.
"""
from __future__ import annotations

import logging
import re

_URL_USERINFO_RE = re.compile(r"(://[^:/\s]+:)[^@\s]+@")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_PROVIDER_KEY_RE = re.compile(r"\b(?:sb_publishable_|sb_secret_|sbp_|sk-|rq-)[A-Za-z0-9_-]{6,}")
# Rotation keys may be comma-separated, individually quoted, or formatted across
# lines by structured loggers. Once a key-ring value starts, discard its tail;
# losing diagnostic context is preferable to leaking an ambiguous list member.
_ROTATION_LIST_RE = re.compile(
    r"""(?is)\b(caseproof_(?:write_auth_previous_hmac_secrets|receipt_hmac_previous_secrets|"""
    r"""proxy_previous_shared_secrets|ocr_worker_previous_tokens))["']?\s*([=:]).*"""
)
_KV_SECRET_RE = re.compile(
    r"(?i)\b("
    r"password|passwd|secret|token|apikey|api[_-]?key|authorization|cookie|"
    r"set-cookie|x-caseproof-proxy-secret|x-caseproof-ocr-token|"
    r"x-caseproof-user-bearer|x-caseproof-write-signature|"
    r"caseproof_write_supabase_service_key|caseproof_write_auth_hmac_secret|"
    r"caseproof_receipt_hmac_secret|"
    r"caseproof_proxy_shared_secret|"
    r"caseproof_ocr_worker_token|"
    r"caseproof_page_worker_secret|"
    r"caseproof_requesty_eu_key|caseproof_luna_ledger_fernet_key|"
    r"caseproof_luna_postgres_dsn"
    r")\s*([=:])\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)"
)
_QUERY_STRING_RE = re.compile(r"([/?][^\s?#\"']*)\?[^\s#\"']+")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_TARGET_LOGGERS = (
    "",
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "fastapi",
    "caseproof.write_authorizer",
    "caseproof.write_authorizer.audit",
)


def redact_log_text(text: str) -> str:
    """Scrub secret-shaped substrings, query strings, and emails from log text."""
    redacted = _ROTATION_LIST_RE.sub(r"\1\2[redacted]", text)
    redacted = _URL_USERINFO_RE.sub(r"\1***@", redacted)
    redacted = _BEARER_RE.sub("Bearer [redacted-token]", redacted)
    redacted = _JWT_RE.sub("[redacted-token]", redacted)
    redacted = _PROVIDER_KEY_RE.sub("[redacted-key]", redacted)
    redacted = _KV_SECRET_RE.sub(r"\1\2[redacted]", redacted)
    redacted = _QUERY_STRING_RE.sub(r"\1?[redacted]", redacted)
    redacted = _EMAIL_RE.sub("[redacted-email]", redacted)
    return redacted


class RedactingLogFilter(logging.Filter):
    """Logging filter that redacts message text before emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = f"{record.msg} {record.args}"
        record.msg = redact_log_text(rendered)
        record.args = ()
        return True


def install_log_redaction() -> None:
    """Idempotently attach RedactingLogFilter to root, uvicorn, and fastapi loggers."""
    for name in _TARGET_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(existing, RedactingLogFilter) for existing in logger.filters):
            logger.addFilter(RedactingLogFilter())
