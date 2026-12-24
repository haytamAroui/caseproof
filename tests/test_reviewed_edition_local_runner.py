"""Guards for the one-command offline regression runner; no database needed."""
from pathlib import Path

import pytest

from scripts.run_reviewed_edition_postgres import TESTS, assert_tests_ran, child_environment, literal_paths


def test_literal_inventory_and_no_remote_environment_inheritance(monkeypatch, tmp_path):
    for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS", "PGSERVICEFILE", "PGPASSWORD", "DATABASE_URL",
                 "LD_PRELOAD", "CASEPROOF_REQUESTY_EU_KEY", "SUPABASE_SERVICE_ROLE_KEY", "PYTEST_ADDOPTS"):
        monkeypatch.setenv(name, "must_not_be_inherited")
    clean = child_environment(tmp_path, Path("/usr/bin"), None)
    assert "must_not_be_inherited" not in clean.values()
    assert clean["PGHOST"] == str(tmp_path / "socket") and clean["HOME"] == str(tmp_path)
    assert clean["PGPORT"] == "56427" and clean["PGDATABASE"] == "caseproof_302_synthetic"
    assert len(literal_paths()) == 87


@pytest.mark.parametrize("extra", ["<skipped/>", "<error/>", "<failure/>"])
def test_false_green_on_skipped_failed_or_missing_case_is_rejected(tmp_path, extra):
    junit = tmp_path / "junit.xml"
    junit.write_text("<testsuite/>", encoding="utf-8")
    with pytest.raises(RuntimeError):
        assert_tests_ran(junit)
    cases = "".join(f'<testcase name="{name}"/>' for name in TESTS)
    junit.write_text("<testsuite>" + cases + "</testsuite>", encoding="utf-8")
    assert_tests_ran(junit)
    junit.write_text("<testsuite>" + cases.replace('"/>', '">' + extra + "</testcase>", 1)
                     + "</testsuite>", encoding="utf-8")
    with pytest.raises(RuntimeError):
        assert_tests_ran(junit)
