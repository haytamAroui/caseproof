"""Rehearse the isolated document-editor schema on disposable PostgreSQL.

Proves two things and claims nothing else: the generated portable half installs on a database
that has the portable prerequisites, and its guards deny the callers they must deny. The
tables below are shells and the two RPCs the editor calls downstream are stubs that raise, so
this is a guard rehearsal, not the dossier journey.

Never touches a hosted project: refuses any host other than loopback and any port but 5432.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL = ROOT / "db/isolated_test/020_document_edit_schema.sql"
DB = "caseproof_iso_doc_edit_rehearsal"

REVIEWER = "11111111-1111-4111-8111-111111111111"
STRANGER = "22222222-2222-4222-8222-222222222222"
ORG = "33333333-3333-4333-8333-333333333333"
CASE = "44444444-4444-4444-8444-444444444444"
PARENT = "55555555-5555-4555-8555-555555555555"
REQUEST = "66666666-6666-4666-8666-666666666666"
SNAPSHOT = "a" * 64
ORIGINAL = "b" * 64
COMMAND = "c" * 64
CANDIDATE = "d" * 64

PRELUDE = """
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin; end if;
end $$;
create schema if not exists auth;
create schema if not exists caseproof;

create or replace function auth.jwt() returns jsonb language sql stable as $$
  select coalesce(nullif(current_setting('request.jwt.claims', true), ''), '{}')::jsonb
$$;
create or replace function auth.uid() returns uuid language sql stable as $$
  select nullif(auth.jwt()->>'sub', '')::uuid
$$;

create table caseproof.cases (
  org_id uuid not null, id uuid not null, created_by_user uuid,
  deleted_at timestamptz, primary key (org_id, id)
);
create table caseproof.organization_members (
  org_id uuid not null, user_id uuid not null, active boolean not null default true,
  actions text[] not null default '{}', primary key (org_id, user_id)
);
create table caseproof._m1_matter_grants (
  org_id uuid not null, case_id uuid not null, user_id uuid not null,
  active boolean not null default true, role text not null,
  permissions text[] not null default '{}', primary key (org_id, case_id, user_id)
);
create table caseproof.document_versions (
  org_id uuid not null, id uuid not null, original_sha256_hex text,
  bundle_role text, media_type text, primary key (org_id, id)
);
create table caseproof.dossier_snapshots (
  org_id uuid not null, case_id uuid not null, snapshot_hash text,
  serialized jsonb
);
create table caseproof.dossier_draft_revisions (
  org_id uuid not null, case_id uuid not null, actor_id uuid not null,
  request_id uuid not null, reference_id text, command_sha256 text,
  parent_version_id uuid, parent_snapshot_hash text, original_sha256 text
);
create table caseproof.audit_events (
  org_id uuid, case_id uuid, actor_type text, actor_user_id uuid, action text,
  event_schema_version text, correlation_id uuid, input_sha256_hex text
);
create table caseproof.dossier_current_signature (org_id uuid, case_id uuid);

create or replace function caseproof.retention_write_guard() returns trigger
language plpgsql as $$ begin return new; end $$;

-- Downstream RPCs the editor calls. Stubs that raise, so reaching them proves the guards passed.
create or replace function public.caseproof_dossier(uuid, text, jsonb) returns jsonb
language plpgsql as $$ begin
  raise exception 'stub:caseproof_dossier reached' using errcode='P0001';
end $$;
create or replace function public.caseproof_dossier_draft_reserve(uuid, uuid, text, jsonb)
returns jsonb language plpgsql as $$ begin
  raise exception 'stub:draft_reserve reached' using errcode='P0001';
end $$;

insert into caseproof.cases (org_id, id, created_by_user) values
  ('%ORG%', '%CASE%', '%REVIEWER%');
insert into caseproof.organization_members (org_id, user_id, active, actions) values
  ('%ORG%', '%REVIEWER%', true,
   array['case:read','evidence:read','finding:write','review:request','draft:edit']),
  ('%ORG%', '%STRANGER%', true, array['case:read']);
insert into caseproof._m1_matter_grants (org_id, case_id, user_id, active, role, permissions) values
  ('%ORG%', '%CASE%', '%REVIEWER%', true, 'reviewer',
   array['case:read','evidence:read','evidence:upload','draft:check','review:request','draft:edit']);
""" .replace("%ORG%", ORG).replace("%CASE%", CASE).replace("%REVIEWER%", REVIEWER).replace("%STRANGER%", STRANGER)

REVIEW_CALL = f"""
select public.caseproof_dossier_document_edit_review(
  '{CASE}', '{PARENT}', '{SNAPSHOT}', '{REQUEST}',
  jsonb_build_object('original_sha256','{ORIGINAL}','command_sha256','{COMMAND}',
                     'candidate_sha256','{CANDIDATE}','rationale','correction test rationale')
);
"""
ACTIVATE_CALL = f"""
select public.caseproof_dossier_document_edit_activate(
  '{REVIEWER}', '{CASE}', '{REQUEST}', '{REQUEST}', '{COMMAND}', 1024
);
"""


def env_for(db: str) -> dict[str, str]:
    env = dict(os.environ)
    env.update(PGHOST="127.0.0.1", PGPORT="5432", PGUSER="postgres",
               PGPASSWORD="caseproof_ephemeral_ci", PGDATABASE=db)
    env.pop("PGSERVICE", None)
    env.pop("PGSERVICEFILE", None)
    env.pop("PGPASSFILE", None)
    return env


def psql(sql: str, db: str, *, expect_fail: bool = False) -> tuple[int, str]:
    proc = subprocess.run(
        ["psql", "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
        input=sql, capture_output=True, text=True, check=False, timeout=40, env=env_for(db),
    )
    out = (proc.stdout + proc.stderr).strip()
    if expect_fail and proc.returncode == 0:
        raise AssertionError(f"expected a refusal, got success: {sql.strip()[:60]}")
    if not expect_fail and proc.returncode:
        raise AssertionError(f"unexpected failure: {out[:400]}")
    return proc.returncode, out


def caller(role: str, subject: str | None, body: str) -> str:
    if subject is None and role == "authenticated":
        claims = "{}"
    elif subject is None:
        claims = '{"role":"%s"}' % role
    else:
        claims = '{"sub":"%s","role":"%s"}' % (subject, "authenticated" if role == "authenticated" else role)
    return f"set role {role};\nset request.jwt.claims = '{claims}';\n{body}"


def main() -> int:
    if env_for("postgres")["PGHOST"] != "127.0.0.1":
        raise SystemExit("refusing non-loopback host")
    psql(f"drop database if exists {DB};", "postgres")
    psql(f"create database {DB};", "postgres")
    psql(PRELUDE, DB)
    psql(SCHEMA_SQL.read_text(), DB)
    checks: list[str] = []

    # Install shape.
    _, names = psql(
        "select proname from pg_proc where proname like 'caseproof_dossier_document_edit%' "
        "or proname = 'caseproof_docx_fixture_editor_grant' order by 1;", DB)
    installed = [n for n in names.splitlines() if n.strip()]
    expected = ["caseproof_dossier_document_edit_activate",
                "caseproof_dossier_document_edit_reserve",
                "caseproof_dossier_document_edit_review",
                "caseproof_dossier_document_edit_status"]
    if installed != expected:
        raise AssertionError(f"unexpected installed functions: {installed}")
    checks.append("install: four editor RPCs present, fixture grant absent")

    # Denials.
    _, out = psql(caller("authenticated", None, REVIEW_CALL), DB, expect_fail=True)
    assert "42501" in out or "unavailable" in out, out
    checks.append("deny: no JWT subject -> 42501")

    _, out = psql(caller("authenticated", STRANGER, REVIEW_CALL), DB, expect_fail=True)
    assert "unavailable" in out, out
    checks.append("deny: authenticated non-member -> 42501")

    psql(f"update caseproof._m1_matter_grants set active=false where user_id='{REVIEWER}';", DB)
    _, out = psql(caller("authenticated", REVIEWER, REVIEW_CALL), DB, expect_fail=True)
    assert "unavailable" in out, out
    checks.append("deny: inactive matter grant -> 42501")

    psql(f"update caseproof._m1_matter_grants set active=true, "
         f"permissions=array['case:read','evidence:read'] where user_id='{REVIEWER}';", DB)
    _, out = psql(caller("authenticated", REVIEWER, REVIEW_CALL), DB, expect_fail=True)
    assert "unavailable" in out, out
    checks.append("deny: matter grant without draft:edit -> 42501")

    psql(f"update caseproof._m1_matter_grants set permissions=array['case:read','evidence:read',"
         f"'evidence:upload','draft:check','review:request','draft:edit'] "
         f"where user_id='{REVIEWER}';", DB)
    psql(f"update caseproof.organization_members set actions=array['case:read'] "
         f"where user_id='{REVIEWER}';", DB)
    _, out = psql(caller("authenticated", REVIEWER, REVIEW_CALL), DB, expect_fail=True)
    assert "unavailable" in out, out
    checks.append("deny: org membership without draft:edit -> 42501")

    psql(f"update caseproof.organization_members set "
         f"actions=array['case:read','evidence:read','finding:write','review:request','draft:edit'] "
         f"where user_id='{REVIEWER}';", DB)
    _, out = psql(caller("authenticated", REVIEWER, REVIEW_CALL), DB, expect_fail=True)
    assert "stub:caseproof_dossier reached" in out, out
    checks.append("allow: reviewer with both grants passes the guards")

    _, out = psql(caller("authenticated", REVIEWER, ACTIVATE_CALL), DB, expect_fail=True)
    # Two fences stand here: the grant is service_role only, so a user JWT is stopped by the
    # privilege itself before the in-body role check can run.
    assert "permission denied for function" in out or "trusted document activation required" in out, out
    fence = "privilege" if "permission denied" in out else "in-body role check"
    checks.append(f"deny: activation from a user JWT -> service_role only ({fence})")

    psql(f"update caseproof._m1_matter_grants set permissions=array['case:read'] "
         f"where user_id='{REVIEWER}';", DB)
    _, out = psql(caller("service_role", None, ACTIVATE_CALL), DB, expect_fail=True)
    assert "document editing permission revoked" in out, out
    checks.append("deny: activation after the actor's grant was revoked -> 42501")

    for line in checks:
        print(line)
    print("ISOLATED_DOCUMENT_EDIT_SCHEMA_REHEARSAL_PASSED")
    print("guards only; dependencies stubbed; nothing hosted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
