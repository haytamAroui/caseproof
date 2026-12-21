"""CI only. Real local Auth, PostgREST and Storage. No hosted credentials."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from scripts.fresh_supabase_cli_profile import (
    APPLY,
    CLI_VERSION,
    copy_exact_sources,
    isolate_local_service_ports,
    temporary_aliases,
    validate_environment,
)
from scripts.local_signed_original_acceptance import BUCKET, LocalStackEndpoint
from scripts.packaged_dossier_probe import exercise
from scripts.verify_packaged_stack import COMPOSE_FILE, _find_free_port, _https_request

REF = "abcdefghijklmnopqrst"
HOST = REF + ".supabase.co"


def run() -> None:
    env = dict(os.environ)
    validate_environment(env)
    if env.get("DOCKER_HOST") or env.get("DOCKER_CONTEXT"):
        raise RuntimeError("Only runner-local Docker is permitted")
    with tempfile.TemporaryDirectory(prefix="cptest") as tmp:
        root = Path(tmp)
        project = root.name
        auth = "supabase_auth_" + project
        kong = "supabase_kong_" + project
        clone = "issuer-" + project
        proxy = "tls-" + project
        cert, key = root / "tls.crt", root / "tls.key"
        overlay = root / "override.json"
        compose = ["docker", "compose", "-p", project, "-f", str(COMPOSE_FILE), "-f", str(overlay)]

        def call(*args: str, timeout: int = 720) -> str:
            result = subprocess.run(args, cwd=root, env=env, text=True, capture_output=True,
                                    timeout=timeout, check=False)
            if result.returncode:
                raise RuntimeError(f"Local {args[0]} {args[1]} failed ({result.returncode})")
            return result.stdout + ("\n" + result.stderr if args[:3] == ("supabase", "db", "reset") else "")

        if CLI_VERSION not in call("supabase", "--version"):
            raise RuntimeError("Unexpected CLI")
        call("supabase", "init", "--yes")
        config = root / "supabase/config.toml"
        isolate_local_service_ports(config)
        if f'project_id = "{project}"' not in config.read_text():
            raise RuntimeError("Disposable project identity mismatch")
        try:
            print("Starting unlinked Supabase", flush=True)
            call("supabase", "start")
            sources = temporary_aliases()
            copy_exact_sources(root / "supabase/migrations", sources)
            applied = call("supabase", "db", "reset", "--local", "--no-seed")
            if set(APPLY.findall(applied)) != {name for _, name in sources}:
                raise RuntimeError("Unexpected migration inventory")
            endpoint = LocalStackEndpoint.from_owned_cli_status(
                json.loads(call("supabase", "status", "--output", "json"))
            )
            # Reuse the CLI's actual GoTrue image, signing configuration and DB.
            # Only the cloned provider has the issuer expected by the unmodified app.
            info = json.loads(call("docker", "inspect", auth))[0]
            network, = info["NetworkSettings"]["Networks"]
            if project not in network:
                raise RuntimeError("Unexpected CLI network")
            options = []
            for item in info["Config"]["Env"]:
                name, _, value = item.partition("=")
                if name.startswith("GOTRUE_") or name in {"API_EXTERNAL_URL", "DATABASE_URL", "PORT"}:
                    env[name] = value
                    options.extend(["-e", name])
            env["GOTRUE_JWT_ISSUER"] = f"https://{HOST}/auth/v1"
            env["API_EXTERNAL_URL"] = f"https://{HOST}/auth/v1"
            print("Starting isolated issuer", flush=True)
            call("docker", "run", "-d", "--name", clone, "--network", network,
                 *options, "-e", "GOTRUE_JWT_ISSUER", "-e", "API_EXTERNAL_URL", info["Image"])
            for name in options + ["GOTRUE_JWT_ISSUER", "API_EXTERNAL_URL"]:
                if name != "-e":
                    env.pop(name, None)
            call("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=localhost", "-addext", f"subjectAltName=IP:127.0.0.1,DNS:{HOST}",
                 "-out", str(cert), "-keyout", str(key))
            key.chmod(0o644)
            port = _find_free_port()
            http_port = _find_free_port()
            while http_port == port:
                http_port = _find_free_port()
            origin = f"https://127.0.0.1:{port}"
            env.update({
                "CASEPROOF_SUPABASE_PROFILE": "disposable-test",
                "CASEPROOF_SUPABASE_PROJECT_REF": REF,
                "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-ci",
                "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": endpoint.publishable,
                "CASEPROOF_TLS_CERT_PATH": str(cert), "CASEPROOF_TLS_KEY_PATH": str(key),
                "CASEPROOF_HTTP_BIND": f"127.0.0.1:{http_port}",
                "CASEPROOF_HTTPS_BIND": f"127.0.0.1:{port}", "CASEPROOF_HTTPS_ORIGIN": origin,
            })
            for setting in ("RECEIPT_HMAC_SECRET", "PAGE_WORKER_SECRET", "PROXY_SHARED_SECRET", "OCR_WORKER_TOKEN"):
                env["CASEPROOF_" + setting] = secrets.token_urlsafe(40)
            # No external route from the packaged API. The only TLS upstream is
            # this disposable bridge, whose certificate is trusted only here.
            env["CASEPROOF_WRITE_CAPABILITY"] = secrets.token_hex(32)
            overlay.write_text(json.dumps({
                "services": {"api": {"environment": {"SSL_CERT_FILE": "/fixture-ca.crt",
                                      "CASEPROOF_WRITE_CAPABILITY": "${CASEPROOF_WRITE_CAPABILITY}"},
                                     "volumes": [f"{cert}:/fixture-ca.crt:ro"]}},
                "networks": {"supabase-egress": {"internal": True}},
            }))
            gateway = root / "nginx.conf"
            gateway.write_text(f"""
events {{}}
http {{
 access_log off;
 map_hash_bucket_size 256;
 map "$request_method:$uri:$http_apikey" $fixture_key {{
  default $http_apikey;
  "POST:/rest/v1/rpc/caseproof_dossier_draft_activate:$CASEPROOF_WRITE_CAPABILITY" "$LOCAL_ADMIN";
  "POST:/rest/v1/rpc/caseproof_dossier_export_release:$CASEPROOF_WRITE_CAPABILITY" "$LOCAL_ADMIN";
 }}
 server {{
  listen 443 ssl;
  ssl_certificate /tls.crt;
  ssl_certificate_key /tls.key;
  client_max_body_size 18m;
  location /auth/v1/ {{ proxy_pass http://{clone}:9999/; }}
  location /rest/v1/ {{ proxy_set_header apikey $fixture_key; proxy_pass http://{kong}:8000; }}
  location /storage/v1/ {{
   rewrite ^/storage/v1/object/(authenticated/)?caseproof-originals-ci/(.*)$ /storage/v1/object/$1{BUCKET}/$2 break;
   proxy_pass http://{kong}:8000;
  }}
  location / {{ return 404; }}
 }}
}}
""")
            print("Building packaged containers", flush=True)
            call(*compose, "create", "--build")
            if not endpoint.admin.startswith("sb_secret_"):
                raise RuntimeError("Local API secret required for scoped write relay")
            env["LOCAL_ADMIN"] = endpoint.admin
            call("docker", "run", "-d", "--name", proxy, "--network", network,
                 "-e", "LOCAL_ADMIN", "-e", "CASEPROOF_WRITE_CAPABILITY", "--tmpfs", "/run/fixture",
                 "-v", f"{gateway}:/template:ro", "-v", f"{cert}:/tls.crt:ro",
                 "-v", f"{key}:/tls.key:ro", "nginx:1.27-alpine", "sh", "-ec",
                 "envsubst '$CASEPROOF_WRITE_CAPABILITY $LOCAL_ADMIN' </template >/run/fixture/nginx.conf; "
                 "exec nginx -c /run/fixture/nginx.conf -g 'daemon off;'")
            env.pop("LOCAL_ADMIN")
            call("docker", "network", "connect", "--alias", HOST, project + "_supabase-egress", proxy)
            call(*compose, "up", "-d", "--wait", "--wait-timeout", "100")
            assert _https_request(port, "/healthz", ca_path=cert)[0] == 200
            running = call("docker", "inspect", "-f", "{{.State.Running}}", proxy).strip()
            if running != "true":
                raise RuntimeError("The disposable TLS relay failed to start")
            call(*compose, "exec", "-T", "api", "python", "-c",
                 "import urllib.request; "
                 f"assert urllib.request.urlopen('https://{HOST}/auth/v1/health', timeout=8).status == 200")
            print("Local TLS and Auth readiness verified", flush=True)
            exercise(endpoint, origin, REF)
        finally:
            errors = []
            for args in (["docker", "rm", "-f", proxy, clone], compose + ["down", "-v"],
                         ["supabase", "stop", "--no-backup"]):
                if args == compose + ["down", "-v"] and not overlay.exists():
                    continue
                try:
                    call(*args, timeout=180)
                except (RuntimeError, subprocess.TimeoutExpired):
                    errors.append(args[0])
            if errors:
                raise RuntimeError("Disposable cleanup failed")
    print("PACKAGED_DISPOSABLE_DOSSIER_PASSED")


if __name__ == "__main__":
    run()
