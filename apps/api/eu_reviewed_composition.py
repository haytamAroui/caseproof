"""Explicit DEV-only mounting of the reviewed EUR-Lex operator store."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from apps.api.eu_dossier_routes import EUReviewedDossierService
from apps.api.supabase_config import resolve_target
from infrastructure.legal_sources.eu_reviewed_access import EULibraryUnavailable, ReviewedEULibrary

PREFIX = "CASEPROOF_REVIEWED_EU_"


def enabled(environ: Mapping[str, str]) -> bool:
    return any(key.startswith(PREFIX) for key in environ)


def from_environ(environ: Mapping[str, str]) -> EUReviewedDossierService | None:
    if not enabled(environ):
        return None
    if (
        environ.get(PREFIX + "ENABLED") != "YES"
        or environ.get("CASEPROOF_SUPABASE_PROFILE") != "development"
        or resolve_target(environ).profile != "development"
        or not environ.get("CASEPROOF_DEV_PUBLISHABLE_KEY")
        or not (
            environ.get("ENFORCE_DOCUMENT_RIGHTS") == "true"
            or environ.get("CASEPROOF_RIGHTS_ENFORCE_DEV") == "YES"
        )
    ):
        raise EULibraryUnavailable("reviewed EU inspection requires explicit signed DEV rights")
    try:
        root = Path(environ[PREFIX + "ROOT"])
        active = Path(environ[PREFIX + "POLICY_PIN_FILE"])
        key = environ[PREFIX + "POLICY_PUBLIC_KEY"]
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise EULibraryUnavailable("invalid EU review key")
        library = ReviewedEULibrary(root, active, Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)))
        library.validate_startup(datetime.now(UTC))
        return EUReviewedDossierService(library.operator_for, library.check, library.prepare)
    except (OSError, KeyError, ValueError) as exc:
        raise EULibraryUnavailable("reviewed EU configuration unavailable") from exc
