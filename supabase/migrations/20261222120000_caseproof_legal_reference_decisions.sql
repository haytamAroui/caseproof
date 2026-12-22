-- Allow signed human review decisions for both exhibit references (ref-0001..ref-99999)
-- and pinned legal-corpus findings (law-<64-hex>) stored in caseproof._phase4_reference_decisions.
-- Forward-only schema constraint relaxation; RLS, grants, triggers, and RPC checks remain unchanged.
do $$
declare
  v_name text;
begin
  for v_name in
    select c.conname
    from pg_catalog.pg_constraint c
    join pg_catalog.pg_class t on t.oid = c.conrelid
    join pg_catalog.pg_namespace n on n.oid = t.relnamespace
    where n.nspname = 'caseproof'
      and t.relname = '_phase4_reference_decisions'
      and c.contype = 'c'
      and c.conkey = array[(
        select a.attnum
        from pg_catalog.pg_attribute a
        where a.attrelid = t.oid
          and a.attname = 'reference_id'
          and not a.attisdropped
      )]
      and (
        c.conname = '_phase4_reference_decisions_reference_id_check'
        or strpos(
          pg_catalog.pg_get_constraintdef(c.oid),
          'reference_id ~ ''^ref-[0-9]{4}$'''
        ) > 0
      )
  loop
    execute format(
      'alter table caseproof._phase4_reference_decisions drop constraint %I',
      v_name
    );
  end loop;
end $$;

alter table caseproof._phase4_reference_decisions
  add constraint _phase4_reference_decisions_reference_id_check
  check (reference_id ~ '^(ref-[0-9]{4,5}|law-[0-9a-f]{64})$')
  not valid;

alter table caseproof._phase4_reference_decisions
  validate constraint _phase4_reference_decisions_reference_id_check;
