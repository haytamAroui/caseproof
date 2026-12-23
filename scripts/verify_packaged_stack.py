"""Real Docker Compose acceptance test for the packaged Step 7 stack.

Exercises TLS termination, HTTP downgrade denial, hidden dev routes, absence of
OCR binaries in the API container, kernel-enforced egress denial and live OCR
in the isolated worker container, and zero secret/body leakage in logs.

Synthetic fixtures only. Does NOT approve SEC-01..16 or client uploads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker" / "docker-compose.prod.yml"


def _run(args: list[str], *, env: dict[str, str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout, check=False)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _generate_self_signed_cert(cert_path: Path, key_path: Path) -> None:
    cmd = [
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(key_path),
        "-out", str(cert_path),
        "-days", "1",
        "-subj", "/CN=localhost",
        "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"openssl failed: {res.stderr[:200]}")
    os.chmod(cert_path, 0o644)
    os.chmod(key_path, 0o644)


def _https_request(
    port: int,
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    ca_path: Path,
) -> tuple[int, dict[str, str], bytes]:
    ctx = ssl.create_default_context(cafile=str(ca_path))
    req = urllib.request.Request(
        f"https://127.0.0.1:{port}{path}",
        data=body,
        headers=headers or {},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _http_no_redirect(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="GET")
    try:
        with opener.open(req, timeout=10) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


def verify_browser(origin: str) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        try:
            # TLS trust is checked separately using the ephemeral certificate.
            page = browser.new_page(ignore_https_errors=True, locale="en-US")
            page.goto(origin + "/workspace/")
            page.get_by_label("Email address").wait_for(timeout=15000)
            page.get_by_role("button", name="Sign in", exact=True).wait_for()
            # Deliberately malformed input exercises the real origin guard and
            # session validation without contacting any hosted Auth endpoint.
            status = page.evaluate("""async () => (await fetch('/v2/workspace/session', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'
            })).status""")
            assert status == 422, f"Unexpected session validation status {status}"
        finally:
            browser.close()


def verify_stack() -> dict[str, object]:
    if not shutil.which("docker") or not shutil.which("openssl"):
        raise RuntimeError("docker and openssl are required")
    https_port = _find_free_port()
    http_port = _find_free_port()
    while http_port == https_port:
        http_port = _find_free_port()

    project_name = f"caseproof-step7-ci-{secrets.token_hex(4)}"
    proxy_secret = secrets.token_urlsafe(32)
    ocr_token = secrets.token_urlsafe(32)
    hmac_secret = secrets.token_urlsafe(32)
    worker_secret = secrets.token_urlsafe(32)
    write_hmac = secrets.token_urlsafe(32)
    synthetic_service_key = "sb_secret_ci_synthetic_" + secrets.token_hex(16)

    with tempfile.TemporaryDirectory(prefix="caseproof-step7-tls-") as tmp:
        cert_path = Path(tmp) / "tls.crt"
        key_path = Path(tmp) / "tls.key"
        _generate_self_signed_cert(cert_path, key_path)

        env = dict(os.environ) | {
            "CASEPROOF_SUPABASE_PROFILE": "disposable-test",
            "CASEPROOF_SUPABASE_PROJECT_REF": "abcdefghijklmnopqrst",
            "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-ci",
            "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": "sb_publishable_ci_synthetic_key_only",
            "CASEPROOF_RECEIPT_HMAC_SECRET": hmac_secret,
            "CASEPROOF_PAGE_WORKER_SECRET": worker_secret,
            "CASEPROOF_PROXY_SHARED_SECRET": proxy_secret,
            "CASEPROOF_OCR_WORKER_TOKEN": ocr_token,
            "CASEPROOF_WRITE_AUTH_HMAC_SECRET": write_hmac,
            "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": synthetic_service_key,
            "CASEPROOF_TLS_CERT_PATH": str(cert_path),
            "CASEPROOF_TLS_KEY_PATH": str(key_path),
            "CASEPROOF_HTTPS_ORIGIN": f"https://127.0.0.1:{https_port}",
            "CASEPROOF_HTTPS_BIND": f"127.0.0.1:{https_port}",
            "CASEPROOF_HTTP_BIND": f"127.0.0.1:{http_port}",
        }
        compose_base = ["docker", "compose", "-p", project_name, "-f", str(COMPOSE_FILE)]
        try:
            up = _run([*compose_base, "up", "--build", "-d", "--wait"], env=env, timeout=480)
            if up.returncode != 0:
                logs = _run([*compose_base, "logs", "--no-color"], env=env, timeout=30)
                raise RuntimeError(
                    f"docker compose up failed (rc={up.returncode}): {up.stderr[-800:]}\n{logs.stdout[-1500:]}"
                )

            # 1. HTTPS TLS handshake + /healthz + /workspace headers
            deadline = time.monotonic() + 30
            status = 0
            body = b""
            while time.monotonic() < deadline:
                try:
                    status, _, body = _https_request(https_port, "/healthz", ca_path=cert_path)
                    if status == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            assert status == 200 and json.loads(body) == {"status": "ok"}, (
                f"/healthz unexpected response: status={status} body={body[:300]!r}"
            )

            ws_status, ws_headers, ws_body = _https_request(https_port, "/workspace", ca_path=cert_path)
            assert ws_status == 200, f"/workspace returned {ws_status}"
            assert "strict-transport-security" in ws_headers
            assert ws_headers.get("x-content-type-options") == "nosniff"
            assert ws_headers.get("referrer-policy") == "no-referrer"
            assert "frame-ancestors 'none'" in ws_headers.get("content-security-policy", "")
            assert b"<!doctype html>" in ws_body.lower()

            # 2. HTTP downgrade denial
            http_api_status, _, http_api_body = _http_no_redirect(http_port, "/v2/workspace/session")
            assert http_api_status == 403 and json.loads(http_api_body) == {"error": "https_required"}
            destination = "/workspace/?language=nl&mode=review"
            http_ws_status, http_ws_headers, _ = _http_no_redirect(http_port, destination)
            assert http_ws_status == 301
            assert http_ws_headers.get("location") == env["CASEPROOF_HTTPS_ORIGIN"] + destination
            assert _https_request(https_port, destination, ca_path=cert_path)[0] == 200

            verify_browser(env["CASEPROOF_HTTPS_ORIGIN"])

            # 3. Legacy dev routes hidden
            for hidden in ("/dev/clearbrief", "/caseproof-public-config.json", "/index.html"):
                st, _, _ = _https_request(https_port, hidden, ca_path=cert_path)
                assert st == 404, f"{hidden} returned {st} instead of 404"

            for path in ("/dev/live/matters", "/dev/signed/matters/sample/documents",
                         "/dev/signed/matters/sample/facts"):
                for verb in ("GET", "POST"):
                    assert _https_request(https_port, path, method=verb, ca_path=cert_path)[0] == 404

            # 4. API container has zero OCR binaries, no docker socket, and zero service-role credentials
            api_check = _run(
                [
                    *compose_base, "exec", "-T", "api", "python", "-c",
                    (
                        "import os, shutil; "
                        "assert shutil.which('tesseract') is None, 'tesseract present'; "
                        "assert shutil.which('pdftoppm') is None, 'pdftoppm present'; "
                        "assert not os.path.exists('/var/run/docker.sock'), 'docker.sock mounted'; "
                        "assert 'CASEPROOF_WRITE_SUPABASE_SERVICE_KEY' not in os.environ, 'service key leaked'; "
                        "assert 'SUPABASE_SERVICE_ROLE_KEY' not in os.environ, 'service role leaked'; "
                        "assert not any(v.startswith('sb_secret_') for v in os.environ.values()), 'sb_secret leaked'; "
                        "print('API_SURFACE_CLEAN')"
                    ),
                ],
                env=env,
                timeout=30,
            )
            assert api_check.returncode == 0 and "API_SURFACE_CLEAN" in api_check.stdout, api_check.stderr

            # 4b. Write authorizer health, isolation, unsigned denial, allowlist, replay rejection, and audit chain
            wa_probe_script = "\n".join([
                "import json, os, socket, urllib.error, urllib.request",
                "from apps.write_authorizer.signing import sign_write_request",
                "base = os.environ['CASEPROOF_WRITE_AUTHORIZER_URL']",
                "secret = os.environ['CASEPROOF_WRITE_AUTH_HMAC_SECRET']",
                "assert socket.gethostbyname('write-authorizer.internal') == '172.29.30.10'",
                "h = json.loads(urllib.request.urlopen(base + '/healthz', timeout=5).read())",
                "assert h['status'] == 'ok' and h['ai_enabled'] is False",
                "assert h['allowed_rpcs'] == ['caseproof_dossier_draft_activate', 'caseproof_dossier_export_release', 'caseproof_reviewed_edition_commit']",
                "def call(path, body, headers):",
                "    req = urllib.request.Request(base + path, data=body, headers=headers, method='POST')",
                "    try:",
                "        return urllib.request.urlopen(req, timeout=5).status",
                "    except urllib.error.HTTPError as e:",
                "        return e.code",
                "assert call('/v1/writes/draft-activate', b'{}', {'Content-Type': 'application/json'}) == 401",
                "assert call('/v1/writes/caseproof_dev_fixture_cleanup', b'{}', {'Content-Type': 'application/json'}) == 404",
                "payload = json.dumps({'case_id': '11111111-1111-4111-8111-111111111111', 'request_id': '22222222-2222-4222-8222-222222222222', 'command_sha256': '1'*64, 'original_sha256': '2'*64, 'byte_length': 10}).encode()",
                "signed = sign_write_request(secret=secret, method='POST', path='/v1/writes/draft-activate', body=payload, user_bearer='invalid-bearer')",
                "signed['Content-Type'] = 'application/json'",
                "assert call('/v1/writes/draft-activate', payload, signed) == 401",
                "assert call('/v1/writes/draft-activate', payload, signed) == 409",
                "print('WRITE_AUTH_PROBE_OK')",
            ])
            wa_probe = _run(
                [*compose_base, "exec", "-T", "api", "python", "-c", wa_probe_script],
                env=env,
                timeout=30,
            )
            assert wa_probe.returncode == 0 and "WRITE_AUTH_PROBE_OK" in wa_probe.stdout, (
                wa_probe.stdout + wa_probe.stderr
            )

            # Confirm proxy cannot resolve or reach write-authorizer.internal.
            proxy_isolation = _run(
                [
                    *compose_base, "exec", "-T", "proxy", "sh", "-ec",
                    "if nc -z -w 2 write-authorizer.internal 8002 2>/dev/null; then exit 1; else echo PROXY_WA_ISOLATED; fi",
                ],
                env=env,
                timeout=30,
            )
            assert proxy_isolation.returncode == 0 and "PROXY_WA_ISOLATED" in proxy_isolation.stdout, (
                proxy_isolation.stdout + proxy_isolation.stderr
            )

            # 5. OCR worker has zero default route, outbound TCP denied, unauth 403, and real OCR works from API container
            egress_script = "\n".join([
                "import errno, json, socket, urllib.request",
                "from apps.ocr_worker.server import assert_no_default_route",
                "assert_no_default_route()",
                "h = json.loads(urllib.request.urlopen('http://127.0.0.1:8001/healthz', timeout=3).read())",
                "assert h == {'status': 'ok', 'egress': 'denied_no_default_route'}",
                "s = socket.socket()",
                "s.settimeout(2)",
                "try:",
                "    s.connect(('93.184.215.14', 80))",
                "    raise AssertionError('unexpected outbound connect')",
                "except OSError as exc:",
                "    assert exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EPERM, errno.EACCES), exc",
                "finally:",
                "    s.close()",
                "print('OCR_EGRESS_DENIED')",
            ])
            egress_check = _run(
                [*compose_base, "exec", "-T", "ocr-worker", "python", "-c", egress_script],
                env=env,
                timeout=30,
            )
            assert egress_check.returncode == 0 and "OCR_EGRESS_DENIED" in egress_check.stdout, (
                egress_check.stdout + egress_check.stderr
            )

            # Live authenticated OCR roundtrip executed from inside the API container via RemotePDFOCR
            ocr_probe_script = "\n".join([
                "import hashlib, io, os, urllib.error, urllib.request",
                "from datetime import UTC, datetime",
                "from PIL import Image, ImageDraw, ImageFont",
                "from infrastructure.parsers.remote_ocr_client import RemotePDFOCR",
                "from packages.evidence_kernel.domain.source_versions import SourceVersion",
                "img = Image.new('RGB', (700, 200), 'white')",
                "ImageDraw.Draw(img).text((30, 50), 'CASEPROOF 12345', fill='black', font=ImageFont.load_default(size=48))",
                "buf = io.BytesIO()",
                "img.save(buf, format='PDF')",
                "pdf = buf.getvalue()",
                "sha = hashlib.sha256(pdf).hexdigest()",
                "req = urllib.request.Request('http://ocr-worker:8001/v1/ocr/recognize', data=b'{}', headers={'Content-Type': 'application/json'}, method='POST')",
                "try:",
                "    urllib.request.urlopen(req, timeout=5)",
                "    raise AssertionError('unauth accepted')",
                "except urllib.error.HTTPError as e:",
                "    assert e.code == 403, e.code",
                "client = RemotePDFOCR(os.environ['CASEPROOF_OCR_WORKER_URL'], os.environ['CASEPROOF_OCR_WORKER_TOKEN'])",
                "src = SourceVersion('doc-ci', 'ver-ci', sha, pdf, datetime.now(UTC), 'application/pdf')",
                "page = client.recognize(src, page_number=1, languages=('en',))",
                "assert page.words and len(page.image_sha256) == 64",
                "png, w, h = client.rasterize_page(pdf, page_number=1)",
                "assert png[:8] == b'\\x89PNG\\r\\n\\x1a\\n' and w > 0 and h > 0",
                "visual = client.inspect(pdf, original_sha256=sha, page_number=1)",
                "assert visual['original_sha256'] == sha and visual['page_number'] == 1",
                "assert visual['page_context'] or visual['regions']",
                "print('LIVE_REMOTE_OCR_OK', len(page.words), hashlib.sha256(png).hexdigest()[:12])",
            ])
            ocr_live = _run(
                [*compose_base, "exec", "-T", "api", "python", "-c", ocr_probe_script],
                env=env,
                timeout=60,
            )
            assert ocr_live.returncode == 0 and "LIVE_REMOTE_OCR_OK" in ocr_live.stdout, (
                ocr_live.stdout + ocr_live.stderr
            )

            # 6. Log redaction check across proxy, api, and ocr-worker
            sentinel_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJzZW50aW5lbCJ9.sentinelSig123456"
            sentinel_cookie = "sentinel_cookie_val_987654"
            sentinel_query = "sentinel_query_secret_456789"
            sentinel_email = "sentinel.lawyer@example.be"
            sentinel_password = "sentinel_password_123456"
            _https_request(
                https_port,
                f"/v2/workspace/session?token={sentinel_query}",
                method="POST",
                headers={
                    "Authorization": f"Bearer {sentinel_jwt}",
                    "Cookie": f"session={sentinel_cookie}",
                    "Content-Type": "application/json",
                },
                body=json.dumps({"email": sentinel_email, "password": sentinel_password}).encode(),
                ca_path=cert_path,
            )
            logs_res = _run(
                [*compose_base, "logs", "--no-color", "proxy", "api", "ocr-worker", "write-authorizer"],
                env=env,
                timeout=30,
            )
            combined_logs = logs_res.stdout + "\n" + logs_res.stderr
            assert combined_logs.strip(), "expected non-empty container logs"
            assert "path=/v2/workspace/session" in combined_logs, (
                "missing positive control log entry for /v2/workspace/session"
            )
            from apps.write_authorizer.audit import verify_audit_chain

            wa_logs = _run([*compose_base, "logs", "--no-color", "write-authorizer"], env=env, timeout=30)
            audit_records = []
            for raw_line in (wa_logs.stdout + "\n" + wa_logs.stderr).splitlines():
                candidate = raw_line.split("| ", 1)[-1].strip()
                if candidate.startswith("{") and "caseproof-write-auth-audit-v1" in candidate:
                    audit_records.append(json.loads(candidate))
            assert len(audit_records) >= 4, f"expected >=4 audit records, got {len(audit_records)}"
            verify_audit_chain(audit_records)
            for secret_value in (
                sentinel_jwt,
                sentinel_cookie,
                sentinel_query,
                sentinel_email,
                sentinel_password,
                proxy_secret,
                ocr_token,
                hmac_secret,
                worker_secret,
                write_hmac,
                synthetic_service_key,
            ):
                assert secret_value not in combined_logs, "secret value leaked into container logs"

            return {
                "status": "PACKAGED_STACK_ACCEPTANCE_PASSED",
                "tls_https_verified": True,
                "http_downgrade_denied": True,
                "canonical_redirect_verified": True,
                "browser_login_screen_and_validation": True,
                "legacy_route_probes_denied": True,
                "authenticated_dossier_verified": False,
                "api_zero_ocr_binaries": True,
                "api_zero_service_role_credentials": True,
                "write_authorizer_isolated_and_audited": True,
                "ocr_worker_egress_denied": True,
                "live_remote_ocr_roundtrip": True,
                "remote_visual_roundtrip": True,
                "log_redaction_verified": True,
                "ai_enabled": False,
                "sec_01_16_approved": False,
                "client_data_authorized": False,
                "receipt_sha256": hashlib.sha256(ocr_live.stdout.encode()).hexdigest(),
            }
        except Exception:
            logs_res = _run(
                [*compose_base, "logs", "--no-color", "proxy", "api", "ocr-worker", "write-authorizer"],
                env=env,
                timeout=30,
            )
            diagnostic = logs_res.stdout + "\n" + logs_res.stderr
            for generated in (proxy_secret, ocr_token, hmac_secret, worker_secret, write_hmac, synthetic_service_key):
                diagnostic = diagnostic.replace(generated, "[redacted]")
            print("=== REDACTED PACKAGED STACK LOGS ===", flush=True)
            print(diagnostic[-4000:], flush=True)
            raise
        finally:
            _run([*compose_base, "down", "-v", "--remove-orphans"], env=env, timeout=120)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = verify_stack()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
