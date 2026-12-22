"""Tests for Step 7 packaged ASGI entry, trusted-proxy TLS, log redaction, and container invariants."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.log_redaction import RedactingLogFilter, redact_log_text
from apps.api.packaged_entry import create_packaged_app
from apps.api.supabase_config import DEFAULT_DEV_ORIGINALS_BUCKET, DEFAULT_DEV_PROJECT_REF

ROOT = Path(__file__).resolve().parents[1]
PILOT_REF = "abcdefghijklmnopqrst"
PILOT_BUCKET = "caseproof-originals-pilot"
PUB_KEY = "sb_publishable_testing123"
HMAC_SECRET = "h" * 40
WORKER_SECRET = "p" * 40
PROXY_SECRET = "x" * 40
OCR_TOKEN = "o" * 40
WRITE_HMAC = "w" * 40


def _valid_env(tmp_path: Path) -> dict[str, str]:
    dist = tmp_path / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><html><body>CaseProof</body></html>", encoding="utf-8")
    return {
        "CASEPROOF_SUPABASE_PROFILE": "pilot",
        "CASEPROOF_SUPABASE_PROJECT_REF": PILOT_REF,
        "CASEPROOF_ORIGINALS_BUCKET": PILOT_BUCKET,
        "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": PUB_KEY,
        "ENFORCE_DOCUMENT_RIGHTS": "true",
        "CASEPROOF_RECEIPT_HMAC_SECRET": HMAC_SECRET,
        "CASEPROOF_PAGE_WORKER_SECRET": WORKER_SECRET,
        "CASEPROOF_PROXY_SHARED_SECRET": PROXY_SECRET,
        "CASEPROOF_TRUSTED_PROXY_CIDRS": "172.29.10.0/24",
        "CASEPROOF_REQUIRE_HTTPS": "YES",
        "CASEPROOF_OCR_MODE": "isolated-worker",
        "CASEPROOF_OCR_WORKER_URL": "http://ocr-worker:8001",
        "CASEPROOF_OCR_WORKER_TOKEN": OCR_TOKEN,
        "CASEPROOF_WRITE_AUTHORIZER_MODE": "isolated-service",
        "CASEPROOF_WRITE_AUTHORIZER_URL": "http://write-authorizer.internal:8002",
        "CASEPROOF_WRITE_AUTH_HMAC_SECRET": WRITE_HMAC,
        "CASEPROOF_LUNA_DEEP_REVIEW": "off",
        "CASEPROOF_WORKSPACE_DIR": str(dist),
    }


@pytest.mark.parametrize(
    "override,match",
    [
        ({"CASEPROOF_SUPABASE_PROFILE": "development"}, "Development target is pinned"),
        (
            {
                "CASEPROOF_SUPABASE_PROFILE": "development",
                "CASEPROOF_SUPABASE_PROJECT_REF": DEFAULT_DEV_PROJECT_REF,
                "CASEPROOF_ORIGINALS_BUCKET": DEFAULT_DEV_ORIGINALS_BUCKET,
            },
            "development profile",
        ),
        ({"CASEPROOF_SUPABASE_PROJECT_REF": DEFAULT_DEV_PROJECT_REF}, "Development settings"),
        ({"CASEPROOF_ORIGINALS_BUCKET": DEFAULT_DEV_ORIGINALS_BUCKET}, "Development settings"),
        ({"CASEPROOF_SUPABASE_PUBLISHABLE_KEY": "sb_secret_nope"}, "publishable key"),
        ({"CASEPROOF_WRITE_CAPABILITY": "a" * 64}, "CASEPROOF_WRITE_CAPABILITY"),
        ({"CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": "sb_secret_nope"}, "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY"),
        ({"SUPABASE_SERVICE_ROLE_KEY": "sb_secret_nope"}, "SUPABASE_SERVICE_ROLE_KEY"),
        ({"SUPABASE_SECRET_KEY": "sb_secret_nope"}, "SUPABASE_SECRET_KEY"),
        ({"CASEPROOF_WRITE_AUTH_HMAC_SECRET": HMAC_SECRET}, "must be distinct"),
        ({"CASEPROOF_WRITE_AUTH_HMAC_SECRET": "short"}, "CASEPROOF_WRITE_AUTH_HMAC_SECRET"),
        ({"CASEPROOF_WRITE_AUTHORIZER_MODE": "direct"}, "isolated-service or disabled"),
        ({"CASEPROOF_WRITE_AUTHORIZER_URL": ""}, "CASEPROOF_WRITE_AUTHORIZER_URL"),
        ({"CASEPROOF_WRITE_AUTHORIZER_URL": "https://example.com"}, "internal host"),
        ({"CASEPROOF_DEV_AUTH_ADMIN_KEY": "sb_secret_admin"}, "CASEPROOF_DEV_AUTH_ADMIN_KEY"),
        ({"CASEPROOF_DEV_PUBLISHABLE_KEY": PUB_KEY}, "CASEPROOF_DEV_PUBLISHABLE_KEY"),
        ({"CASEPROOF_LUNA_NATIVE_CONSENT_DEV": "YES"}, "CASEPROOF_LUNA_NATIVE_CONSENT_DEV"),
        ({"CASEPROOF_PHASE3_LIVE": "YES"}, "CASEPROOF_PHASE3_LIVE"),
        ({"CASEPROOF_LUNA_DEEP_REVIEW": "signed-local-v1"}, "AI deep review"),
        ({"ENFORCE_DOCUMENT_RIGHTS": "false"}, "ENFORCE_DOCUMENT_RIGHTS"),
        ({"CASEPROOF_RECEIPT_HMAC_SECRET": "short"}, "CASEPROOF_RECEIPT_HMAC_SECRET"),
        ({"CASEPROOF_PAGE_WORKER_SECRET": "short"}, "CASEPROOF_PAGE_WORKER_SECRET"),
        ({"CASEPROOF_PROXY_SHARED_SECRET": "short"}, "CASEPROOF_PROXY_SHARED_SECRET"),
        ({"CASEPROOF_TRUSTED_PROXY_CIDRS": ""}, "CASEPROOF_TRUSTED_PROXY_CIDRS"),
        ({"CASEPROOF_REQUIRE_HTTPS": "NO"}, "CASEPROOF_REQUIRE_HTTPS"),
        ({"CASEPROOF_OCR_MODE": "local"}, "isolated-worker or disabled"),
        ({"CASEPROOF_OCR_MODE": "in-process"}, "isolated-worker or disabled"),
        ({"CASEPROOF_OCR_WORKER_URL": "https://example.com"}, "internal host"),
    ],
)
def test_packaged_entry_fails_closed_on_unsafe_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: dict[str, str], match: str
) -> None:
    env = _valid_env(tmp_path) | override
    for key in (
        "CASEPROOF_SUPABASE_PROFILE",
        "CASEPROOF_SUPABASE_PROJECT_REF",
        "CASEPROOF_ORIGINALS_BUCKET",
    ):
        monkeypatch.setenv(key, env[key])
    with pytest.raises(ValueError, match=match):
        create_packaged_app(env)


def test_packaged_entry_requires_built_workspace_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _valid_env(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    env["CASEPROOF_WORKSPACE_DIR"] = str(empty)
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "pilot")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROJECT_REF", PILOT_REF)
    monkeypatch.setenv("CASEPROOF_ORIGINALS_BUCKET", PILOT_BUCKET)
    with pytest.raises(ValueError, match="index.html"):
        create_packaged_app(env)


def test_packaged_app_enforces_proxy_secret_https_hsts_and_hides_dev_surfaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _valid_env(tmp_path)
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "pilot")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROJECT_REF", PILOT_REF)
    monkeypatch.setenv("CASEPROOF_ORIGINALS_BUCKET", PILOT_BUCKET)
    app = create_packaged_app(env)

    paths = app.openapi()["paths"]
    assert not any(path == "/dev" or path.startswith("/dev/") for path in paths)
    assert "/v2/workspace/session" in paths
    assert "/v2/matters/{case_id}/briefs/{brief_version_id}/legal-references" in paths
    assert "/v2/matters/{case_id}/briefs/{brief_id}/dossier/export" in paths

    untrusted = TestClient(app, client=("203.0.113.5", 50000))
    assert untrusted.get("/workspace").status_code == 403
    assert untrusted.get("/workspace").json() == {"error": "proxy_required"}
    assert untrusted.get("/healthz").status_code == 403

    loopback = TestClient(app, client=("127.0.0.1", 50000))
    assert loopback.get("/healthz").status_code == 200
    assert loopback.get("/healthz").json() == {"status": "ok"}
    assert loopback.get("/workspace").json() == {"error": "proxy_required"}

    proxy = TestClient(app, client=("172.29.10.2", 50000), base_url="http://caseproof.internal")
    assert proxy.get("/workspace").status_code == 403
    assert proxy.get("/workspace").json() == {"error": "proxy_auth_required"}

    no_https = proxy.get("/workspace", headers={"x-caseproof-proxy-secret": PROXY_SECRET})
    assert no_https.status_code == 403
    assert no_https.json() == {"error": "https_required"}

    https_headers = {
        "x-caseproof-proxy-secret": PROXY_SECRET,
        "x-forwarded-proto": "https",
    }
    ok = proxy.get("/workspace", headers=https_headers)
    assert ok.status_code == 200
    assert "strict-transport-security" in ok.headers
    assert ok.headers["cache-control"] == "no-store"
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert ok.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in ok.headers["content-security-policy"]

    # Legacy dev routes are completely absent in packaged mode.
    assert proxy.get("/dev/clearbrief", headers=https_headers).status_code == 404
    assert proxy.get("/caseproof-public-config.json", headers=https_headers).status_code == 404
    assert proxy.get("/index.html", headers=https_headers).status_code == 404
    for path in ("/dev/live/matters", "/dev/signed/matters/sample/documents",
                 "/dev/signed/matters/sample/facts"):
        for method in ("GET", "POST"):
            assert proxy.request(method, path, headers=https_headers).status_code == 404

    # Cross-origin browser writes are rejected; matching https origin passes origin_guard.
    cross = proxy.post(
        "/v2/workspace/session",
        json={"email": "a@example.test", "password": "secret"},
        headers={**https_headers, "origin": "https://evil.example"},
    )
    assert cross.status_code == 403


def test_default_dev_app_remains_loopback_only() -> None:
    app = create_litigation_development_app()
    assert TestClient(app, client=("127.0.0.1", 50000)).get("/healthz").status_code == 200
    paths = app.openapi()["paths"]
    assert "/dev/live/matters" in paths
    assert "/dev/signed/matters/{case_id}/documents" in paths
    assert "/dev/signed/matters/{case_id}/facts" in paths
    denied = TestClient(app, client=("203.0.113.10", 50000)).get("/healthz")
    assert denied.status_code == 403
    assert denied.json() == {"error": "loopback_only"}


def test_log_redaction_scrubs_secrets_queries_and_emails() -> None:
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature123 "
        "apikey=sb_publishable_abc123456 password=hunter2 secret=topsecret "
        "x-caseproof-proxy-secret: myproxysecret123 x-caseproof-ocr-token=myocrtoken123 "
        "postgres://admin:superpass@db.internal:5432/app "
        "/v2/workspace/session?token=secretquery user=lawyer@firm.be"
    )
    redacted = redact_log_text(raw)
    for leaked in (
        "eyJhbGciOiJIUzI1NiJ9",
        "sb_publishable_abc123456",
        "hunter2",
        "topsecret",
        "myproxysecret123",
        "myocrtoken123",
        "superpass",
        "secretquery",
        "lawyer@firm.be",
    ):
        assert leaked not in redacted

    filt = RedactingLogFilter()
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="login %s token=%s",
        args=("lawyer@firm.be", "sb_secret_xyz987654"),
        exc_info=None,
    )
    assert filt.filter(record) is True
    assert record.args == ()
    assert "lawyer@firm.be" not in str(record.msg)
    assert "sb_secret_xyz987654" not in str(record.msg)


def test_container_and_proxy_hardening_invariants() -> None:
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "!tests/test_ocr_docker_egress.py" in dockerignore

    api_df = (ROOT / "docker/api.Dockerfile").read_text(encoding="utf-8")
    assert "tesseract-ocr" not in api_df
    assert "poppler-utils" not in api_df
    assert "USER 10001:10001" in api_df
    assert "--no-access-log" in api_df
    assert "--no-server-header" in api_df

    worker_df = (ROOT / "docker/ocr-worker-service.Dockerfile").read_text(encoding="utf-8")
    assert "tesseract-ocr-nld" in worker_df
    assert "tesseract-ocr-fra" in worker_df
    assert "USER 10002:10002" in worker_df
    assert "--no-access-log" in worker_df

    nginx_conf = (ROOT / "docker/nginx/nginx.conf").read_text(encoding="utf-8")
    assert "server_tokens off;" in nginx_conf
    for forbidden in ("$request_uri", "$http_authorization", "$http_cookie", "$request_body", "$remote_addr", "$http_x_forwarded_for"):
        assert forbidden not in nginx_conf

    nginx_tpl = (ROOT / "docker/nginx/caseproof.conf.template").read_text(encoding="utf-8")
    assert "TLSv1.2 TLSv1.3" in nginx_tpl
    assert "Strict-Transport-Security" in nginx_tpl
    assert "X-CaseProof-Proxy-Secret" in nginx_tpl
    assert 'return 403 \'{"error":"https_required"}\'' in nginx_tpl

    proxy_df = (ROOT / "docker/proxy.Dockerfile").read_text(encoding="utf-8")
    assert "15-mkdir-nginx-conf.sh" in proxy_df
    assert "USER 101" in proxy_df

    compose = (ROOT / "docker/docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "internal: true" in compose
    assert "write-internal" in compose
    assert "read_only: true" in compose
    assert "no-new-privileges:true" in compose
    assert "docker.sock" not in compose
    proxy_section = compose.split("  proxy:", 1)[1].split("\nnetworks:\n", 1)[0]
    assert "healthcheck:" in proxy_section
    api_section = compose.split("  api:", 1)[1].split("  proxy:", 1)[0]
    assert "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY" not in api_section
    assert "SUPABASE_SERVICE_ROLE_KEY" not in api_section
    assert "write-authorizer:" in compose
    wa_section = compose.split("  write-authorizer:", 1)[1].split("  api:", 1)[0]
    assert "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY" in wa_section
    assert "write-authorizer.internal" in wa_section
    assert "172.29.30.10" in wa_section
    assert "ocr-internal" not in wa_section
    assert "app-internal" not in wa_section

    wa_df = (ROOT / "docker/write-authorizer.Dockerfile").read_text(encoding="utf-8")
    assert "tesseract-ocr" not in wa_df
    assert "poppler-utils" not in wa_df
    assert "USER 10003:10003" in wa_df
    assert "--no-access-log" in wa_df
    assert "--no-server-header" in wa_df
