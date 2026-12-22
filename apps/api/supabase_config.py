"""Resolve the entire Supabase target before returning any routing information.

Local development is pinned. Disposable tests and pilots require an explicit
project and bucket. This configuration does not authorize pilot deployment.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

PROFILE_ENV = "CASEPROOF_SUPABASE_PROFILE"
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
    "PROFILE_ENV",
    "PROJECT_REF_ENV",
    "SupabaseTarget",
    "development_target",
    "resolve_target",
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


@dataclass(frozen=True)
class SupabaseTarget:
    profile: str
    project_ref: str
    bucket: str

    @property
    def host(self) -> str:
        return self.project_ref + ".supabase.co"


def resolve_target(
    environ: Mapping[str, str] | None = None, *, require_explicit: bool = False,
) -> SupabaseTarget:
    env = dict(os.environ if environ is None else environ)
    profile = env.get(PROFILE_ENV, "development")
    if profile not in ("development", "disposable-test", "staging", "pilot"):
        raise ValueError(f"Invalid {PROFILE_ENV}")
    flag = env.get(REQUIRE_EXPLICIT_ENV, "NO")
    if flag not in ("YES", "NO"):
        raise ValueError(f"{REQUIRE_EXPLICIT_ENV} must be YES or NO")
    required = require_explicit or flag == "YES" or profile != "development"
    if required:
        missing = [k for k in (PROJECT_REF_ENV, ORIGINALS_BUCKET_ENV) if k not in env]
        if missing:
            raise ValueError("Missing required settings: " + ", ".join(missing))
    ref = validate_project_ref(env.get(PROJECT_REF_ENV, DEFAULT_DEV_PROJECT_REF))
    bucket = validate_originals_bucket(env.get(ORIGINALS_BUCKET_ENV, DEFAULT_DEV_ORIGINALS_BUCKET))
    if profile == "development":
        if ref != DEFAULT_DEV_PROJECT_REF or bucket != DEFAULT_DEV_ORIGINALS_BUCKET:
            raise ValueError("Development target is pinned")
    elif ref == DEFAULT_DEV_PROJECT_REF or bucket == DEFAULT_DEV_ORIGINALS_BUCKET:
        raise ValueError("Development settings are forbidden outside development")
    return SupabaseTarget(profile, ref, bucket)


def development_target() -> SupabaseTarget:
    """Fixture operators must never follow deployment routing overrides."""
    target = resolve_target()
    if target.profile != "development":
        raise ValueError("Development-only operation")
    return target


def supabase_project_ref(
    environ: Mapping[str, str] | None = None,
    *,
    require_explicit: bool = False,
) -> str:
    return resolve_target(environ, require_explicit=require_explicit).project_ref


def supabase_host(
    project_ref: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    require_explicit: bool = False,
) -> str:
    """Return `<project_ref>.supabase.co` for the validated active project ref."""
    target = resolve_target(environ, require_explicit=require_explicit)
    if project_ref is not None and validate_project_ref(project_ref) != target.project_ref:
        raise ValueError("Project override conflicts with configured target")
    return target.host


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
    return resolve_target(environ, require_explicit=require_explicit).bucket
