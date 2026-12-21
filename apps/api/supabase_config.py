"""Single validated runtime configuration source for the Supabase project target.

Centralizes Supabase project reference, host, HTTPS base URL, Auth issuer, and
originals Storage bucket so no runtime module or operational script hardcodes
a deployment project identifier.

Environment variables:
- CASEPROOF_SUPABASE_PROJECT_REF: 20-character lowercase alphanumeric Supabase
  project reference (same strict shape as supabase_auth_verifier.PROJECT_REF).
- CASEPROOF_ORIGINALS_BUCKET: Storage bucket name for immutable originals
  (lowercase alphanumeric and hyphens, 3-63 chars).
- CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF: set to "YES" in non-dev/pilot boots
  to fail closed when CASEPROOF_SUPABASE_PROJECT_REF (or bucket) is omitted.

When CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF is not "YES" and the variable is
absent, development fallback values preserve backward compatibility for local
development and existing dev workflows. Setting an explicit but malformed value
ALWAYS fails closed with ValueError.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping

PROJECT_REF_ENV = "CASEPROOF_SUPABASE_PROJECT_REF"
ORIGINALS_BUCKET_ENV = "CASEPROOF_ORIGINALS_BUCKET"
REQUIRE_EXPLICIT_ENV = "CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF"

DEFAULT_DEV_PROJECT_REF = "ldwmocpxwskvhoojndrd"
DEFAULT_DEV_ORIGINALS_BUCKET = "caseproof-originals-dev"

_PROJECT_REF_RE = re.compile(r"^[a-z0-9]{20}$")
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")

__all__ = [
    "DEFAULT_DEV_ORIGINALS_BUCKET",
    "DEFAULT_DEV_PROJECT_REF",
    "ORIGINALS_BUCKET_ENV",
    "PROJECT_REF_ENV",
    "REQUIRE_EXPLICIT_ENV",
    "originals_bucket",
    "supabase_auth_issuer",
    "supabase_host",
    "supabase_project_ref",
    "supabase_url",
    "validate_originals_bucket",
    "validate_project_ref",
]


def validate_project_ref(value: str) -> str:
    """Validate a strict 20-char lowercase alphanumeric Supabase project ref."""
    if not isinstance(value, str) or not _PROJECT_REF_RE.fullmatch(value):
        raise ValueError(
            "Supabase project reference must be exactly 20 lowercase alphanumerics"
        )
    return value


def validate_originals_bucket(value: str) -> str:
    """Validate a private Storage bucket identifier (3-63 lowercase alphanumerics/hyphens)."""
    if not isinstance(value, str) or not _BUCKET_RE.fullmatch(value):
        raise ValueError(
            "Originals bucket must be 3-63 lowercase alphanumerics or hyphens"
        )
    return value


def _explicit_required(env: Mapping[str, str], require_explicit: bool) -> bool:
    return require_explicit or env.get(REQUIRE_EXPLICIT_ENV) == "YES"


def supabase_project_ref(
    environ: Mapping[str, str] | None = None,
    *,
    require_explicit: bool = False,
) -> str:
    """Resolve the active Supabase project reference from environment config."""
    env = os.environ if environ is None else environ
    if PROJECT_REF_ENV in env:
        return validate_project_ref(env[PROJECT_REF_ENV])
    if _explicit_required(env, require_explicit):
        raise ValueError(f"{PROJECT_REF_ENV} is required")
    return DEFAULT_DEV_PROJECT_REF


def supabase_host(
    project_ref: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    require_explicit: bool = False,
) -> str:
    """Return `<project_ref>.supabase.co` for the validated active project ref."""
    ref = (
        validate_project_ref(project_ref)
        if project_ref is not None
        else supabase_project_ref(environ, require_explicit=require_explicit)
    )
    return f"{ref}.supabase.co"


def supabase_url(
    project_ref: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    require_explicit: bool = False,
) -> str:
    """Return `https://<project_ref>.supabase.co`."""
    return "https://" + supabase_host(
        project_ref, environ=environ, require_explicit=require_explicit
    )


def supabase_auth_issuer(
    project_ref: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    require_explicit: bool = False,
) -> str:
    """Return `https://<project_ref>.supabase.co/auth/v1`."""
    return supabase_url(
        project_ref, environ=environ, require_explicit=require_explicit
    ) + "/auth/v1"


def originals_bucket(
    environ: Mapping[str, str] | None = None,
    *,
    require_explicit: bool = False,
) -> str:
    """Resolve the private Storage bucket name for immutable originals."""
    env = os.environ if environ is None else environ
    if ORIGINALS_BUCKET_ENV in env:
        return validate_originals_bucket(env[ORIGINALS_BUCKET_ENV])
    if _explicit_required(env, require_explicit):
        raise ValueError(f"{ORIGINALS_BUCKET_ENV} is required")
    return DEFAULT_DEV_ORIGINALS_BUCKET
