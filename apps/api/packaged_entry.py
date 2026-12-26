"""Packaged non-development ASGI entrypoint behind TLS proxy and isolated OCR (Step 7).

Fail-closed by design: refuses development profile, dev-only secrets/routes,
in-process OCR, AI deep review flags, missing rights enforcement, HTTP traffic,
or missing trusted-proxy boundaries. Does NOT approve SEC-01..16 or pilot data.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from fastapi import FastAPI

from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.legal_discovery_research_config import legal_discovery_research_ports
from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.log_redaction import install_log_redaction
from apps.api.signed_live_brief_composer import ComposedSignedBriefPublisher
from apps.api.signed_live_composition import (
    assemble_request_workbench,
    legal_corpus_provider,
    live_signed_ports,
    packaged_opt_in_deep_review_ports,
)
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_rpc import API_KEY
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from apps.api.supabase_config import resolve_target
from apps.api.supabase_headless_matter_store import SupabaseHeadlessMatterStore
from apps.write_authorizer.client import RemoteWriteAuthorizerClient, WriteAuthorizerPort
from infrastructure.legal_sources.regional.signed_vlaamse import regional_from_env
from infrastructure.legal_sources.reviewed_access import from_environ as reviewed_law_library
from infrastructure.parsers.pdf_ocr import PDFOCRAdapter
from infrastructure.parsers.remote_ocr_client import RemotePDFOCR

_FORBIDDEN_DEV_VARS = (
    "CASEPROOF_DEV_AUTH_ADMIN_KEY",
    "CASEPROOF_DEV_PUBLISHABLE_KEY",
    "CASEPROOF_LUNA_NATIVE_CONSENT_DEV",
    "CASEPROOF_PHASE3_LIVE",
    "CASEPROOF_WRITE_CAPABILITY",
    "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_SECRET_KEY",
)


def _validate_secret_value(value: str, name: str) -> str:
    if (
        not isinstance(value, str)
        or not 32 <= len(value) <= 256
        or any(ch.isspace() for ch in value)
        or value.startswith(("sb_", "eyJ"))
    ):
        raise ValueError(f"{name} must be a dedicated secret (>=32 chars)")
    return value


def _require_secret(env: Mapping[str, str], name: str) -> str:
    return _validate_secret_value(env.get(name, ""), name)


def create_packaged_app(environ: Mapping[str, str] | None = None) -> FastAPI:
    """Build the hardened packaged ASGI app from explicit non-dev environment config."""
    install_log_redaction()
    env = dict(os.environ if environ is None else environ)

    target = resolve_target(env, require_explicit=True)
    if any(key.startswith("CASEPROOF_REVIEWED_EU_") for key in env):
        raise ValueError("Reviewed EU inspection is DEV-only")
    if target.profile == "development":
        raise ValueError("Packaged entrypoint forbids development profile")

    for forbidden in _FORBIDDEN_DEV_VARS:
        if env.get(forbidden):
            raise ValueError(f"Development-only setting forbidden in packaged mode: {forbidden}")

    publishable_key = env.get("CASEPROOF_SUPABASE_PUBLISHABLE_KEY", "")
    if not publishable_key or not API_KEY.fullmatch(publishable_key):
        raise ValueError("CASEPROOF_SUPABASE_PUBLISHABLE_KEY must be a valid publishable key")

    if env.get("ENFORCE_DOCUMENT_RIGHTS", "true") != "true":
        raise ValueError("ENFORCE_DOCUMENT_RIGHTS must remain true in packaged mode")

    receipt_hmac_secret = _require_secret(env, "CASEPROOF_RECEIPT_HMAC_SECRET")
    page_worker_secret = _require_secret(env, "CASEPROOF_PAGE_WORKER_SECRET")
    proxy_shared_secret = _require_secret(env, "CASEPROOF_PROXY_SHARED_SECRET")
    raw_prev_proxy = env.get("CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS", "")
    previous_proxy_secrets = tuple(
        _validate_secret_value(item.strip(), "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS")
        for item in raw_prev_proxy.split(",")
        if item.strip()
    )

    raw_cidrs = env.get("CASEPROOF_TRUSTED_PROXY_CIDRS", "")
    trusted_proxy_cidrs = tuple(item.strip() for item in raw_cidrs.split(",") if item.strip())
    if not trusted_proxy_cidrs:
        raise ValueError("CASEPROOF_TRUSTED_PROXY_CIDRS is required in packaged mode")

    if env.get("CASEPROOF_REQUIRE_HTTPS", "YES") != "YES":
        raise ValueError("CASEPROOF_REQUIRE_HTTPS must be YES in packaged mode")

    ocr_mode = env.get("CASEPROOF_OCR_MODE", "isolated-worker").strip()
    ocr: PDFOCRAdapter | None
    if ocr_mode == "isolated-worker":
        worker_url = env.get("CASEPROOF_OCR_WORKER_URL", "").strip()
        worker_token = _require_secret(env, "CASEPROOF_OCR_WORKER_TOKEN")
        if not worker_url:
            raise ValueError("CASEPROOF_OCR_WORKER_URL required when CASEPROOF_OCR_MODE=isolated-worker")
        ocr = RemotePDFOCR(worker_url, worker_token)
    elif ocr_mode == "disabled":
        ocr = None
    else:
        raise ValueError("CASEPROOF_OCR_MODE must be isolated-worker or disabled")

    # Isolated trusted write-authorizer service (PR #284).
    # The API container NEVER receives raw Supabase service-role credentials.
    write_auth_mode = env.get("CASEPROOF_WRITE_AUTHORIZER_MODE", "isolated-service").strip()
    write_authorizer: WriteAuthorizerPort | None
    if write_auth_mode == "isolated-service":
        authorizer_url = env.get("CASEPROOF_WRITE_AUTHORIZER_URL", "").strip()
        authorizer_secret = _require_secret(env, "CASEPROOF_WRITE_AUTH_HMAC_SECRET")
        if not authorizer_url:
            raise ValueError(
                "CASEPROOF_WRITE_AUTHORIZER_URL required when CASEPROOF_WRITE_AUTHORIZER_MODE=isolated-service"
            )
        if authorizer_secret in {
            receipt_hmac_secret,
            page_worker_secret,
            proxy_shared_secret,
            *previous_proxy_secrets,
            env.get("CASEPROOF_OCR_WORKER_TOKEN"),
        }:
            raise ValueError("CASEPROOF_WRITE_AUTH_HMAC_SECRET must be distinct from other secrets")
        write_authorizer = RemoteWriteAuthorizerClient(authorizer_url, authorizer_secret)
    elif write_auth_mode == "disabled":
        write_authorizer = None
    else:
        raise ValueError("CASEPROOF_WRITE_AUTHORIZER_MODE must be isolated-service or disabled")

    workspace_dir = Path(
        env.get("CASEPROOF_WORKSPACE_DIR") or (Path(__file__).resolve().parents[2] / "frontend" / "dist")
    )
    if not (workspace_dir / "index.html").is_file():
        raise ValueError("Built frontend workspace index.html required")

    internal_secrets = {
        receipt_hmac_secret,
        page_worker_secret,
        proxy_shared_secret,
        *previous_proxy_secrets,
        env.get("CASEPROOF_OCR_WORKER_TOKEN", ""),
        env.get("CASEPROOF_WRITE_AUTH_HMAC_SECRET", ""),
    }
    for ai_secret_name in ("CASEPROOF_REQUESTY_EU_KEY", "CASEPROOF_LUNA_LEDGER_FERNET_KEY"):
        ai_secret = env.get(ai_secret_name, "").strip()
        if ai_secret and ai_secret in internal_secrets:
            raise ValueError(f"{ai_secret_name} must be distinct from internal secrets")
    ai_ports = packaged_opt_in_deep_review_ports(env, profile=target.profile)

    previous_hmac_raw = env.get("CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS", "")
    previous_hmac_secrets = tuple(s.strip() for s in previous_hmac_raw.split(",") if s.strip())

    ports = live_signed_ports(env)
    if ports is None:
        raise ValueError("CASEPROOF_SUPABASE_PUBLISHABLE_KEY required for packaged signed ports")
    publisher, record = ports
    library = SignedSourceLibrary(
        storage=SignedOriginalsStorage(
            publishable_key, project_ref=target.project_ref, bucket=target.bucket
        )
    )
    return create_litigation_development_app(
        publishable_key=publishable_key,
        legal_corpus_for=legal_corpus_provider(env),
        reviewed_law_library=reviewed_law_library(env),
        regional_law=regional_from_env(env),
        rights_gate=SignedRightsGate(SignedRightsPolicyReader(publishable_key)),
        signed_originals=library,
        signed_brief_publisher=ComposedSignedBriefPublisher(
            library=library, publisher=publisher, publishable_key=publishable_key
        ),
        signed_review_record=record,
        signed_workbench_factory=lambda bearer: assemble_request_workbench(env, bearer),
        workspace_directory=workspace_dir,
        page_worker_secret=page_worker_secret,
        headless=SupabaseHeadlessMatterStore(publishable_key),
        trusted_ingest_key=None,
        write_authorizer=write_authorizer,
        receipt_hmac_secret=receipt_hmac_secret,
        previous_receipt_hmac_secrets=previous_hmac_secrets,
        ocr=ocr,
        trusted_proxy_cidrs=trusted_proxy_cidrs,
        require_https=True,
        proxy_shared_secret=proxy_shared_secret,
        previous_proxy_shared_secrets=previous_proxy_secrets,
        expose_dev_surfaces=False,
        **legal_discovery_research_ports(env),
        **ai_ports,
    )


def create_app() -> FastAPI:
    """ASGI factory entrypoint: uvicorn --factory apps.api.packaged_entry:create_app."""
    return create_packaged_app()
