"""CI only. Real local Auth, PostgREST, Storage, isolated write-authorizer, and opt-in TLS AI stub.

Zero hosted credentials. Zero paid external AI calls.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

from apps.write_authorizer.audit import verify_audit_chain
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
STUB_HOST = "router.eu.requesty.ai"
REPO_ROOT = Path(__file__).resolve().parents[1]
STUB_SCRIPT = REPO_ROOT / "scripts" / "disposable_requesty_stub.py"

_BOOK8_ARTICLE = (
    "Hormis les cas où la loi en dispose autrement, la preuve doit être rapportée "
    "avec un degré raisonnable de certitude."
)
_BOOK8_PAGE = (
    "Art. 8.4. Autre. Texte voisin.\n"
    f"Art. 8.5. Règle générale - preuve certaine {_BOOK8_ARTICLE}\n"
    "Art. 8.6. Suite."
)
_BOOK8_DERIVED = f"Art. 8.5. Règle générale - preuve certaine {_BOOK8_ARTICLE}"


def _build_synthetic_corpus(corpus_dir: Path) -> None:
    """Create a synthetic offline Belgian Book 8 art. 8.5 corpus pack."""
    corpus_dir.mkdir(parents=True, exist_ok=True)
    corpus_dir.chmod(0o755)
    capture = _BOOK8_PAGE.encode("utf-8")
    (corpus_dir / "capture.txt").write_bytes(capture)
    (corpus_dir / "art.txt").write_bytes(_BOOK8_DERIVED.encode("utf-8"))
    entry = {
        "act": "be-civ",
        "article": "8.5",
        "language": "fr",
        "version": "v1",
        "source_uri": "urn:synthetic:capture",
        "acquired_at": "2026-11-23",
        "consolidated": True,
        "original_file": "capture.txt",
        "derived_file": "art.txt",
        "original_sha256": hashlib.sha256(capture).hexdigest(),
        "body_start": "Hormis les cas",
        "source_artifact_kind": "official_text_capture",
    }
    lines = ['format = "caseproof-corpus-manifest-v1"', "[[publication]]"]
    lines += [f"{k} = {str(v).lower() if isinstance(v, bool) else json.dumps(v)}" for k, v in entry.items()]
    (corpus_dir / "corpus-manifest.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (corpus_dir / "act-aliases.toml").write_text(
        '[act_aliases]\n"C.civ." = "be-civ"\n[chosen_versions]\n"be-civ" = "v1"\n',
        encoding="utf-8",
    )
    for child in corpus_dir.iterdir():
        child.chmod(0o644)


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
        ai_stub = "ai-stub-" + project
        cert, key = root / "tls.crt", root / "tls.key"
        overlay = root / "override.json"
        corpus_dir = root / "corpus-book8"
        corpus_map_dir = root / "corpus-map"
        corpus_map_file = corpus_map_dir / "map.json"
        ai_class_map_dir = root / "ai-classification-map"
        ai_class_map_file = ai_class_map_dir / "map.json"
        stub_state_dir = root / "requesty-state"
        compose = ["docker", "compose", "-p", project, "-f", str(COMPOSE_FILE), "-f", str(overlay)]

        def call(*args: str, input_text: str | None = None, timeout: int = 720) -> str:
            result = subprocess.run(
                args,
                cwd=root,
                env=env,
                input=input_text,
                text=True,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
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
                 "-subj", "/CN=localhost",
                 "-addext", f"subjectAltName=IP:127.0.0.1,DNS:{HOST},DNS:{STUB_HOST}",
                 "-out", str(cert), "-keyout", str(key))
            cert.chmod(0o644)
            key.chmod(0o644)

            _build_synthetic_corpus(corpus_dir)
            corpus_map_dir.mkdir(parents=True, exist_ok=True)
            corpus_map_dir.chmod(0o755)
            corpus_map_file.write_text("{}", encoding="utf-8")
            corpus_map_file.chmod(0o644)
            ai_class_map_dir.mkdir(parents=True, exist_ok=True)
            ai_class_map_dir.chmod(0o755)
            ai_class_map_file.write_text("{}", encoding="utf-8")
            ai_class_map_file.chmod(0o644)
            stub_state_dir.mkdir(parents=True, exist_ok=True)
            stub_state_dir.chmod(0o777)

            port = _find_free_port()
            http_port = _find_free_port()
            while http_port == port:
                http_port = _find_free_port()
            origin = f"https://127.0.0.1:{port}"
            if not endpoint.admin.startswith("sb_secret_"):
                raise RuntimeError("Local API secret required for isolated write-authorizer")
            requesty_stub_key = "rq-disposable-ci-" + secrets.token_hex(16)
            fernet_key = Fernet.generate_key().decode("ascii")
            env.update({
                "CASEPROOF_SUPABASE_PROFILE": "disposable-test",
                "CASEPROOF_SUPABASE_PROJECT_REF": REF,
                "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-ci",
                "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": endpoint.publishable,
                "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": endpoint.admin,
                "CASEPROOF_TLS_CERT_PATH": str(cert), "CASEPROOF_TLS_KEY_PATH": str(key),
                "CASEPROOF_HTTP_BIND": f"127.0.0.1:{http_port}",
                "CASEPROOF_HTTPS_BIND": f"127.0.0.1:{port}", "CASEPROOF_HTTPS_ORIGIN": origin,
            })
            for setting in (
                "RECEIPT_HMAC_SECRET",
                "PAGE_WORKER_SECRET",
                "PROXY_SHARED_SECRET",
                "OCR_WORKER_TOKEN",
                "WRITE_AUTH_HMAC_SECRET",
            ):
                env["CASEPROOF_" + setting] = secrets.token_urlsafe(40)
            # Pure TLS bridge for the synthetic Supabase hostname + opt-in synthetic AI
            # pointing at the isolated TLS stub for router.eu.requesty.ai (zero paid calls).
            overlay.write_text(json.dumps({
                "services": {
                    "api": {
                        "environment": {
                            "SSL_CERT_FILE": "/fixture-ca.crt",
                            "CASEPROOF_LUNA_DEEP_REVIEW": "opt-in-pilot-v1",
                            "CASEPROOF_AI_DATA_CLASSIFICATION": "synthetic_demo",
                            "CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE": "/ai-classification-map/map.json",
                            "CASEPROOF_REQUESTY_EU_KEY": requesty_stub_key,
                            "CASEPROOF_LUNA_LEDGER_FERNET_KEY": fernet_key,
                            "CASEPROOF_LUNA_LEDGER_PATH": "/tmp/caseproof-luna/ledger.db",
                            "CASEPROOF_AI_MAX_CALLS_TOTAL": "12",
                            "CASEPROOF_LUNA_SNAPSHOT_CALL_CAP": "8",
                            "CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE": "synthetic-only",
                            "CASEPROOF_LEGAL_CORPUS_MAP_FILE": "/corpus-map/map.json",
                        },
                        "volumes": [
                            f"{cert}:/fixture-ca.crt:ro",
                            f"{corpus_dir}:/corpus-book8:ro",
                            f"{corpus_map_dir}:/corpus-map:ro",
                            f"{ai_class_map_dir}:/ai-classification-map:ro",
                        ],
                    },
                    "write-authorizer": {
                        "environment": {"SSL_CERT_FILE": "/fixture-ca.crt"},
                        "volumes": [f"{cert}:/fixture-ca.crt:ro"],
                    },
                },
                "networks": {"supabase-egress": {"internal": True}},
            }))
            gateway = root / "nginx.conf"
            gateway.write_text(f"""
events {{}}
http {{
 access_log off;
 server {{
  listen 443 ssl;
  ssl_certificate /tls.crt;
  ssl_certificate_key /tls.key;
  client_max_body_size 18m;
  location /auth/v1/ {{ proxy_pass http://{clone}:9999/; }}
  location /rest/v1/ {{ proxy_pass http://{kong}:8000; }}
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
            api_container = call(*compose, "ps", "-aq", "api").strip()
            api_image = call("docker", "inspect", "-f", "{{.Image}}", api_container).strip()
            call("docker", "run", "-d", "--name", proxy, "--network", network,
                 "-v", f"{gateway}:/etc/nginx/nginx.conf:ro", "-v", f"{cert}:/tls.crt:ro",
                 "-v", f"{key}:/tls.key:ro", "nginx:1.27-alpine",
                 "nginx", "-g", "daemon off;")
            call("docker", "network", "connect", "--alias", HOST, project + "_supabase-egress", proxy)
            call(
                "docker", "run", "-d", "-u", "0", "--name", ai_stub,
                "--network", project + "_supabase-egress", "--network-alias", STUB_HOST,
                "-v", f"{STUB_SCRIPT}:/disposable_requesty_stub.py:ro",
                "-v", f"{cert}:/tls.crt:ro",
                "-v", f"{key}:/tls.key:ro",
                "-v", f"{stub_state_dir}:/stub-state:rw",
                "-e", "CASEPROOF_STUB_STATE_DIR=/stub-state",
                api_image, "python", "/disposable_requesty_stub.py",
            )
            def _redact(text: str) -> str:
                for secret_val in (
                    endpoint.admin,
                    endpoint.publishable,
                    requesty_stub_key,
                    fernet_key,
                    *(
                        val
                        for name, val in env.items()
                        if name.startswith("CASEPROOF_")
                        and (name.endswith("_SECRET") or name.endswith("_TOKEN"))
                        and val
                    ),
                ):
                    if secret_val:
                        text = text.replace(secret_val, "[redacted]")
                return text

            def _dump_diagnostics(label: str) -> None:
                try:
                    ps_out = call(*compose, "ps", "-a", timeout=30)
                except (RuntimeError, subprocess.TimeoutExpired):
                    ps_out = "<ps unavailable>"
                try:
                    diag = call(
                        *compose,
                        "logs",
                        "--no-color",
                        "api",
                        "write-authorizer",
                        "proxy",
                        timeout=30,
                    )
                except (RuntimeError, subprocess.TimeoutExpired):
                    diag = "<logs unavailable>"
                try:
                    stub_log = call("docker", "logs", ai_stub, timeout=15)
                except (RuntimeError, subprocess.TimeoutExpired):
                    stub_log = "<stub logs unavailable>"
                print(f"=== REDACTED DISPOSABLE FAILURE ({label}) ===", flush=True)
                print(_redact(ps_out), flush=True)
                print(_redact(diag[-6000:]), flush=True)
                print("=== STUB LOGS ===", _redact(stub_log[-2000:]), flush=True)

            try:
                call(*compose, "up", "-d", "--wait", "--wait-timeout", "100")
            except Exception:
                _dump_diagnostics("compose-up")
                raise
            assert _https_request(port, "/healthz", ca_path=cert)[0] == 200
            if call("docker", "inspect", "-f", "{{.State.Running}}", proxy).strip() != "true":
                raise RuntimeError("The disposable TLS bridge failed to start")
            if call("docker", "inspect", "-f", "{{.State.Running}}", ai_stub).strip() != "true":
                raise RuntimeError("The disposable Requesty TLS stub failed to start")
            # Confirm API container NEVER receives service-role credentials, and
            # write-authorizer NEVER receives AI keys/flags.
            call(*compose, "exec", "-T", "api", "python", "-c",
                 "import os, urllib.request; "
                 "assert 'CASEPROOF_WRITE_SUPABASE_SERVICE_KEY' not in os.environ; "
                 "assert not any(v.startswith('sb_secret_') for v in os.environ.values()); "
                 f"assert urllib.request.urlopen('https://{HOST}/auth/v1/health', timeout=8).status == 200")
            call(*compose, "exec", "-T", "write-authorizer", "python", "-c",
                 "import os; "
                 "assert os.environ.get('CASEPROOF_LUNA_DEEP_REVIEW') == 'off'; "
                 "assert not any(os.environ.get(k) for k in ("
                 "'CASEPROOF_REQUESTY_EU_KEY', 'CASEPROOF_LUNA_LEDGER_FERNET_KEY', "
                 "'CASEPROOF_LUNA_LEDGER_PATH', 'CASEPROOF_LUNA_POSTGRES_DSN', "
                 "'CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE', "
                 "'CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE'))")
            print("Local TLS, Auth readiness, API isolation, and AI-free write-authorizer verified", flush=True)

            def register_corpus(case_id: str) -> None:
                tmp_map = corpus_map_file.with_suffix(".tmp")
                tmp_map.write_text(json.dumps({case_id: "/corpus-book8"}), encoding="utf-8")
                tmp_map.chmod(0o644)
                tmp_map.replace(corpus_map_file)

            def register_ai_classification(case_id: str, classification: str | None) -> None:
                current = json.loads(ai_class_map_file.read_text(encoding="utf-8"))
                if classification is None:
                    current.pop(case_id, None)
                else:
                    current[case_id] = classification
                tmp_map = ai_class_map_file.with_suffix(".tmp")
                tmp_map.write_text(json.dumps(current), encoding="utf-8")
                tmp_map.chmod(0o644)
                tmp_map.replace(ai_class_map_file)

            def stub_state() -> dict[str, object]:
                state_path = stub_state_dir / "state.json"
                if not state_path.is_file():
                    return {
                        "total_calls": 0,
                        "luna_pass1_calls": 0,
                        "luna_pass2_calls": 0,
                        "decision1_calls": 0,
                        "error_calls": 0,
                        "calls": [],
                    }
                return json.loads(state_path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

            def set_stub_fail_next(count: int) -> None:
                fail_file = stub_state_dir / "fail_next"
                if count <= 0:
                    fail_file.unlink(missing_ok=True)
                else:
                    fail_file.write_text(str(count), encoding="utf-8")
                    fail_file.chmod(0o666)

            def probe_write_authorizer(payload: dict[str, object]) -> int:
                script = (
                    "import json, os, sys, urllib.error, urllib.request\n"
                    "from apps.write_authorizer.signing import sign_write_request\n"
                    "data = json.load(sys.stdin)\n"
                    "body = json.dumps(data['body'], sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()\n"
                    "headers = sign_write_request(secret=os.environ['CASEPROOF_WRITE_AUTH_HMAC_SECRET'], "
                    "method='POST', path=data['path'], body=body, user_bearer=data['bearer'])\n"
                    "headers['Content-Type'] = 'application/json'\n"
                    "req = urllib.request.Request(os.environ['CASEPROOF_WRITE_AUTHORIZER_URL'] + data['path'], "
                    "data=body, headers=headers, method='POST')\n"
                    "try:\n"
                    "    print(urllib.request.urlopen(req, timeout=60).status)\n"
                    "except urllib.error.HTTPError as exc:\n"
                    "    print(exc.code)\n"
                )
                return int(call(*compose, "exec", "-T", "api", "python", "-c", script,
                                input_text=json.dumps(payload), timeout=90).strip())

            try:
                exercise(
                    endpoint,
                    origin,
                    REF,
                    direct_write_probe=probe_write_authorizer,
                    register_corpus=register_corpus,
                    register_ai_classification=register_ai_classification,
                    stub_state=stub_state,
                    set_stub_fail_next=set_stub_fail_next,
                )
            except Exception:
                _dump_diagnostics("exercise")
                print("=== STUB STATE ===", json.dumps(stub_state()), flush=True)
                raise

            # Verify hash-chained write-authorizer audit log covers allow + deny with zero secret leaks.
            wa_logs = call(*compose, "logs", "--no-color", "write-authorizer", timeout=30)
            audit_records = []
            for raw_line in wa_logs.splitlines():
                candidate = raw_line.split("| ", 1)[-1].strip()
                if candidate.startswith("{") and "caseproof-write-auth-audit-v1" in candidate:
                    audit_records.append(json.loads(candidate))
            if len(audit_records) < 4:
                raise RuntimeError(f"Expected >=4 write-authorizer audit records, got {len(audit_records)}")
            verify_audit_chain(audit_records)
            decisions = {(r["operation"], r["decision"]) for r in audit_records}
            for required in (
                ("draft_activate", "allow"),
                ("export_release", "allow"),
                ("export_release", "deny"),
            ):
                if required not in decisions:
                    raise RuntimeError(f"Missing expected audit decision {required}")
            all_logs = call(*compose, "logs", "--no-color", timeout=30)
            for secret_val in (
                endpoint.admin,
                env["CASEPROOF_WRITE_AUTH_HMAC_SECRET"],
                requesty_stub_key,
                fernet_key,
            ):
                if secret_val in all_logs:
                    raise RuntimeError("Secret leaked into packaged container logs")
            print("Write-authorizer audit chain and zero-leak check verified", flush=True)
        finally:
            errors = []
            for args in (["docker", "rm", "-f", ai_stub, proxy, clone], compose + ["down", "-v"],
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
