"""Run real Supabase CLI migrations in a disposable, unlinked local project.

Verifies unmodified filename-order fresh installation against an isolated local
Supabase stack (`supabase db reset --local --no-seed`). Never targets a hosted
Supabase project or modifies live migration history.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from scripts.audit_migration_inventory import MIGRATIONS, local_inventory

CLI_VERSION = "3.1.0"
PASS_STATUS = "CLI_NATURAL_ORDER_FRESH_INSTALL_PASSED"
APPLY_PATTERN = re.compile(r"Applying migration ([0-9]{14}_[A-Za-z0-9_-]+\.sql)")
FILE_PATTERN = re.compile(r"([0-9]{14}_[A-Za-z0-9_-]+\.sql)")
UNSAFE_ENV = (
    "SUPABASE_ACCESS_TOKEN", "SUPABASE_DB_PASSWORD", "DATABASE_URL",
    "POSTGRES_URL", "PGSERVICE", "PGSERVICEFILE", "PGHOSTADDR",
)
REMOTE_FLAGS = ("--linked", "--remote", "--db-url")


def assert_offline_cli_environment(environ: dict[str, str]) -> None:
    if environ.get("CI") != "true" or environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Must run inside isolated GitHub Actions CI")
    if any(environ.get(key) for key in UNSAFE_ENV):
        raise RuntimeError("Remote database credentials or routes are forbidden")


def execute(
    args: list[str], cwd: Path, environ: dict[str, str], timeout: int
) -> subprocess.CompletedProcess[str]:
    if any(item in REMOTE_FLAGS for item in args):
        raise RuntimeError("Cloud/linked Supabase CLI command forbidden")
    if args[:3] == ["supabase", "migration", "repair"]:
        raise RuntimeError("Migration history repair forbidden")
    return subprocess.run(
        args, cwd=cwd, env=environ, capture_output=True, text=True,
        check=False, timeout=timeout,
    )


def error_category(output: str) -> str:
   lowered = output.lower()
   if "does not exist" in lowered:
      return "MISSING_DATABASE_OBJECT"
   if "permission denied" in lowered:
      return "PERMISSION_DENIED"
   if "docker" in lowered or "container" in lowered:
      return "LOCAL_DOCKER_ERROR"
   if "error" in lowered or "failed" in lowered:
      return "CLI_ERROR"
   return "UNKNOWN_FAILURE"


def output_tail(output: str, limit: int = 2500) -> str:
   """Return the diagnosable tail of a CLI output.

   A failed migration reports its own reason (the verification blocks in
   supabase/migrations raise specific messages), but the Supabase CLI echoes
   the whole failing statement after the error, so a raw tail is dominated by
   the statement source and loses the error itself. The error-bearing lines
   are therefore selected first; the raw tail is the fallback. Any
   credential-shaped substring is redacted before the result is recorded.
   """
   redacted = re.sub(r"(?i)(://[^:/\s]+:)[^@\s]+@", r"\1***@", output)
   redacted = re.sub(
      r"(?i)\b(password|secret|token|api[_-]?key|authorization)\b\s*[=:]\s*\S+",
      r"\1=***",
      redacted,
   )
   # Supabase CLI prints the PostgreSQL error first, followed by the full
   # failing SQL statement. Select the first actual diagnostic, not matching
   # words in the echoed SQL (which can exceed the output limit).
   lines = redacted.splitlines()
   markers = re.compile(
      r"(?i)^\s*(?:ERROR(?:\s*\([A-Z0-9]+\))?:|FATAL:|PANIC:|"
      r"Error:|failed to (?:apply|execute)|migration failed|"
      r"SQLSTATE(?:\s*[:=])|DETAIL:|HINT:|CONTEXT:)"
   )
   hits = [i for i, line in enumerate(lines) if markers.search(line)]
   if hits:
      first = hits[0]
      # Include adjacent context but avoid the entire echoed DO block.
      excerpt = lines[max(0, first - 2):min(len(lines), first + 9)]
      return "\n".join(excerpt)[:limit]
   return redacted[-limit:]


def first_failing_file(output: str) -> str | None:
    matches = [match.group(1) for match in APPLY_PATTERN.finditer(output)]
    if matches:
        return matches[-1]
    files = [match.group(1) for match in FILE_PATTERN.finditer(output)]
    return files[-1] if files else None


def isolate_local_service_ports(config: Path) -> None:
    """Replace active host port settings in the CLI-generated scratch config."""
    original = config.read_text(encoding="utf-8")
    port_setting = re.compile(
        r"^([ \t]*(?:port|[a-z][a-z0-9_]*_port)[ \t]*=[ \t]*)[0-9]+"
        r"(?=[ \t]*(?:#[^\n]*)?$)",
        re.MULTILINE,
    )

    # Hold the candidates simultaneously so no two services receive the same
    # port. Release only after persisting the temporary config, before start.
    with ExitStack() as reservations:
        def assign(match: re.Match[str]) -> str:
            reservation = reservations.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            reservation.bind(("0.0.0.0", 0))
            return f"{match.group(1)}{reservation.getsockname()[1]}"

        updated, count = port_setting.subn(assign, original)
        if count < 2:
            raise RuntimeError("Generated local Supabase config lacks service ports")
        config.write_text(updated, encoding="utf-8")


def run_probe() -> dict[str, object]:
    environ = dict(os.environ)
    assert_offline_cli_environment(environ)
    v = subprocess.run(
        ["supabase", "--version"], capture_output=True, text=True,
        env=environ, timeout=20, check=False,
    )
    if v.returncode != 0 or CLI_VERSION not in v.stdout:
        raise RuntimeError("Pinned Supabase CLI version was not installed")
    names = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    if not names or len(names) != len(local_inventory()):
        raise RuntimeError("Tracked SQL migration inventory invalid")
    base: dict[str, object] = {
        "cli_version": CLI_VERSION,
        "scope": "isolated_unlinked_local_supabase_stack",
        "tracked_migrations": len(names),
        "remote_operation": False,
        "fresh_install_verified": False,
        "upgrade_path_verified": False,
        "live_database_modified": False,
    }
    with tempfile.TemporaryDirectory(prefix="caseproof-local-cli-") as folder:
        workdir = Path(folder).resolve()
        init = execute(["supabase", "init", "--yes"], workdir, environ, 120)
        if init.returncode:
            return base | {
                "status": "CLI_INIT_UNAVAILABLE",
                "error_category": error_category(init.stdout + init.stderr),
            }
        migrations = workdir / "supabase" / "migrations"
        migrations.mkdir(parents=True, exist_ok=True)
        try:
            # Boot first with EMPTY migrations so the local service starts.
            isolate_local_service_ports(workdir / "supabase" / "config.toml")
            start = execute(["supabase", "start"], workdir, environ, 720)
            if start.returncode:
                return base | {
                    "status": "CLI_START_UNAVAILABLE",
                    "error_category": error_category(start.stdout + start.stderr),
                    "cli_output_tail": output_tail(start.stdout + "\n" + start.stderr),
                }
            for name in names:
                src, dst = MIGRATIONS / name, migrations / name
                shutil.copyfile(src, dst)
                if src.read_bytes() != dst.read_bytes():
                    raise RuntimeError("Migration changed in temporary workspace")
            reset = execute(
                ["supabase", "db", "reset", "--local", "--no-seed"],
                workdir, environ, 720,
            )
            output = reset.stdout + "\n" + reset.stderr
            observed = [match.group(1) for match in APPLY_PATTERN.finditer(output)]
            if reset.returncode == 0:
                if len(observed) != len(names) or observed != names:
                    return base | {
                        "status": "CLI_NATURAL_ORDER_APPLY_MISMATCH",
                        "observed_apply_count": len(observed),
                        "cli_output_tail": output_tail(output),
                    }
                return base | {
                    "status": PASS_STATUS,
                    "applied_count": len(observed),
                    "fresh_install_verified": True,
                }
            failed = first_failing_file(output)
            return base | {
                "status": "BLOCKED_CLI_NATURAL_ORDER_FAILURE",
                "observed_apply_count": len(observed),
                "first_failed_migration": failed,
                "error_category": error_category(output),
                "cli_output_tail": output_tail(output),
            }
        finally:
            # No link operation is ever issued in this temporary workspace.
            execute(["supabase", "stop", "--no-backup"], workdir, environ, 180)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run_probe()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == PASS_STATUS else 2


if __name__ == "__main__":
    raise SystemExit(main())
