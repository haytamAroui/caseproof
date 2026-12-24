"""Real isolated PostgreSQL v1/v2 replay, authorization and exact keyset tests. Not genuine Auth."""
import json
from pathlib import Path
from uuid import uuid4

from scripts.verify_retention_disposable import main as install
from scripts.verify_s2_002_database import _env, _run


def main():
    owner, guest, foreign, org, org2, legacy, brief = (str(uuid4()) for _ in range(7))
    env = _env()
    before = {}

    title_migration = "20261224120000_caseproof_matter_title_and_report_order.sql"

    def before_title(current_env, path):
        assert path.name == title_migration
        # This row must genuinely predate the title column, even when later
        # migrations are appended to the full disposable installation.
        assert _run("select not exists(select 1 from information_schema.columns "
                    "where table_schema='caseproof' and table_name='cases' and column_name='title')",
                    current_env) == 't'
        _run(f"""
insert into auth.users(id,instance_id) values('{owner}','{org}'),('{guest}','{org}'),('{foreign}','{org2}');
insert into caseproof.organizations(id,display_name) values('{org}','F1 synthetic'),('{org2}','Foreign');
insert into caseproof.organization_members(org_id,user_id,actions) values
 ('{org}','{owner}',array['case:create','case:read','evidence:read']),('{org}','{guest}',array['case:read','evidence:read']),
 ('{org2}','{foreign}',array['case:read','evidence:read']);
insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version)
 values('{legacy}','{org}','{owner}','f1-test');
insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions)
 values('{org}','{legacy}','{owner}','reviewer',array['case:read','evidence:read']);
""", current_env)
        before["legacy_rpc"] = _run("select pg_get_functiondef('public.caseproof_workspace_reports(uuid,text)'::regprocedure)", current_env)
        before["created"] = _run(f"select created_at from caseproof.cases where id='{legacy}'", current_env)

    install(before_migration=(title_migration, before_title))
    # The named hook is not a replay stop condition: the additive recovery
    # migration must have been applied too.
    assert _run("select count(*) from supabase_migrations.schema_migrations "
                "where version in ('20261224120000','20261224213000')", env) == '2'
    assert Path('db/proposals/PIV-F1_workspace_report_catalog.sql').read_bytes() == Path('supabase/migrations/20261101205446_workspace_f1_report_catalog.sql').read_bytes()
    assert _run("select pg_get_functiondef('public.caseproof_workspace_reports(uuid,text)'::regprocedure)", env) == before["legacy_rpc"]
    assert _run(f"select title is null from caseproof.cases where id='{legacy}'", env) == "t"
    assert _run(f"select created_at from caseproof.cases where id='{legacy}'", env) == before["created"]
    assert _run("select to_regprocedure('public.caseproof_workspace_reports_v2(uuid,text)') is not null", env) == 't'

    def actor(sql, user=owner, succeeds=True, role='authenticated', anonymous=False):
        return _run(f"begin; set local role {role}; set local request.jwt.claim.sub='{user}';"
                    f"set local request.jwt.claims='{{\"role\":\"{role}\",\"is_anonymous\":{str(anonymous).lower()}}}';"
                    f"{sql};commit;", env, should_pass=succeeds)

    def create(name, succeeds=True):
        data = json.dumps({"org_id":org,"name":name}, ensure_ascii=True)
        return actor(f"select public.caseproof_dev_journey('create',null,'{uuid4()}',$payload${data}$payload$::jsonb)", succeeds=succeeds)

    # Real signed-RPC invocation against the wholly disposable role/claim simulation.
    for bad in ("", " ", "\t", "\u00a0", "\u2007\u202f", "x\t", "x\r", "x\u0085", "\u200b",
                "\u202etitle", "\ufeffTitle", "x"*161, 17):
        create(bad, succeeds=False)
    canonical = "Dossier Dupont\u202f- zaak Van den Berg"
    result = json.loads(create("\u00a0"+canonical+"\u3000"))
    case = result["case_id"]
    assert result["name"] == canonical

    def title(user=owner, succeeds=True, role="authenticated"):
        return actor(f"select title from public.caseproof_private_matters where case_id='{case}'",
                     user=user,succeeds=succeeds,role=role)

    assert title() == canonical
    assert title(user=guest) == ""
    assert title(user=foreign) == ""
    title(role="anon",succeeds=False)
    title(role="service_role",succeeds=False)
    actor(f"update public.caseproof_private_matters set title='forged' where case_id='{case}'", succeeds=False)
    _run(f"update caseproof.cases set title=E'\\t' where id='{case}'",env,should_pass=False)
    _run(f"update caseproof.cases set title=U&'\\00A0' where id='{case}'",env,should_pass=False)
    assert title() == canonical

    def read(user=owner, after=None, succeeds=True, role='authenticated', anonymous=False, legacy_order=False):
        cursor = "null" if after is None else "'" + after + "'"
        rpc = "caseproof_workspace_reports" if legacy_order else "caseproof_workspace_reports_v2"
        return actor(f"select public.{rpc}('{case}',{cursor})",user=user,succeeds=succeeds,
                     role=role,anonymous=anonymous)

    assert json.loads(read())['reports'] == []
    # Ascending hash and DESC timestamp disagree; tie straddles the page boundary.
    # Insertion order intentionally scrambled, expected order independently derived.
    records = [(f"{i:064x}", f"2026-12-24T11:00:{59-i:02d}.123456Z") for i in range(36)]
    tied = "2026-12-24T11:00:39.123457Z"
    records[18] = (records[18][0], tied)
    records[19] = (records[19][0], tied)
    records[20] = (records[20][0], tied)
    records[21] = (records[21][0], "2026-12-24T11:00:39.123456Z")
    expected = sorted(((timestamp,digest) for digest,timestamp in records),reverse=True)
    for digest, timestamp in records[::2]+records[1::2]:
        _run(f"insert into caseproof.dossier_snapshots(org_id,case_id,snapshot_hash,bundle_signature,serialized,created_at)"
             f"values('{org}','{case}','{digest}',repeat('a',64),'{{\"brief_id\":\"{brief}\"}}','{timestamp}');", env)
    first = json.loads(read())
    assert first["schema"] == "caseproof-workspace-reports-v2"
    assert [(r["created_at"],r["snapshot_hash"]) for r in first["reports"]] == expected[:20]
    assert first["next_cursor"] == "_".join(expected[19])
    second = json.loads(read(after=first["next_cursor"]))
    assert [(r["created_at"],r["snapshot_hash"]) for r in second["reports"]] == expected[20:]
    assert second["next_cursor"] is None
    old = json.loads(read(legacy_order=True))
    assert old["schema"] == "caseproof-workspace-reports-v1"
    assert [r["snapshot_hash"] for r in old["reports"]] == sorted(d for d,_ in records)[:20]
    old_second = json.loads(read(after=old["next_cursor"],legacy_order=True))
    assert [r["snapshot_hash"] for r in old_second["reports"]] == sorted(d for d,_ in records)[20:]
    read(after=old["next_cursor"],succeeds=False)
    for bad in ("not-a-hash","2026-02-30T00:00:00.000000Z_"+"a"*64,"2026-12-24T24:00:00.000000Z_"+"a"*64):
        read(after=bad,succeeds=False)
    for user in (guest, foreign):
        read(user=user, succeeds=False)
    read(role='anon', succeeds=False)
    read(role='service_role', succeeds=False)
    read(anonymous=True, succeeds=False)
    _run(f"update caseproof._m1_matter_grants set active=false where case_id='{case}'", env)
    read(succeeds=False)
    assert title() == ""
    _run(f"update caseproof._m1_matter_grants set active=true where case_id='{case}'; update caseproof.organization_members set active=false where user_id='{owner}'", env)
    read(succeeds=False)
    assert title() == ""
    _run(f"update caseproof.organization_members set active=true where user_id='{owner}'; update caseproof.cases set deleted_at=now() where id='{case}'", env)
    read(succeeds=False)
    assert title() == ""
    _run(f"begin;set local role authenticated;select * from caseproof.dossier_snapshots where case_id='{case}';commit;", env, should_pass=False)
    print('F1_POSTGRES_CATALOG_PAGING_FOREIGN_UNGRANTED_REVOKED_DELETED_ANONYMOUS_DENIAL_PASSED')
    print('F1_POSTGRES_V1_COMPAT_V2_MICROSECOND_TIE_UNICODE_TITLE_HISTORY_PASSED')


if __name__ == '__main__':
    main()
