"""Static SQL & security-boundary contract tests for Phase D (PR-DB1) migration."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20261224120000_caseproof_matter_title_and_report_order.sql"
PREV_JOURNEY = ROOT / "supabase/migrations/20261028114522_caseproof_dev_signed_pdf_docx_register_parse_manifest.sql"


def _strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def test_migration_is_forward_only_and_preserves_sealed_sources() -> None:
    sql = _strip_comments(MIGRATION.read_text(encoding="utf-8")).lower()
    assert "add column title text" in sql
    assert "caseproof._normalize_matter_title(title) is not null" in sql
    assert "title = caseproof._normalize_matter_title(title)" in sql
    assert "insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version,title)" in sql
    assert "values(v_doc,v_org,v_actor,'caseproof-dev-txt-v1',v_name);" in sql


def test_private_matters_view_preserves_invoker_and_barrier_boundary() -> None:
    sql = _strip_comments(MIGRATION.read_text(encoding="utf-8")).lower()
    assert "create or replace view public.caseproof_private_matters" in sql
    assert "security_invoker = true, security_barrier = true" in sql
    # Existing 6 columns remain in exact leading order, title & updated_at appended.
    view_select = re.search(
        r"create or replace view public\.caseproof_private_matters.*?from caseproof\.cases c;",
        sql,
        re.DOTALL,
    )
    assert view_select is not None
    cols = [
        line.strip().rstrip(",")
        for line in view_select.group(0).splitlines()
        if line.strip().startswith(("c.", "select c."))
    ]
    assert cols == [
        "select c.id as case_id",
        "c.org_id",
        "c.case_revision",
        "c.scope_version",
        "c.manifest_revision",
        "c.state",
        "c.title",
        "c.created_at",
    ]
    assert "revoke all on public.caseproof_private_matters from public, anon, authenticated, service_role;" in sql
    assert "grant select on public.caseproof_private_matters to authenticated;" in sql
    assert "has_table_privilege('anon',c.oid,'select')" in sql
    assert "has_table_privilege('authenticated',c.oid,'insert,update,delete')" in sql


def test_workspace_reports_uses_composite_desc_cursor_and_least_privilege() -> None:
    sql = _strip_comments(MIGRATION.read_text(encoding="utf-8")).lower()
    assert "create index if not exists dossier_snapshots_case_created_desc_idx" in sql
    assert "on caseproof.dossier_snapshots(org_id, case_id, created_at desc, snapshot_hash desc);" in sql
    assert "security definer set search_path=''" in sql
    assert "order by s.created_at desc, s.snapshot_hash desc limit 21" in sql
    assert "(s.created_at, s.snapshot_hash) < (v_after_ts, v_after_hash)" in sql
    assert "revoke all on function public.caseproof_workspace_reports_v2(uuid,text) from public,anon,authenticated,service_role;" in sql
    assert "grant execute on function public.caseproof_workspace_reports_v2(uuid,text) to authenticated;" in sql
    assert "grant execute on function public.caseproof_workspace_reports_v2(uuid,text) to anon" not in sql
    assert "create or replace function public.caseproof_workspace_reports(" not in sql
    assert "grant execute on function public.caseproof_workspace_reports_v2(uuid,text) to service_role" not in sql
    assert "'yyyy-mm-dd\"t\"hh24:mi:ss.us\"z\"'" in sql


def test_caseproof_dev_journey_copy_differs_only_by_title_persistence() -> None:
    prev = PREV_JOURNEY.read_text(encoding="utf-8")
    curr = MIGRATION.read_text(encoding="utf-8")
    prev_fn = re.search(
        r"create or replace function public\.caseproof_dev_journey\(.*?grant execute on function public\.caseproof_dev_journey\(text,uuid,uuid,jsonb\) to authenticated;",
        prev,
        re.DOTALL,
    )
    curr_fn = re.search(
        r"create or replace function public\.caseproof_dev_journey\(.*?grant execute on function public\.caseproof_dev_journey\(text,uuid,uuid,jsonb\) to authenticated;",
        curr,
        re.DOTALL,
    )
    assert prev_fn is not None and curr_fn is not None
    normalized_curr = (
        curr_fn.group(0)
        .replace("v_name:=caseproof._normalize_matter_title(p_data->>'name');", "v_name:=btrim(p_data->>'name');")
        .replace("if pg_catalog.jsonb_typeof(p_data->'name') is distinct from 'string' or v_name is null",
                 "if v_name is null or length(v_name) not between 1 and 160")
        .replace(
            "insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version,title)\n"
            "   values(v_doc,v_org,v_actor,'caseproof-dev-txt-v1',v_name);",
            "insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version)\n"
            "   values(v_doc,v_org,v_actor,'caseproof-dev-txt-v1');",
        )
    )
    assert normalized_curr == prev_fn.group(0)
