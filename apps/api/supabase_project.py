"""One strict Supabase project target for every signed path.

The default is unchanged: the shared CaseProof dev project. An isolated test project is
opt-in, explicit, and refused unless it is asked for by name AND by flag, so nothing can
drift onto another project by accident.

Guards kept deliberately narrow:
- the ref must be exactly 20 lowercase alphanumerics, the shape Supabase issues;
- isolated mode refuses the shared dev ref outright;
- isolated mode requires an explicit acknowledgement flag, so it can never be switched on
  by a stray environment;
- the host is derived from the ref only. No arbitrary host, no relaxed TLS, no proxy.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

SHARED_DEV_REF = "ldwmocpxwskvhoojndrd"
PROJECT_REF = re.compile(r"^[a-z0-9]{20}$")
ISOLATED_FLAG = "CASEPROOF_ISOLATED_TESTS"
ISOLATED_REF_ENV = "CASEPROOF_ISOLATED_PROJECT_REF"


class ProjectTargetError(RuntimeError):
    """A project target that the guards refuse."""


@dataclass(frozen=True, slots=True)
class ProjectTarget:
    ref: str
    isolated: bool

    @property
    def host(self) -> str:
        return f"{self.ref}.supabase.co"

    @property
    def auth_issuer(self) -> str:
        return f"https://{self.host}/auth/v1"

    def require_ref(self, other: str) -> str:
        """Every path must agree on one ref; a mismatch is a configuration fault."""
        if other != self.ref:
            raise ProjectTargetError("signed paths disagree on the Supabase project ref")
        return self.ref


def resolve_project_target(env: Mapping[str, str] | None = None) -> ProjectTarget:
    values = os.environ if env is None else env
    requested = (values.get(ISOLATED_REF_ENV) or "").strip()
    if not requested:
        return ProjectTarget(SHARED_DEV_REF, isolated=False)
    if (values.get(ISOLATED_FLAG) or "").strip() != "YES":
        raise ProjectTargetError(
            f"an isolated project requires {ISOLATED_FLAG}=YES as well as the ref"
        )
    if not PROJECT_REF.fullmatch(requested):
        raise ProjectTargetError("project ref must be 20 lowercase alphanumerics")
    if requested == SHARED_DEV_REF:
        raise ProjectTargetError("isolated mode refuses the shared dev project")
    return ProjectTarget(requested, isolated=True)


def current_target() -> ProjectTarget:
    """Resolved once per process, so every module in that process agrees."""
    return _TARGET


_TARGET = resolve_project_target()
