"""Regression tests for Step 6 — centralized Supabase project configuration."""
from __future__ import annotations

import hashlib
import http.client
import runpy
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.signed_supabase_matter_catalog import SignedMatterCatalog
from apps.api.signed_supabase_originals import (
    OriginalRef,
    PrivateStorageDenied,
    SignedOriginalsStorage,
)
from apps.api.signed_supabase_rpc import call_rpc
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from apps.api.supabase_config import (
    DEFAULT_DEV_ORIGINALS_BUCKET,
    DEFAULT_DEV_PROJECT_REF,
    ORIGINALS_BUCKET_ENV,
    PROFILE_ENV,
    PROJECT_REF_ENV,
    REQUIRE_EXPLICIT_ENV,
    development_target,
    originals_bucket,
    resolve_target,
    supabase_auth_issuer,
    supabase_host,
    supabase_project_ref,
    supabase_url,
)
from apps.api.workspace_auth import SupabaseWorkspaceAuth
from apps.api.workspace_reports import WorkspaceReports

ALT_REF = "abcdefghijklmnopqrst"
ALT_HOST = f"{ALT_REF}.supabase.co"
ALT_URL = f"https://{ALT_HOST}"
ALT_BUCKET = "caseproof-originals-pilot"
PUB_KEY = "sb_publishable_testing123"


def test_default_dev_fallback_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PROJECT_REF_ENV, raising=False)
    monkeypatch.delenv(ORIGINALS_BUCKET_ENV, raising=False)
    monkeypatch.delenv(REQUIRE_EXPLICIT_ENV, raising=False)

    assert supabase_project_ref() == DEFAULT_DEV_PROJECT_REF
    assert supabase_host() == f"{DEFAULT_DEV_PROJECT_REF}.supabase.co"
    assert supabase_url() == f"https://{DEFAULT_DEV_PROJECT_REF}.supabase.co"
    assert supabase_auth_issuer() == f"https://{DEFAULT_DEV_PROJECT_REF}.supabase.co/auth/v1"
    assert originals_bucket() == DEFAULT_DEV_ORIGINALS_BUCKET


def test_explicit_env_override_switches_host_url_issuer_and_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(PROFILE_ENV, "pilot")
    monkeypatch.setenv(PROJECT_REF_ENV, ALT_REF)
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, ALT_BUCKET)

    assert supabase_project_ref() == ALT_REF
    assert supabase_host() == ALT_HOST
    assert supabase_url() == ALT_URL
    assert supabase_auth_issuer() == f"{ALT_URL}/auth/v1"
    assert originals_bucket() == ALT_BUCKET


def test_require_explicit_mode_fails_closed_when_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(PROJECT_REF_ENV, raising=False)
    monkeypatch.delenv(ORIGINALS_BUCKET_ENV, raising=False)
    monkeypatch.setenv(REQUIRE_EXPLICIT_ENV, "YES")

    with pytest.raises(ValueError, match=PROJECT_REF_ENV):
        supabase_project_ref()
    with pytest.raises(ValueError, match=ORIGINALS_BUCKET_ENV):
        originals_bucket()

    monkeypatch.setenv(PROFILE_ENV, "pilot")
    monkeypatch.setenv(PROJECT_REF_ENV, ALT_REF)
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, ALT_BUCKET)
    assert supabase_project_ref() == ALT_REF
    assert originals_bucket() == ALT_BUCKET


@pytest.mark.parametrize(
    "bad_ref",
    [
        "",
        "azcomply",
        "ABCDEFGHIJKLMNOPQRST",
        f"https://{ALT_HOST}",
        f"{ALT_REF}/evil",
        f" {ALT_REF}",
        "a" * 19,
        "a" * 21,
    ],
)
def test_invalid_project_ref_fails_closed(
    monkeypatch: pytest.MonkeyPatch, bad_ref: str
) -> None:
    monkeypatch.setenv(PROJECT_REF_ENV, bad_ref)
    with pytest.raises(ValueError, match="20 lowercase alphanumerics"):
        supabase_project_ref()


@pytest.mark.parametrize("bad_bucket", ["", "ab", "UPPER", "bad/bucket", "-leading", "a" * 64])
def test_invalid_originals_bucket_fails_closed(
    monkeypatch: pytest.MonkeyPatch, bad_bucket: str
) -> None:
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, bad_bucket)
    with pytest.raises(ValueError, match="Originals bucket"):
        originals_bucket()


def test_dev_app_uses_configured_project_ref_and_still_refuses_non_loopback_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(PROFILE_ENV, "pilot")
    monkeypatch.setenv(PROJECT_REF_ENV, ALT_REF)
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, ALT_BUCKET)
    app = create_litigation_development_app(publishable_key=PUB_KEY)

    local = TestClient(app, client=("127.0.0.1", 50000))
    cfg = local.get("/caseproof-public-config.json")
    assert cfg.status_code == 200
    assert cfg.json() == {"projectUrl": ALT_URL, "publishableKey": PUB_KEY}
    assert f"connect-src 'self' {ALT_URL}" in cfg.headers["content-security-policy"]

    clearbrief = local.get("/dev/clearbrief")
    assert f"connect-src 'self' {ALT_URL}" in clearbrief.headers["content-security-policy"]

    remote = TestClient(app, client=("203.0.113.10", 50000))
    denied = remote.get("/caseproof-public-config.json")
    assert denied.status_code == 403
    assert denied.json() == {"error": "loopback_only"}


def test_runtime_adapters_route_to_configured_project_ref_and_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(PROFILE_ENV, "pilot")
    monkeypatch.setenv(PROJECT_REF_ENV, ALT_REF)
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, ALT_BUCKET)

    seen_hosts: list[str] = []
    seen_paths: list[str] = []

    class FakeResp:
        def __init__(self, status: int, body: bytes) -> None:
            self.status = status
            self._body = body

        def read(self, _n: int = -1) -> bytes:
            return self._body

    class FakeHTTPS:
        def __init__(self, host: str, timeout: float = 10.0) -> None:
            seen_hosts.append(host)
            self._resp = FakeResp(200, b"{}")

        def request(self, _method: str, path: str, body: object = None, headers: object = None) -> None:
            del body, headers
            seen_paths.append(path)
            if path.startswith("/rest/v1/caseproof_private_matters"):
                self._resp = FakeResp(200, b"[]")
            elif path.startswith("/rest/v1/caseproof_private_source_versions"):
                self._resp = FakeResp(404, b"[]")
            elif path.startswith("/rest/v1/rpc/caseproof_workspace_reports"):
                self._resp = FakeResp(
                    200,
                    f'{{"schema":"caseproof-workspace-reports-v2","case_id":"{case_id}","reports":[],"next_cursor":null}}'.encode(),
                )
            elif path.startswith("/rest/v1/rpc/caseproof_rights_current"):
                self._resp = FakeResp(200, b'{"policy_status":"missing"}')
            elif path.startswith("/auth/v1/logout"):
                self._resp = FakeResp(204, b"")
            elif path.startswith("/storage/v1/object/"):
                self._resp = FakeResp(200, b"hello")

        def getresponse(self) -> FakeResp:
            return self._resp

        def close(self) -> None:
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", FakeHTTPS)
    case_id = str(uuid4())
    uid = uuid4()
    payload = b"hello"
    ref = OriginalRef(
        org_id=uid,
        case_id=uid,
        document_id=uid,
        version_id=uid,
        sha256_hex=hashlib.sha256(payload).hexdigest(),
        content_type="text/plain",
    )

    storage = SignedOriginalsStorage(PUB_KEY)
    assert storage.get_verified(ref, "bearer-token") == payload
    assert any(p.startswith(f"/storage/v1/object/authenticated/{ALT_BUCKET}/") for p in seen_paths)

    assert call_rpc(publishable_key=PUB_KEY, bearer="bearer-token", name="caseproof_ping", args={}) == {}
    assert SignedMatterCatalog(PUB_KEY).list_matters("bearer-token") == []
    assert SignedRightsPolicyReader(PUB_KEY).read(
        bearer="bearer-token", case_id=case_id, document_id=case_id, version_id=case_id
    ) is None
    WorkspaceReports(PUB_KEY).read("bearer-token", case_id, None)
    SupabaseWorkspaceAuth(PUB_KEY).logout("bearer-token")

    library = SignedSourceLibrary(storage)
    with pytest.raises(PrivateStorageDenied):
        library.source(bearer="bearer-token", case_id=case_id, document_id=case_id, version_id=case_id)

    assert seen_hosts, "expected HTTPS calls"
    assert set(seen_hosts) == {ALT_HOST}


def test_no_hardcoded_dev_project_ref_in_python_runtime_or_scripts() -> None:
    """Enforce Step 6 permanently: only apps/api/supabase_config.py may hold DEFAULT_DEV_PROJECT_REF."""
    root = Path(__file__).resolve().parents[1]
    allowed = (root / "apps" / "api" / "supabase_config.py").resolve()
    offenders: list[str] = []
    for folder in ("apps", "application", "domains", "infrastructure", "packages", "scripts"):
        base = root / folder
        if not base.exists():
            continue
        for py_file in base.rglob("*.py"):
            if py_file.resolve() == allowed:
                continue
            if DEFAULT_DEV_PROJECT_REF in py_file.read_text(encoding="utf-8"):
                offenders.append(str(py_file.relative_to(root)))
    assert offenders == [], f"Hardcoded dev project ref found outside supabase_config.py: {offenders}"


@pytest.mark.parametrize("flag", ["yes", "Yes", " YES", "true", "1", "", "off"])
def test_no_implicit_downgrade(flag: str) -> None:
    with pytest.raises(ValueError, match=REQUIRE_EXPLICIT_ENV):
        resolve_target({REQUIRE_EXPLICIT_ENV: flag})


@pytest.mark.parametrize("profile", ["pilot", "staging", "disposable-test"])
def test_profile_requires_both_settings_even_with_no_flag(profile: str) -> None:
    env = {PROFILE_ENV: profile, REQUIRE_EXPLICIT_ENV: "NO"}
    for partial in ({}, {PROJECT_REF_ENV: ALT_REF}, {ORIGINALS_BUCKET_ENV: ALT_BUCKET}):
        with pytest.raises(ValueError, match="Missing required"):
            resolve_target({**env, **partial})
    full = {**env, PROJECT_REF_ENV: ALT_REF, ORIGINALS_BUCKET_ENV: ALT_BUCKET}
    assert resolve_target(full).host == ALT_HOST
    for key, dev in ((PROJECT_REF_ENV, DEFAULT_DEV_PROJECT_REF),
                     (ORIGINALS_BUCKET_ENV, DEFAULT_DEV_ORIGINALS_BUCKET)):
        with pytest.raises(ValueError):
            resolve_target({**full, key: dev})


@pytest.mark.parametrize("module", [
    "phase3_reset_fixture_passwords", "verify_dev_ephemeral_auth", "verify_m1_signed_private_reader",
    "verify_s2_006_live_auth", "workspace_docx_live", "workspace_f6_live",
])
def test_admin_scripts_reject_pilot_before_any_network(monkeypatch: pytest.MonkeyPatch, module: str) -> None:
    from unittest.mock import Mock

    transport = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr(http.client, "HTTPSConnection", transport)
    monkeypatch.setenv(PROFILE_ENV, "pilot")
    monkeypatch.setenv(PROJECT_REF_ENV, ALT_REF)
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, ALT_BUCKET)
    with pytest.raises(ValueError, match="Development-only"):
        runpy.run_module(f"scripts.{module}", run_name="__main__")
    transport.assert_not_called()


def test_no_io_on_mixed_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    transport = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr(http.client, "HTTPSConnection", transport)
    for name in (PROFILE_ENV, PROJECT_REF_ENV, ORIGINALS_BUCKET_ENV, REQUIRE_EXPLICIT_ENV):
        monkeypatch.delenv(name, raising=False)
    assert development_target().profile == "development"
    with pytest.raises(ValueError):
        call_rpc(publishable_key=PUB_KEY, bearer="signed", name="caseproof_ping", args={}, project_ref=ALT_REF)
    with pytest.raises(ValueError):
        SupabaseWorkspaceAuth(PUB_KEY, project_ref=ALT_REF)
    monkeypatch.setenv(PROJECT_REF_ENV, ALT_REF)
    with pytest.raises(ValueError):
        create_litigation_development_app(publishable_key=PUB_KEY)
    monkeypatch.setenv(PROFILE_ENV, "pilot")
    with pytest.raises(ValueError, match=ORIGINALS_BUCKET_ENV):
        call_rpc(publishable_key=PUB_KEY, bearer="signed", name="caseproof_ping", args={})
    monkeypatch.setenv(ORIGINALS_BUCKET_ENV, ALT_BUCKET)
    with pytest.raises(ValueError, match="Development-only"):
        create_litigation_development_app(publishable_key=PUB_KEY, trusted_ingest_key="sb_secret_synthetic")
    monkeypatch.setenv(PROFILE_ENV, "production")
    with pytest.raises(ValueError, match=PROFILE_ENV):
        supabase_host()
    transport.assert_not_called()
