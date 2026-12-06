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
create table paragraph_review_rehearsal.matter (
 id uuid primary key, snapshot text not null
);
create table paragraph_review_rehearsal.access (
 matter uuid references paragraph_review_rehearsal.matter,
 actor uuid, active boolean not null, primary key(matter,actor)
);
create table paragraph_review_rehearsal.anchor (
 matter uuid references paragraph_review_rehearsal.matter,
 snapshot text, ordinal integer check (ordinal between 1 and 256),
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
 live_snapshot text;
 old paragraph_review_rehearsal.decision%rowtype;
begin
 if actor_id is null or p_request is null then
   raise exception 'unavailable' using errcode='42501';
 end if;
 select snapshot into live_snapshot from paragraph_review_rehearsal.matter
   where id=p_matter for update;
 if live_snapshot is null or not exists (
   select 1 from paragraph_review_rehearsal.access
   where matter=p_matter and actor=actor_id and active
 ) then
   raise exception 'unavailable' using errcode='42501';
 end if;
 if live_snapshot is distinct from p_snapshot or not exists (
   select 1 from paragraph_review_rehearsal.anchor
   where matter=p_matter and snapshot=p_snapshot and ordinal=p_ordinal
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
revoke all on all functions in schema paragraph_review_rehearsal from public;
grant usage on schema paragraph_review_rehearsal to authenticated;
grant execute on function paragraph_review_rehearsal.record(uuid,text,integer,uuid,text) to authenticated;
"""


def main() -> None:
    env = _env()
    matter, reviewer, outsider, operation, second, third = (str(uuid4()) for _ in range(6))
    scope = "paragraph_review_rehearsal"
    old, new = "a" * 64, "b" * 64
    _run("BEGIN;" + DDL + f"""
      insert into {scope}.matter values('{matter}','{old}');
      insert into {scope}.access values('{matter}','{reviewer}',true);
      insert into {scope}.anchor values('{matter}','{old}',1),('{matter}','{new}',1);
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
                f"begin; update {scope}.matter set snapshot='{new}' where id='{matter}';\n"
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
    assert _run(f"select snapshot from {scope}.decision where request='{operation}'", env) == old
    assert rows() == "1:1"

    _run(f"alter table {scope}.audit add constraint fixture_reject check (request <> '{second}')", env)
    call(new, second, allowed=False)
    assert rows() == "1:1"
    assert call(new, third) == "recorded"
    _run(f"begin; select id from {scope}.matter where id='{matter}' for update;"
         f"update {scope}.access set active=false where matter='{matter}'; commit;", env)
    call(new, third, allowed=False)
    assert rows() == "2:2"
    print("Disposable PostgreSQL paragraph review: stale scope, retry, and atomic audit checks passed")


if __name__ == "__main__":
    main()
