"""Fresh, Unix-socket-only database for reviewed edition, release and signed geometry regressions.

Run from repository root with the project's test dependencies installed:
    python -m scripts.run_reviewed_edition_postgres
No remote DSN, GitHub, Supabase CLI, paid provider or existing database is used.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from scripts.audit_migration_inventory import MIGRATIONS
from scripts.disposable_replay_candidate import replay_plan
from scripts.probe_migration_natural_order import STUBS
from scripts.verify_s2_002_database import ROOT, SCHEMA_BOOTSTRAP

PORT = "56427"
DB = "caseproof_302_synthetic"
LAST_MIGRATION = "20261224120000_caseproof_matter_title_and_report_order.sql"
GEOMETRY_TESTS = frozenset({
    "test_geometry_batch_order_and_exact_payload_mapped_300",
    "test_geometry_batch_actor_case_digest_and_process_denials",
    "test_geometry_batch_budget_split_authorizes_entire_request",
})
RIGHTS_TESTS = frozenset({
    "test_rights_bundle_exact_52_parity_and_derivative_revocation",
    "test_rights_bundle_malformed_actor_scope_and_acl_denials",
    "test_rights_bundle_one_statement_snapshot_then_fresh_revocation",
})
TESTS = GEOMETRY_TESTS | RIGHTS_TESTS | frozenset({
    "test_atomic_edition_choice_reader_denial_replay_history_and_rollback",
    "test_two_reviewers_commit_same_parent_once",
    "test_trusted_release_history_survives_new_edition_but_new_parent_release_is_refused",
})


def literal_paths() -> list[Path]:
    paths = replay_plan()
    if (len(paths) != 86 or paths != sorted(MIGRATIONS.glob("*.sql"))
            or paths[-1].name != LAST_MIGRATION
            or any(p.is_symlink() or p.resolve().parent != MIGRATIONS.resolve() for p in paths)):
        raise ValueError("This runner expects the exact reviewed 86-file literal inventory")
    return paths


def assert_tests_ran(junit: Path, expected: frozenset[str] = TESTS) -> None:
    cases = list(ElementTree.parse(junit).iter("testcase"))
    if (len(cases) != len(expected) or {c.get("name") for c in cases} != expected
            or any(c.find("error") is not None or c.find("failure") is not None
                   or c.find("skipped") is not None for c in cases)):
        raise RuntimeError("Not all actual PostgreSQL regressions ran and passed")


def child_environment(root: Path, bindir: Path, libdir: Path | None) -> dict[str, str]:
    # Allowlist from scratch: no inherited DSN, hostaddr, service, Supabase key,
    # libpq/psql startup files, pytest options, plugins or paid provider config.
    env = {
        "HOME": str(root), "TMPDIR": str(root), "LC_ALL": "C", "TZ": "UTC",
        "PATH": f"{bindir}:/usr/bin:/bin",
        "PGHOST": str(root / "socket"), "PGPORT": PORT, "PGUSER": "postgres", "PGDATABASE": DB,
        "PGPASSFILE": "/dev/null", "PGCONNECT_TIMEOUT": "5",
        "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "CASEPROOF_EDITION_CHOICE_DISPOSABLE": "YES",
    }
    if libdir is not None:
        env["LD_LIBRARY_PATH"] = str(libdir.resolve(strict=True))
    return env


def run(bindir: Path, libdir: Path | None = None) -> None:
    if sys.platform != "linux" or os.geteuid() == 0:
        raise RuntimeError("Use Linux/WSL as an unprivileged user with a local PostgreSQL installation")
    paths = literal_paths()
    bindir = bindir.resolve(strict=True)
    for name in ("initdb", "pg_ctl", "createdb", "psql", "postgres"):
        if not (bindir / name).is_file() or not os.access(bindir / name, os.X_OK):
            raise RuntimeError(f"Local PostgreSQL server tools missing: {name}")
    root = Path(tempfile.mkdtemp(dir="/tmp", prefix="caseproof302db."))
    data = root / "data"
    socket = root / "socket"
    stopping_required = False
    try:
        socket.mkdir(mode=0o700)
        env = child_environment(root, bindir, libdir)

        def invoke(cmd: list[str], *, sql: str | None = None, limit: int = 60) -> str:
            result = subprocess.run(cmd, input=sql, cwd=ROOT, env=env, text=True, capture_output=True,
                                    check=False, timeout=limit)
            if result.returncode:
                raise RuntimeError(f"{Path(cmd[0]).name} exit {result.returncode}: "
                                   + (result.stderr or result.stdout)[-1200:])
            return result.stdout.strip()

        invoke([str(bindir / "initdb"), "-D", str(data), "-A", "trust", "-U", "postgres",
                "--no-locale", "-E", "UTF8"])
        stopping_required = True
        ctl = [str(bindir / "pg_ctl"), "-D", str(data), "-w"]
        invoke([*ctl, "-l", str(root / "server.log"), "-o",
                f"-h '' -p {PORT} -k {socket} -c unix_socket_permissions=0700", "start"])
        invoke([str(bindir / "createdb"), DB])
        psql = [str(bindir / "psql"), "-XAtq", "-v", "ON_ERROR_STOP=1"]
        # Positive identity check before running even synthetic bootstrap SQL.
        identity = invoke(psql, sql="select current_database(),current_setting('data_directory'),"
                          "current_setting('listen_addresses'), inet_server_addr() is null;")
        if identity != f"{DB}|{data}||t":
            raise RuntimeError("Unexpected disposable database identity or network listener")
        invoke(psql, sql=SCHEMA_BOOTSTRAP + STUBS)
        expected = [path.name.split("_", 1)[0] for path in paths]
        for path, version in zip(paths, expected, strict=True):
            try:
                invoke([*psql, "-f", str(path)])
                invoke(psql, sql=f"insert into supabase_migrations.schema_migrations(version) values ('{version}');")
            except RuntimeError as error:
                raise RuntimeError(f"Literal replay failed at {path.name}: {error}") from None
        versions = invoke(psql, sql="select version from supabase_migrations.schema_migrations order by version;")
        if versions.splitlines() != expected:
            raise RuntimeError("Migration receipts do not match exact literal inventory")
        print(f"{len(paths)}/{len(paths)} literal migration receipts matched in fresh local PostgreSQL", flush=True)
        junit = root / "edition-choice-results.xml"
        print(invoke([sys.executable, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider",
                      f"--junitxml={junit}", "tests/test_reviewed_edition_postgres.py",
                      "tests/test_signed_geometry_batch_postgres.py",
                      "tests/test_signed_rights_bundle_postgres.py"], limit=180))
        assert_tests_ran(junit)
    finally:
        if stopping_required and (data / "postmaster.pid").exists():
            # Never remove a running cluster. Leave this unique 0700 directory on stop failure.
            invoke([str(bindir / "pg_ctl"), "-D", str(data), "-w", "-m", "fast", "stop"])
        if (data / "postmaster.pid").exists():
            raise RuntimeError(f"Private cluster not confirmed stopped; retained {root}")
        shutil.rmtree(root)
    print("9/9 real PostgreSQL regressions passed; private local cluster removed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bindir", type=Path, help="Local PostgreSQL server bin directory")
    parser.add_argument("--pg-libdir", type=Path, help="Optional trusted library directory for a private PG installation")
    args = parser.parse_args()
    if args.pg_bindir is None:
        found = shutil.which("initdb")
        if found is None:
            pg_config = shutil.which("pg_config")
            if pg_config is None:
                parser.error("Install PostgreSQL server+contrib locally or pass --pg-bindir")
            args.pg_bindir = Path(subprocess.check_output([pg_config, "--bindir"], text=True, timeout=5).strip())
        else:
            args.pg_bindir = Path(found).resolve().parent
    run(args.pg_bindir, args.pg_libdir)


if __name__ == "__main__":
    main()
