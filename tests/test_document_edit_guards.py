"""Static guards on the document-editor RPCs.

The four document-editor functions live only in the dev-only migration, and the isolation
plan depends on that staying visible. These tests read the SQL as text: they fail if a
guard clause is dropped, if the fixture-grant backdoor is ever made portable, or if the
functions silently appear in supabase/migrations without anyone deciding to port them.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV_ONLY = ROOT / "docs/security/DEV_ONLY_APPLIED_DOCX_AUTH_MIGRATION_20261105081249.sql"
MIGRATIONS = sorted((ROOT / "supabase/migrations").glob("*.sql"))

RPCS = (
    "caseproof_dossier_document_edit_review",
    "caseproof_dossier_document_edit_reserve",
    "caseproof_dossier_document_edit_activate",
    "caseproof_dossier_document_edit_status",
)
FIXTURE_GRANT = "caseproof_docx_fixture_editor_grant"


def _body(sql: str, name: str) -> str:
    start = sql.index(f"create function public.{name}(")
    end = sql.index("end $$;", start)
    return sql[start:end]


def _sql() -> str:
    return DEV_ONLY.read_text()


def test_the_dev_only_file_defines_all_four_editor_rpcs():
    sql = _sql()
    for name in RPCS:
        assert f"create function public.{name}(" in sql, name


def test_no_portable_migration_defines_the_editor_rpcs():
    for path in MIGRATIONS:
        text = path.read_text()
        for name in RPCS:
            assert f"create function public.{name}(" not in text, f"{name} in {path.name}"


def test_the_fixture_grant_backdoor_is_not_portable():
    assert f"create function public.{FIXTURE_GRANT}(" in _sql()
    for path in MIGRATIONS:
        assert f"create function public.{FIXTURE_GRANT}(" not in path.read_text(), path.name


USER_RPCS = (
    "caseproof_dossier_document_edit_review",
    "caseproof_dossier_document_edit_reserve",
    "caseproof_dossier_document_edit_status",
)
SERVICE_RPC = "caseproof_dossier_document_edit_activate"


def test_user_facing_editor_rpcs_keep_the_jwt_role_guard():
    sql = _sql()
    for name in USER_RPCS:
        body = _body(sql, name)
        assert "auth.uid()" in body, name
        assert "auth.jwt()->>'role'" in body, name
        assert "'authenticated'" in body, name
        assert "is_anonymous" in body, name
        assert "errcode='42501'" in body, name


def test_activation_is_service_role_only_and_still_checks_the_actor():
    body = _body(_sql(), SERVICE_RPC)
    assert "'service_role'" in body
    assert "auth.uid()" not in body
    assert "p_actor" in body
    # revocation fence: the actor's own grants are re-read at activation time
    assert "m.user_id=p_actor" in body and "g.user_id=p_actor" in body
    assert "draft:edit" in body


def test_every_editor_rpc_keeps_org_membership_and_matter_grant_checks():
    sql = _sql()
    for name in RPCS:
        body = _body(sql, name)
        assert "caseproof.organization_members" in body, name
        assert "m.active" in body, name
        assert "caseproof._m1_matter_grants" in body, name
        assert "g.active" in body and "g.role='reviewer'" in body, name
        assert "draft:edit" in body, name


def test_editor_rpcs_are_granted_to_exactly_one_role_each():
    sql = _sql()
    expected = {**{name: "authenticated" for name in USER_RPCS}, SERVICE_RPC: "service_role"}
    for name, role in expected.items():
        body = _body(sql, name)
        after = sql[sql.index("end $$;", sql.index(f"create function public.{name}(")) :][:400]
        assert f"grant execute on function public.{name}(" in after, name
        assert f"to {role};" in after, name
        other = "service_role" if role == "authenticated" else "authenticated"
        assert f"to {other};" not in after, f"{name} also granted to {other}"
        assert body.count("security definer") == 1, name
        assert "set search_path=''" in body, name


def test_permission_whitelist_extension_fails_closed_on_unexpected_shape():
    sql = _sql()
    block = sql[sql.index("do $doc_edit_permissions$") : sql.index("$doc_edit_permissions$;")]
    assert "raise exception 'unreviewed membership permission constraint'" in block
    assert "errcode='55000'" in block
    assert re.search(r"position\('draft:edit' in org_definition\)>0", block)
    assert "drop constraint organization_members_actions_check" in block
    assert "drop constraint _m1_matter_grants_permissions_check" in block


def test_fixture_grant_is_service_only_and_run_registry_scoped():
    body = _body(_sql(), FIXTURE_GRANT)
    assert "auth.jwt()->>'role'" in body and "'service_role'" in body
    assert "caseproof._dev_journey_fixtures" in body
    assert "f.run_id=p_run and f.owner_id=p_owner" in body
    assert "for update of c" in body


RIGHTS_MIGRATION = ROOT / "supabase/migrations/20261106092710_caseproof_data_rights_ledger_shadow.sql"
ACCEPTANCE = ROOT / "db/isolated_test/acceptance_criteria.md"


def test_the_permission_value_is_already_legal_in_a_migrated_project():
    """draft:edit is permitted by the portable whitelist, so no constraint work is needed."""
    text = RIGHTS_MIGRATION.read_text()
    assert "array_remove(actions,'draft:edit') <@" in text
    assert "array_remove(permissions,'draft:edit') <@" in text


def test_the_dev_only_file_cannot_be_replayed_onto_a_migrated_project():
    """Its own guard aborts once the constraint text already names draft:edit."""
    block = _sql()[_sql().index("do $doc_edit_permissions$") : _sql().index("$doc_edit_permissions$;")]
    assert "position('draft:edit' in org_definition)>0" in block
    assert "position('draft:edit' in matter_definition)>0" in block
    assert "errcode='55000'" in block


def test_acceptance_criteria_stay_in_the_repository():
    """The isolated-test authority model must not be quietly relaxed."""
    text = ACCEPTANCE.read_text()
    for criterion in ("AC1", "AC2", "AC3", "AC4", "AC5", "AC6", "AC7"):
        assert criterion in text, criterion
    assert "the second isolated test account has no" in text.lower()
    assert "no fixture backdoor" in text.lower()
    assert "no blanket grant" in text.lower()
    assert "no guard bypass" in text.lower()


def test_the_generated_isolated_schema_is_current():
    """The committed SQL must match what the reviewed source generates, byte for byte."""
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "db/isolated_test/build_document_edit_schema.py", "--check"],
        cwd=ROOT, capture_output=True, text=True, check=False, timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
