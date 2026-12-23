-- Local candidate, never auto-applied. The authenticated reviewer selects one
-- specific offered text; this is not a legal applicability or publication decision.
begin;

create table caseproof.reviewed_edition_choices (
  seq bigint generated always as identity primary key,
  org_id uuid not null, case_id uuid not null, brief_id uuid not null, actor_id uuid not null,
  request_id uuid not null, bundle_signature text not null, confirmation_id uuid,
  parent_hash text not null check(parent_hash ~ '^[0-9a-f]{64}$'),
  child_hash text not null check(child_hash ~ '^[0-9a-f]{64}$' and child_hash<>parent_hash),
  receipt jsonb not null, created_at timestamptz not null default clock_timestamp(),
  unique(org_id,case_id,request_id), unique(org_id,case_id,parent_hash), unique(org_id,case_id,child_hash),
  foreign key(org_id,case_id) references caseproof.cases(org_id,id) on delete cascade
);
create index reviewed_edition_scope on caseproof.reviewed_edition_choices(org_id,case_id,brief_id,bundle_signature,confirmation_id,seq desc);
alter table caseproof.reviewed_edition_choices enable row level security;
alter table caseproof.reviewed_edition_choices force row level security;
revoke all on caseproof.reviewed_edition_choices from public,anon,authenticated,service_role;
create trigger retention_write_guard before insert or update on caseproof.reviewed_edition_choices
 for each row execute function caseproof.retention_write_guard();

-- Keep the existing function private. Do not copy its changing rights/inventory
-- logic, and do not leave a second browser-accessible legacy writer.
alter function public.caseproof_dossier(uuid,text,jsonb) set schema caseproof;
alter function caseproof.caseproof_dossier(uuid,text,jsonb) rename to _dossier_before_edition_choice;
revoke all on function caseproof._dossier_before_edition_choice(uuid,text,jsonb) from public,anon,authenticated,service_role;

create function caseproof._edition_head(o uuid,c uuid,b uuid,sig text,conf uuid)
returns text language sql stable set search_path='' as $$
 select child_hash from caseproof.reviewed_edition_choices
 where org_id=o and case_id=c and brief_id=b and bundle_signature=sig
 and confirmation_id is not distinct from conf order by seq desc limit 1
$$;
revoke all on function caseproof._edition_head(uuid,uuid,uuid,text,uuid) from public,anon,authenticated,service_role;

create function public.caseproof_dossier(p_case uuid,p_action text,p_data jsonb default '{}'::jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare ctx jsonb; o uuid; head text; b uuid; report jsonb; s caseproof.dossier_snapshots%rowtype;
begin
 -- This checks live grants and obtains the same case lock as commit().
 ctx:=caseproof._dossier_before_edition_choice(p_case,'context','{}'::jsonb);
 select org_id into strict o from caseproof.cases where id=p_case;
 if p_action='context' then
   select brief_id,child_hash into b,head from caseproof.reviewed_edition_choices
    where org_id=o and case_id=p_case and bundle_signature=ctx->>'bundle_signature'
    and confirmation_id is not distinct from (ctx#>>'{confirmation,request_id}')::uuid order by seq desc limit 1;
   if head is not null then ctx:=ctx||jsonb_build_object('edition_selection_head',jsonb_build_object('brief_id',b,'snapshot_hash',head)); end if;
   return ctx;
 elsif p_action='snapshot' then
   report:=(p_data->>'serialized')::jsonb;
   if report ?| array['legal_edition_choice','legal_edition_bindings'] then
      raise exception 'use reviewed edition commit' using errcode='42501';
   end if;
   b:=(report->>'brief_id')::uuid;
 elsif p_action in ('review','decisions') then
   select * into s from caseproof.dossier_snapshots where org_id=o and case_id=p_case and snapshot_hash=p_data->>'snapshot_hash';
   b:=(s.serialized::jsonb->>'brief_id')::uuid;
 elsif p_action<>'confirm' or p_action is null then raise exception 'unknown dossier action' using errcode='42501';
 end if;
 head:=caseproof._edition_head(o,p_case,b,ctx->>'bundle_signature',(ctx#>>'{confirmation,request_id}')::uuid);
 if head is not null and head is distinct from p_data->>'snapshot_hash' then
   raise exception 'stale snapshot' using errcode='23505';
 end if;
 return caseproof._dossier_before_edition_choice(p_case,p_action,p_data);
end $$;
revoke all on function public.caseproof_dossier(uuid,text,jsonb) from public,anon,authenticated,service_role;
grant execute on function public.caseproof_dossier(uuid,text,jsonb) to authenticated;

create function public.caseproof_edition_review_authorize(p_case uuid)
returns jsonb language plpgsql stable security definer set search_path='' as $$
begin
 if auth.uid() is null or coalesce(auth.jwt()->>'role','')<>'authenticated'
 or coalesce(auth.jwt()->>'is_anonymous','false')='true' or not exists(
 select 1 from caseproof.cases c join caseproof.organization_members m on m.org_id=c.org_id
 and m.user_id=auth.uid() and m.active and m.actions @> array['case:read','evidence:read','review:request']::text[]
 join caseproof._m1_matter_grants g on g.org_id=c.org_id and g.case_id=c.id and g.user_id=auth.uid()
 and g.active and g.role='reviewer' and g.permissions @> array['case:read','evidence:read','review:request']::text[]
 where c.id=p_case and c.deleted_at is null)
 then raise exception 'reviewer unavailable' using errcode='42501'; end if;
 return jsonb_build_object('authorized',true);
end $$;
revoke all on function public.caseproof_edition_review_authorize(uuid) from public,anon,authenticated,service_role;
grant execute on function public.caseproof_edition_review_authorize(uuid) to authenticated;

create function public.caseproof_reviewed_edition_commit(
 p_actor uuid,p_case uuid,p_brief uuid,p_request uuid,p_parent text,p_child text,p_serial text)
returns jsonb language plpgsql security definer set search_path='' as $$
declare o uuid; s caseproof.dossier_snapshots%rowtype; entry caseproof.reviewed_edition_choices%rowtype;
 parent jsonb; child jsonb; choice jsonb; rid text; oldrow jsonb; newrow jsonb; sig text; conf uuid; head text;
begin
 if coalesce(auth.jwt()->>'role','')<>'service_role' or p_actor is null or p_request is null
 or p_parent is null or p_parent !~ '^[a-f0-9]{64}$' or p_child is null or p_child !~ '^[a-f0-9]{64}$'
 or p_parent=p_child or p_serial is null or octet_length(p_serial)>7500000
 or encode(sha256(convert_to(p_serial,'UTF8')),'hex')<>p_child then
   raise exception 'trusted, bound edition selection required' using errcode='42501'; end if;
 select c.org_id into o from caseproof.cases c
 join caseproof.organization_members m on m.org_id=c.org_id and m.user_id=p_actor and m.active
 and m.actions @> array['case:read','evidence:read','review:request']::text[]
 join caseproof._m1_matter_grants g on g.org_id=c.org_id and g.case_id=c.id and g.user_id=p_actor and g.active
 and g.role='reviewer' and g.permissions @> array['case:read','evidence:read','review:request']::text[]
 where c.id=p_case and c.deleted_at is null for update of c for share of m,g;
 if o is null then raise exception 'reviewer unavailable' using errcode='42501'; end if;
 select * into s from caseproof.dossier_snapshots where org_id=o and case_id=p_case and snapshot_hash=p_parent;
 sig:=caseproof.dossier_current_signature(o,p_case);
 select request_id into conf from caseproof.dossier_confirmations where org_id=o and case_id=p_case and bundle_signature=sig
 order by created_at desc,request_id desc limit 1;
 if s.serialized is null or sig is null or sig is distinct from s.bundle_signature
 or conf is distinct from s.confirmation_id or s.serialized::jsonb->>'brief_id' is distinct from p_brief::text
 then raise exception 'stale snapshot' using errcode='23505'; end if;
 parent:=s.serialized::jsonb;
 if (select enabled from caseproof._rights_enforcement_control where singleton=true) is distinct from false then
   perform caseproof._rights_require_bundle(o,p_case,parent->'sources','process');
 end if;
 child:=p_serial::jsonb; choice:=child->'legal_edition_choice'; rid:=choice->>'reference_id';
 if rid is null or rid !~ '^law-[a-f0-9]{64}$'
 or choice->>'catalog_sha256' is null or choice->>'catalog_sha256' !~ '^[a-f0-9]{64}$'
 or choice->>'edition_id' is null or length(choice->>'edition_id') not between 1 and 160
 or choice->>'actor_id' is distinct from p_actor::text or choice->>'request_id' is distinct from p_request::text
 or choice->>'parent_snapshot_hash' is distinct from p_parent
 or child->>'server_receipt' is null or child->>'server_receipt' !~ '^[a-f0-9]{64}$'
 or (child-array['server_receipt','legal_check','findings','legal_edition_choice','legal_edition_bindings'])
 is distinct from (parent-array['server_receipt','legal_check','findings','legal_edition_choice','legal_edition_bindings'])
 or ((child->'legal_check')-'rows'::text) is distinct from ((parent->'legal_check')-'rows'::text)
 or child->'legal_edition_bindings' is distinct from (coalesce(parent->'legal_edition_bindings','{}'::jsonb)||jsonb_build_object(rid,choice))
 then raise exception 'invalid edition scope' using errcode='42501'; end if;
 select x into strict oldrow from jsonb_array_elements(parent#>'{legal_check,rows}') x where x->>'reference_id'=rid;
 select x into strict newrow from jsonb_array_elements(child#>'{legal_check,rows}') x where x->>'reference_id'=rid;
 if oldrow#>>'{edition_resolution,reason}' is distinct from 'edition_choice_required'
 or oldrow#>'{edition_resolution,candidate_ids}' is distinct from jsonb_build_array(choice->>'edition_id')
 or oldrow#>>'{edition_resolution,catalog_sha256}' is distinct from choice->>'catalog_sha256'
 or newrow#>>'{edition_resolution,selected_edition_id}' is distinct from choice->>'edition_id'
 or newrow#>>'{edition_resolution,catalog_sha256}' is distinct from choice->>'catalog_sha256'
 or newrow#>>'{edition_resolution,state}' is distinct from 'pinned_text'
 or newrow#>>'{edition_resolution,applicability}' is distinct from 'human_review_required'
 then raise exception 'unapproved edition choice' using errcode='42501'; end if;
 -- Enforce exact sibling/order preservation in both frozen arrays.
 if (select jsonb_agg(case when x->>'reference_id'=rid then to_jsonb(rid) else x end order by n)
     from jsonb_array_elements(parent#>'{legal_check,rows}') with ordinality t(x,n)) is distinct from
    (select jsonb_agg(case when x->>'reference_id'=rid then to_jsonb(rid) else x end order by n)
     from jsonb_array_elements(child#>'{legal_check,rows}') with ordinality t(x,n))
 or (select jsonb_agg(case when x->>'reference_id'=rid then to_jsonb(rid) else x end order by n)
     from jsonb_array_elements(parent->'findings') with ordinality t(x,n)) is distinct from
    (select jsonb_agg(case when x->>'reference_id'=rid then to_jsonb(rid) else x end order by n)
     from jsonb_array_elements(child->'findings') with ordinality t(x,n))
 then raise exception 'sibling modification refused' using errcode='42501'; end if;
 select * into entry from caseproof.reviewed_edition_choices where org_id=o and case_id=p_case and request_id=p_request;
 head:=caseproof._edition_head(o,p_case,p_brief,sig,conf);
 if entry.request_id is not null then
   if entry.actor_id<>p_actor or entry.parent_hash<>p_parent or entry.child_hash<>p_child then
    raise exception 'edition replay conflict' using errcode='23505'; end if;
   if head is distinct from p_child then raise exception 'stale snapshot' using errcode='23505'; end if;
   return entry.receipt;
 end if;
 if head is null then
   select snapshot_hash into head from caseproof.dossier_snapshots where org_id=o and case_id=p_case
    and bundle_signature=sig and confirmation_id is not distinct from conf and serialized::jsonb->>'brief_id'=p_brief::text
    order by created_at desc,snapshot_hash desc limit 1;
 end if;
 if head is distinct from p_parent then raise exception 'stale snapshot' using errcode='23505'; end if;
 -- The existing snapshot rights/retention triggers execute in this transaction;
 -- no staged child or pointer can survive an error.
 insert into caseproof.dossier_snapshots(org_id,case_id,snapshot_hash,bundle_signature,confirmation_id,serialized)
 values(o,p_case,p_child,sig,conf,p_serial);
 choice:=choice||jsonb_build_object('snapshot_hash',p_child);
 insert into caseproof.reviewed_edition_choices(org_id,case_id,brief_id,actor_id,request_id,bundle_signature,confirmation_id,parent_hash,child_hash,receipt)
 values(o,p_case,p_brief,p_actor,p_request,sig,conf,p_parent,p_child,choice);
 return choice;
end $$;
revoke all on function public.caseproof_reviewed_edition_commit(uuid,uuid,uuid,uuid,text,text,text) from public,anon,authenticated,service_role;
grant execute on function public.caseproof_reviewed_edition_commit(uuid,uuid,uuid,uuid,text,text,text) to service_role;

-- New releases and pending Word-edit activations consult the same selected
-- review generation, even where an old RPC reads the snapshots table directly.
create function caseproof._edition_fence_write() returns trigger language plpgsql security definer set search_path='' as $$
declare h text; head text; s caseproof.dossier_snapshots%rowtype;
begin
 h:=to_jsonb(new)->>tg_argv[0];
 select * into s from caseproof.dossier_snapshots where org_id=new.org_id and case_id=new.case_id and snapshot_hash=h;
 if found then
   perform 1 from caseproof.cases where org_id=new.org_id and id=new.case_id for update;
   head:=caseproof._edition_head(new.org_id,new.case_id,(s.serialized::jsonb->>'brief_id')::uuid,s.bundle_signature,s.confirmation_id);
   if head is not null and head<>h then raise exception 'stale snapshot' using errcode='23505'; end if;
 end if;
 return new;
end $$;
revoke all on function caseproof._edition_fence_write() from public,anon,authenticated,service_role;
create trigger edition_fence_release before insert on caseproof.dossier_releases for each row
 execute function caseproof._edition_fence_write('snapshot_hash');
create trigger edition_fence_review before insert or update on caseproof._phase4_reference_decisions for each row
 execute function caseproof._edition_fence_write('snapshot_sha');
create trigger edition_fence_draft before insert or update on caseproof.dossier_draft_revisions for each row
 execute function caseproof._edition_fence_write('parent_snapshot_hash');
commit;
