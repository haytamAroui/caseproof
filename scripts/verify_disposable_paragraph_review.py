"""PostgreSQL-only paragraph review rehearsal in the disposable dossier CI job.

Uses modeled session claims and a privately seeded anchor, never live auth or
a deployed write interface. The case row is the serialization boundary.
"""
from __future__ import annotations

import select
import subprocess
from uuid import uuid4

from scripts.verify_s2_002_database import _cmd, _env, _run

DDL = """
create schema paragraph_review_rehearsal;
revoke all on schema paragraph_review_rehearsal from public;
create table paragraph_review_rehearsal.current_scope (
 matter uuid primary key references caseproof.cases(id), snapshot text not null
);
create table paragraph_review_rehearsal.anchor (
 matter uuid references caseproof.cases(id),
 snapshot text, bundle_signature text not null, ordinal integer check (ordinal between 1 and 256),
 primary key(matter,snapshot,ordinal)
);
create table paragraph_review_rehearsal.decision (
 matter uuid, snapshot text, ordinal integer, request uuid, actor uuid not null,
 disposition text not null check (disposition in ('no_material_assertion','claim_review_required')),
 primary key(matter,request),
 foreign key(matter,snapshot,ordinal) references paragraph_review_rehearsal.anchor
);
create table paragraph_review_rehearsal.audit (
 matter uuid, request uuid, primary key(matter,request),
 foreign key(matter,request) references paragraph_review_rehearsal.decision
);
create function paragraph_review_rehearsal.record(
 p_matter uuid,p_snapshot text,p_ordinal integer,p_request uuid,p_disposition text
) returns text language plpgsql security definer set search_path='' as $$
declare
 actor_id uuid := auth.uid();
 org uuid;
 active_signature text;
 old paragraph_review_rehearsal.decision%rowtype;
begin
 if actor_id is null or p_request is null then
   raise exception 'unavailable' using errcode='42501';
 end if;
 select c.org_id into org from caseproof.cases c
   join caseproof.organization_members m
     on m.org_id=c.org_id and m.user_id=actor_id and m.active
   join caseproof._m1_matter_grants g
     on g.org_id=c.org_id and g.case_id=c.id and g.user_id=actor_id and g.active
   where c.id=p_matter and c.deleted_at is null and g.role='reviewer'
     and m.actions @> array['case:read','evidence:read','review:request']::text[]
     and g.permissions @> array['case:read','evidence:read','review:request']::text[]
   for update of c for share of m,g;
 if org is null then
   raise exception 'unavailable' using errcode='42501';
 end if;
 active_signature:=caseproof.dossier_current_signature(org,p_matter);
 if active_signature is null or not exists (
   select 1 from paragraph_review_rehearsal.current_scope
   where matter=p_matter and snapshot=p_snapshot
 ) or not exists (
   select 1 from paragraph_review_rehearsal.anchor
   where matter=p_matter and snapshot=p_snapshot and ordinal=p_ordinal
     and bundle_signature=active_signature
 ) then
   raise exception 'stale or unavailable anchor' using errcode='22023';
 end if;
 select * into old from paragraph_review_rehearsal.decision
   where matter=p_matter and request=p_request;
 if found then
   if (old.actor,old.snapshot,old.ordinal,old.disposition)
      is distinct from (actor_id,p_snapshot,p_ordinal,p_disposition) then
     raise exception 'conflicting request' using errcode='23505';
   end if;
   return 'replayed';
 end if;
 insert into paragraph_review_rehearsal.decision
   values (p_matter,p_snapshot,p_ordinal,p_request,actor_id,p_disposition);
 insert into paragraph_review_rehearsal.audit values (p_matter,p_request);
 return 'recorded';
end;
$$;
create function paragraph_review_rehearsal.read_historical(p_matter uuid,p_request uuid)
returns text language plpgsql security definer set search_path='' as $$
declare
 actor_id uuid := auth.uid();
begin
 perform c.id from caseproof.cases c
   join caseproof.organization_members m
     on m.org_id=c.org_id and m.user_id=actor_id and m.active
   join caseproof._m1_matter_grants g
     on g.org_id=c.org_id and g.case_id=c.id and g.user_id=actor_id and g.active
   where c.id=p_matter and c.deleted_at is null
     and m.actions @> array['case:read','evidence:read']::text[]
     and g.permissions @> array['case:read','evidence:read']::text[]
   for share of c,m,g;
 if not found then
   raise exception 'unavailable' using errcode='42501';
 end if;
 return (select snapshot from paragraph_review_rehearsal.decision
           where matter=p_matter and request=p_request);
end;
$$;
revoke all on all functions in schema paragraph_review_rehearsal from public;
grant usage on schema paragraph_review_rehearsal to authenticated;
grant execute on function paragraph_review_rehearsal.record(uuid,text,integer,uuid,text) to authenticated;
grant execute on function paragraph_review_rehearsal.read_historical(uuid,uuid) to authenticated;
"""


def main() -> None:
    env = _env()
    matter, reviewer, outsider, operation, second, third, org = (str(uuid4()) for _ in range(7))
    draft, exhibit, version, additional = (str(uuid4()) for _ in range(4))
    scope = "paragraph_review_rehearsal"
    old, new = "a" * 64, "b" * 64
    _run("BEGIN;" + DDL + f"""
      insert into auth.users(id,instance_id) values('{reviewer}','{org}'),('{outsider}','{org}');
      insert into caseproof.organizations(id,display_name) values('{org}','Paragraph review fixture');
      insert into caseproof.organization_members(org_id,user_id,actions) values
        ('{org}','{reviewer}',array['case:read','evidence:read','review:request']),
        ('{org}','{outsider}',array['case:read','evidence:read','review:request']);
      insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version)
        values('{matter}','{org}','{reviewer}','paragraph-fixture');
      insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions)
        values('{org}','{matter}','{reviewer}','reviewer',array['case:read','evidence:read','review:request']);
      insert into caseproof.documents(id,org_id,case_id,source_label)
        values('{draft}','{org}','{matter}','fixture Word');
      insert into caseproof.document_versions(
        id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type,bundle_role
      ) values('{version}','{org}','{draft}',1,repeat('c',64),30,
         'application/vnd.openxmlformats-officedocument.wordprocessingml.document','draft');
      insert into {scope}.current_scope values ('{matter}','{old}');
      insert into {scope}.anchor values
        ('{matter}','{old}',caseproof.dossier_current_signature('{org}','{matter}'),1);
    COMMIT;""", env)

    def call(
        snapshot: str, request: str, *, actor: str = reviewer, ordinal: int = 1,
        disposition: str = "no_material_assertion", allowed: bool = True,
    ) -> str:
        return _run(
            f"begin; set local role authenticated; set local request.jwt.claim.sub='{actor}';"
            f"select {scope}.record('{matter}','{snapshot}',{ordinal},'{request}','{disposition}'); commit;",
            env, should_pass=allowed,
        )

    def history(actor: str, *, allowed: bool = True) -> str:
        return _run(
            f"begin; set local role authenticated; set local request.jwt.claim.sub='{actor}';"
            f"select {scope}.read_historical('{matter}','{operation}'); commit;",
            env, should_pass=allowed,
        )

    def rows() -> str:
        return _run(f"select (select count(*) from {scope}.decision) || ':' || "
                    f"(select count(*) from {scope}.audit)", env)

    assert call(old, operation) == "recorded"
    assert call(old, operation) == "replayed"
    call(old, operation, actor=outsider, allowed=False)
    call(old, operation, disposition="claim_review_required", allowed=False)
    call(old, second, ordinal=2, allowed=False)
    _run(f"set role authenticated; select * from {scope}.decision", env, should_pass=False)
    assert rows() == "1:1"

    # Keep one connection open after acquiring the matter row lock. The
    # authorized retry on a separate connection must fail specifically on
    # that lock, not on permissions or the yet uncommitted replacement.
    with subprocess.Popen(
        _cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=env,
    ) as editor:
        try:
            assert editor.stdin is not None and editor.stdout is not None
            editor.stdin.write(
                f"begin; do $$ begin perform id from caseproof.cases where id='{matter}' for update; end; $$;\n"
                f"insert into caseproof.documents(id,org_id,case_id,source_label) "
                f"values('{exhibit}','{org}','{matter}','fixture exhibit');\n"
                "insert into caseproof.document_versions("
                "id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type,bundle_role"
                f") values('{additional}','{org}','{exhibit}',1,repeat('d',64),30,'application/pdf','exhibit');\n"
                f"insert into {scope}.anchor values "
                f"('{matter}','{new}',caseproof.dossier_current_signature('{org}','{matter}'),1);\n"
                f"update {scope}.current_scope set snapshot='{new}' where matter='{matter}';\n"
                "select 'paragraph_fixture_lock_held';\n"
            )
            editor.stdin.flush()
            ready, _, _ = select.select([editor.stdout], [], [], 10)
            assert ready and editor.stdout.readline().strip() == "paragraph_fixture_lock_held"
            _run(f"""
              begin; set local lock_timeout='400ms'; set local role authenticated;
              set local request.jwt.claim.sub='{reviewer}';
              do $test$
              begin
                perform {scope}.record('{matter}','{old}',1,'{operation}','no_material_assertion');
                raise exception 'retry returned without the matter lock';
              exception when lock_not_available then
                null;
              end;
              $test$;
              rollback;
            """, env)
            editor.stdin.write("commit;\n")
            editor.stdin.close()
            assert editor.wait(timeout=10) == 0
        finally:
            if editor.poll() is None:
                editor.kill()
    call(old, operation, allowed=False)
    call(old, second, allowed=False)
    assert history(reviewer) == old
    history(outsider, allowed=False)
    assert rows() == "1:1"

    _run(f"alter table {scope}.audit add constraint fixture_reject check (request <> '{second}')", env)
    call(new, second, allowed=False)
    assert rows() == "1:1"
    assert call(new, third) == "recorded"
    _run(f"begin; select id from caseproof.cases where id='{matter}' for update;"
         f"update caseproof._m1_matter_grants set active=false where case_id='{matter}' and user_id='{reviewer}'; commit;", env)
    call(new, third, allowed=False)
    history(reviewer, allowed=False)
    assert rows() == "2:2"
    print("Disposable PostgreSQL paragraph review: stale scope, retry, and atomic audit checks passed")


if __name__ == "__main__":
    main()
