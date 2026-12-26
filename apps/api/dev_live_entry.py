"""Explicit opt-in ONLY for the development signed-live smoke workflow."""
import os
from pathlib import Path

from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.eu_reviewed_composition import from_environ as reviewed_eu_library
from apps.api.legal_discovery_research_config import legal_discovery_research_ports
from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.signed_live_composition import legal_corpus_provider, signed_dev_app_ports
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from apps.api.supabase_headless_matter_store import SupabaseHeadlessMatterStore
from infrastructure.legal_sources.regional.signed_vlaamse import regional_from_env
from infrastructure.legal_sources.reviewed_access import from_environ as reviewed_law_library
from infrastructure.parsers.pdf_ocr import LocalPDFOCR

key = os.environ.get("CASEPROOF_DEV_PUBLISHABLE_KEY")
enforce_rights = (
    os.environ.get("ENFORCE_DOCUMENT_RIGHTS") == "true"
    or os.environ.get("CASEPROOF_RIGHTS_ENFORCE_DEV") == "YES"
)
if enforce_rights and not key:
    raise RuntimeError("Document rights enforcement requires signed Supabase identity")

_signed = signed_dev_app_ports(os.environ)
_originals = _signed.pop("signed_originals", None) or (
    SignedSourceLibrary(SignedOriginalsStorage(key), rights_shadow_enabled=True)
    if key and os.environ.get("CASEPROOF_RIGHTS_SHADOW_DEV") == "YES" else None
)
_previous_hmac_raw = os.environ.get("CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS", "")
_previous_hmac_secrets = tuple(s.strip() for s in _previous_hmac_raw.split(",") if s.strip())
app = create_litigation_development_app(
    publishable_key=key,
    reviewed_judgment_root=(Path(os.environ['CASEPROOF_SELECTED_JUDGMENT_ROOT'])
                           if os.environ.get('CASEPROOF_SELECTED_JUDGMENT_ROOT') else None),
    eu_reviewed_dossier=reviewed_eu_library(os.environ),
    legal_corpus_for=legal_corpus_provider(os.environ) if key else None,
    reviewed_law_library=reviewed_law_library(os.environ) if key else None,
    regional_law=regional_from_env(os.environ) if key else None,
    rights_gate=SignedRightsGate(SignedRightsPolicyReader(key))
    if key and enforce_rights else None,
    signed_originals=_originals,
    workspace_directory=(Path(__file__).resolve().parents[2] / "frontend/dist") if os.environ.get("CASEPROOF_WORKSPACE_ENABLED") == "YES" else None,
    page_worker_secret=os.environ.get("CASEPROOF_PAGE_WORKER_SECRET"),
    headless=SupabaseHeadlessMatterStore(key) if key else None,
    trusted_ingest_key=os.environ.get("CASEPROOF_DEV_AUTH_ADMIN_KEY"),
    receipt_hmac_secret=os.environ.get("CASEPROOF_RECEIPT_HMAC_SECRET"),
    previous_receipt_hmac_secrets=_previous_hmac_secrets,
    ocr=LocalPDFOCR() if os.environ.get("CASEPROOF_PHASE3_LIVE") == "YES" else None,
    **legal_discovery_research_ports(os.environ),
    **_signed,
)
