-- One private journal per trusted synthetic validation environment.
-- No login, credentials, membership grants, public RPCs or browser access.
begin;
create role caseproof_luna_runtime nologin nocreatedb nocreaterole noinherit;
create schema caseproof_luna;
revoke all on schema caseproof_luna from public;
grant usage on schema caseproof_luna to caseproof_luna_runtime;

create table caseproof_luna.ledger_identity (
    slot integer primary key check (slot = 1), key_id text not null
);
create table caseproof_luna.review_run (
    k text primary key, policy text not null, owner text not null, started bigint not null,
    status text not null, body bytea
);
create index review_run_expiry on caseproof_luna.review_run(started) where body is not null;
create table caseproof_luna.spend (
    k text not null, stage text not null, n integer not null check (n > 0), primary key(k, stage)
);
create function caseproof_luna.guard_spend() returns trigger
language plpgsql security invoker set search_path = pg_catalog as $guard$
begin
    if (tg_op = 'UPDATE' and new.n <> old.n + 1)
       or (tg_op = 'INSERT' and new.n <> 1)
       or (new.k = 'synthetic-fr-nl-267-v1' and new.stage = 'attempt' and new.n > 12) then
        raise exception 'invalid ledger increment' using errcode = '23514';
    end if;
    return new;
end;
$guard$;
revoke all on function caseproof_luna.guard_spend() from public;
create trigger guard_spend before insert or update on caseproof_luna.spend
    for each row execute function caseproof_luna.guard_spend();
create table caseproof_luna.content_grant (
    k text primary key, scope text not null, issued double precision not null,
    expires double precision not null, revoked double precision, terms text not null,
    token text not null, run_key text not null, check (expires > issued)
);
create index content_grant_scope on caseproof_luna.content_grant(scope);
create index content_grant_expiry on caseproof_luna.content_grant(expires);
create table caseproof_luna.content_grant_event (
    k text not null, observed double precision not null,
    action text not null check (action in ('grant','revoke')), terms text not null
);
create index content_grant_event_date on caseproof_luna.content_grant_event(observed);

revoke all on all tables in schema caseproof_luna from public;
do $private$
declare principal text;
begin
    foreach principal in array array['anon','authenticated','service_role','authenticator'] loop
        if exists (select 1 from pg_roles where rolname = principal) then
            execute format('revoke all on schema caseproof_luna from %I', principal);
            execute format('revoke all on all tables in schema caseproof_luna from %I', principal);
        end if;
    end loop;
end;
$private$;
alter table caseproof_luna.ledger_identity enable row level security;
alter table caseproof_luna.ledger_identity force row level security;
create policy journal_worker on caseproof_luna.ledger_identity
    to caseproof_luna_runtime using (true) with check (true);
alter table caseproof_luna.review_run enable row level security;
alter table caseproof_luna.review_run force row level security;
create policy journal_worker on caseproof_luna.review_run
    to caseproof_luna_runtime using (true) with check (true);
alter table caseproof_luna.spend enable row level security;
alter table caseproof_luna.spend force row level security;
create policy journal_worker on caseproof_luna.spend
    to caseproof_luna_runtime using (true) with check (true);
alter table caseproof_luna.content_grant enable row level security;
alter table caseproof_luna.content_grant force row level security;
create policy journal_worker on caseproof_luna.content_grant
    to caseproof_luna_runtime using (true) with check (true);
alter table caseproof_luna.content_grant_event enable row level security;
alter table caseproof_luna.content_grant_event force row level security;
create policy journal_worker on caseproof_luna.content_grant_event
    to caseproof_luna_runtime using (true) with check (true);
grant select, insert on caseproof_luna.ledger_identity to caseproof_luna_runtime;
grant select, insert, update(status, body) on caseproof_luna.review_run to caseproof_luna_runtime;
grant select, insert, update(n) on caseproof_luna.spend to caseproof_luna_runtime;
grant select, insert, delete, update(issued, expires, revoked, terms, token, run_key)
    on caseproof_luna.content_grant to caseproof_luna_runtime;
grant insert, select(observed), delete on caseproof_luna.content_grant_event to caseproof_luna_runtime;
commit;
