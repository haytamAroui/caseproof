"""One strict project ref, and isolated mode that cannot drift on by accident."""
from __future__ import annotations

import pytest

from apps.api.supabase_project import (
    ISOLATED_FLAG,
    ISOLATED_REF_ENV,
    SHARED_DEV_REF,
    ProjectTarget,
    ProjectTargetError,
    resolve_project_target,
)

ISOLATED = "abcdefghij0123456789"


def test_the_default_is_unchanged():
    target = resolve_project_target({})
    assert target.ref == SHARED_DEV_REF
    assert target.isolated is False
    assert target.host == f"{SHARED_DEV_REF}.supabase.co"


def test_isolated_mode_requires_the_flag_and_a_different_ref():
    with pytest.raises(ProjectTargetError):
        resolve_project_target({ISOLATED_REF_ENV: ISOLATED})
    with pytest.raises(ProjectTargetError):
        resolve_project_target({ISOLATED_REF_ENV: SHARED_DEV_REF, ISOLATED_FLAG: "YES"})
    target = resolve_project_target({ISOLATED_REF_ENV: ISOLATED, ISOLATED_FLAG: "YES"})
    assert target.ref == ISOLATED and target.isolated is True


@pytest.mark.parametrize(
    "ref",
    ["short", "ABCDEFGHIJ0123456789", "abcdefghij012345678-", "abcdefghij01234567890"],
)
def test_a_malformed_ref_is_refused(ref):
    with pytest.raises(ProjectTargetError):
        resolve_project_target({ISOLATED_REF_ENV: ref, ISOLATED_FLAG: "YES"})


def test_the_host_is_derived_from_the_ref_only():
    target = resolve_project_target({ISOLATED_REF_ENV: ISOLATED, ISOLATED_FLAG: "YES"})
    assert target.host == f"{ISOLATED}.supabase.co"
    assert target.auth_issuer == f"https://{ISOLATED}.supabase.co/auth/v1"


def test_paths_must_agree_on_one_ref():
    target = ProjectTarget(SHARED_DEV_REF, isolated=False)
    assert target.require_ref(SHARED_DEV_REF) == SHARED_DEV_REF
    with pytest.raises(ProjectTargetError):
        target.require_ref(ISOLATED)
