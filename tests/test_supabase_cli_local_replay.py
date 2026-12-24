"""A real Supabase CLI probe must never reach hosted databases."""
from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from scripts.probe_supabase_cli_local import (
    PASS_STATUS,
    assert_offline_cli_environment,
    error_category,
    execute,
    first_failing_file,
    isolate_local_service_ports,
)


def test_cli_probe_requires_isolated_ci() -> None:
    with pytest.raises(RuntimeError, match="GitHub Actions"):
        assert_offline_cli_environment({"CI": "true"})
    assert_offline_cli_environment({"CI": "true", "GITHUB_ACTIONS": "true"})


def test_remote_credentials_and_routing_are_rejected() -> None:
    clean = {"CI": "true", "GITHUB_ACTIONS": "true"}
    for key in ("SUPABASE_ACCESS_TOKEN", "SUPABASE_DB_PASSWORD", "DATABASE_URL",
                "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        with pytest.raises(RuntimeError, match="forbidden"):
            assert_offline_cli_environment(clean | {key: "unsafe"})


def test_hosted_cli_commands_are_blocked_before_execution(tmp_path: Path) -> None:
    for args in (
        ["supabase", "db", "reset", "--linked"],
        ["supabase", "db", "reset", "--remote"],
        ["supabase", "db", "reset", "--db-url", "fake"],
        ["supabase", "migration", "repair"],
    ):
        with pytest.raises(RuntimeError, match="forbidden"):
            execute(args, tmp_path, {}, 1)


def test_error_output_extracts_exact_failing_filename() -> None:
    sample_failure = "20261030140500_m05_ocr_sidecar_cleanup_fk.sql"
    output = (
        "Applying migration 20261030140000_caseproof_phase3_private_ocr_geometry.sql...\n"
        f"Applying migration {sample_failure}...\n"
        "ERROR: relation caseproof.ocr_geometry_sidecars does not exist\n"
    )
    assert first_failing_file(output) == sample_failure
    assert error_category(output) == "MISSING_DATABASE_OBJECT"


def test_generated_config_uses_distinct_ports_without_touching_other_settings(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config.toml"
    original = (
        '[api]\nport = 54321 # gateway\n[db]\nport = 54322\nshadow_port = 54320\n'
        '[inbucket]\nport = 54324\n# smtp_port = 54325\n'
        '[auth]\nsite_url = "http://127.0.0.1:3000"\nenabled = true\n'
    )
    config.write_text(original, encoding="utf-8")
    isolate_local_service_ports(config)
    result = config.read_text(encoding="utf-8")
    parsed = tomllib.loads(result)
    ports = [parsed["api"]["port"], parsed["db"]["port"], parsed["db"]["shadow_port"],
             parsed["inbucket"]["port"]]
    assert len(set(ports)) == 4
    assert all(1024 < port < 65536 for port in ports)
    assert parsed["auth"] == tomllib.loads(original)["auth"]
    assert "# gateway" in result
    assert "# smtp_port = 54325" in result


def test_only_local_version_pinned_workflow_is_allowed() -> None:
    workflow = (Path(__file__).resolve().parents[1] /
                ".github/workflows/supabase-cli-local-replay.yml").read_text()
    assert "supabase/setup-cli@v1" in workflow
    assert "version: 3.1.0" in workflow
    assert "secrets." not in workflow
    assert "pull_request:" in workflow
    source = (Path(__file__).resolve().parents[1] /
              "scripts/probe_supabase_cli_local.py").read_text()
    assert '["supabase", "db", "reset", "--local", "--no-seed"]' in source
    assert PASS_STATUS == "CLI_NATURAL_ORDER_FRESH_INSTALL_PASSED"
    assert '"CLI_NATURAL_ORDER_APPLY_MISMATCH"' in source
    assert '"remote_operation": False' in source
    assert '"upgrade_path_verified": False' in source
    assert '"live_database_modified": False' in source


def test_run_probe_verifies_exact_natural_order_and_fails_closed_on_apply_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess
    from types import SimpleNamespace

    from scripts import probe_supabase_cli_local as probe
    from scripts.audit_migration_inventory import MIGRATIONS

    expected_names = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    monkeypatch.setattr(probe, "os", SimpleNamespace(environ={"CI": "true", "GITHUB_ACTIONS": "true"}))
    monkeypatch.setattr(
        probe.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            ["supabase", "--version"], 0, probe.CLI_VERSION, ""
        ),
    )

    def make_execute(apply_names: list[str]):
        def _exec(args, workdir, env, timeout):
            if args[:2] == ["supabase", "init"]:
                cfg = workdir / "supabase" / "config.toml"
                cfg.parent.mkdir(parents=True, exist_ok=True)
                cfg.write_text("[api]\nport = 54321\n[db]\nport = 54322\n", encoding="utf-8")
                return subprocess.CompletedProcess(args, 0, "", "")
            if args[:3] == ["supabase", "db", "reset"]:
                stdout = "\n".join(f"Applying migration {n}..." for n in apply_names)
                return subprocess.CompletedProcess(args, 0, stdout, "")
            return subprocess.CompletedProcess(args, 0, "", "")
        return _exec

    monkeypatch.setattr(probe, "execute", make_execute(expected_names))
    ok = probe.run_probe()
    assert ok["status"] == PASS_STATUS
    assert ok["applied_count"] == len(expected_names) == 86
    assert ok["fresh_install_verified"] is True
    assert ok["live_database_modified"] is False

    # Missing or reordered migration must never silently pass.
    monkeypatch.setattr(probe, "execute", make_execute(expected_names[:-1]))
    mismatch = probe.run_probe()
    assert mismatch["status"] == "CLI_NATURAL_ORDER_APPLY_MISMATCH"
    assert mismatch["fresh_install_verified"] is False

    monkeypatch.setattr(probe, "execute", make_execute(list(reversed(expected_names))))
    reordered = probe.run_probe()
    assert reordered["status"] == "CLI_NATURAL_ORDER_APPLY_MISMATCH"
    assert reordered["fresh_install_verified"] is False
