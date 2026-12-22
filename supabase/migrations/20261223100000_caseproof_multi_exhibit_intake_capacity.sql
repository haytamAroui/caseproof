-- PR #288: Multi-exhibit intake (1-50 PDF exhibits, 3-52 sources total),
-- 50 MiB per original, 500 MB combined intake, multi-PDF and sub-PDF exhibit
-- confirmation bindings, 8 MB snapshot ceiling, and matching rights fences.
-- Forward-only migration; preserves RLS, actor/tenant checks, and export caps.
begin;

update storage.buckets
set file_size_limit = 52428800
where id = 'caseproof-originals-dev';

do $snap_check$
declare
  v_name text;
begin
  for v_name in
    select conname
    from pg_constraint
    where conrelid = 'caseproof.dossier_snapshots'::regclass
      and contype = 'c'
      and pg_get_constraintdef(oid) like '%octet_length(serialized)%'
  loop
    execute format('alter table caseproof.dossier_snapshots drop constraint %I', v_name);
  end loop;
  alter table caseproof.dossier_snapshots
    add constraint dossier_snapshots_serialized_bytes_check
    check (octet_length(serialized) <= 8000000);
end
$snap_check$;

create or replace function public.caseproof_dev_register_bundle(
  p_case uuid,
  p_request uuid,
  p_sources jsonb
)
returns jsonb
language plpgsql
security definer
set search_path to ''
as $function$
declare
  v_actor uuid := auth.uid(); v_org uuid; v_item jsonb; v_role text;
  v_name text; v_sha text; v_mime text; v_length bigint;
  v_doc uuid; v_version uuid; v_items jsonb := '[]'::jsonb;
  v_seen text[] := array[]::text[]; v_inventory integer := 0; v_draft integer := 0;
  v_exhibits integer := 0; v_total_length bigint := 0;
  v_input text; v_old caseproof._dev_journey_operations%rowtype;
begin
  if v_actor is null or coalesce(auth.jwt()->>'role','') <> 'authenticated'
     or coalesce(auth.jwt()->>'is_anonymous','false') = 'true'
     or p_case is null or p_request is null
     or jsonb_typeof(p_sources) <> 'array'
     or jsonb_array_length(p_sources) not between 3 and 52
  then raise exception 'invalid signed bundle request' using errcode='42501'; end if;

  select c.org_id into v_org from caseproof.cases c
  join caseproof.organization_members m on m.org_id=c.org_id and m.user_id=v_actor
    and m.active and m.actions @> array['case:read','evidence:read','finding:write','review:request']::text[]
  join caseproof._m1_matter_grants g on g.org_id=c.org_id and g.case_id=c.id
    and g.user_id=v_actor and g.active and g.role='reviewer'
    and g.permissions @> array['case:read','evidence:read','evidence:upload','draft:check','review:request']::text[]
  where c.id=p_case for update of c;
  if v_org is null then raise exception 'matter unavailable' using errcode='42501'; end if;
  v_input := encode(extensions.digest(convert_to(p_sources::text,'UTF8'),'sha256'),'hex');
  select * into v_old from caseproof._dev_journey_operations
    where org_id=v_org and actor_id=v_actor and operation='bundle_register'
      and request_id=p_request for update;
  if found then
    if v_old.input_sha <> v_input then raise exception 'idempotency conflict' using errcode='23505'; end if;
    return v_old.response || '{"replayed":true}'::jsonb;
  end if;
  if exists(select 1 from caseproof.documents where org_id=v_org and case_id=p_case)
  then raise exception 'matter already has registered originals' using errcode='23505'; end if;

  for v_item in select value from jsonb_array_elements(p_sources) loop
    if jsonb_typeof(v_item) <> 'object' then raise exception 'invalid source' using errcode='22023'; end if;
    v_role := v_item->>'role'; v_name := btrim(v_item->>'filename');
    v_sha := v_item->>'sha256'; v_mime := v_item->>'media_type';
    begin v_length := (v_item->>'byte_length')::bigint;
    exception when others then raise exception 'invalid source length' using errcode='22023'; end;
    if v_role not in ('draft','inventory','exhibit') or v_role is null
       or v_name is null or length(v_name) not between 1 and 128
       or v_name = any(v_seen) or v_sha is null or v_sha !~ '^[0-9a-f]{64}$'
       or v_length not between 1 and 52428800
       or (v_role='inventory' and v_length > 1048576)
       or v_mime not in ('application/pdf','text/plain','application/vnd.openxmlformats-officedocument.wordprocessingml.document') or v_mime is null
       or (v_role='inventory' and v_mime <> 'text/plain')
       or (v_role='exhibit' and v_mime <> 'application/pdf') or (v_role='draft' and v_mime <> 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    then raise exception 'invalid bundle source metadata' using errcode='22023'; end if;
    v_total_length := v_total_length + v_length;
    if v_total_length > 500000000 then
      raise exception 'combined bundle size exceeds limit' using errcode='22023';
    end if;
    v_seen := array_append(v_seen,v_name);
    if v_role='inventory' then v_inventory:=v_inventory+1; end if;
    if v_role='draft' then v_draft:=v_draft+1; end if;
    if v_role='exhibit' then v_exhibits:=v_exhibits+1; end if;
    v_doc:=gen_random_uuid(); v_version:=gen_random_uuid();
    insert into caseproof.documents(id,org_id,case_id,source_label)
      values(v_doc,v_org,p_case,v_name);
    insert into caseproof.document_versions(
      id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type,bundle_role)
      values(v_version,v_org,v_doc,1,v_sha,v_length,v_mime,v_role);
    v_items := v_items || jsonb_build_array(jsonb_build_object(
      'role',v_role,'filename',v_name,'document_id',v_doc,
      'version_id',v_version,'sha256',v_sha,'byte_length',v_length,'media_type',v_mime));
  end loop;
  if v_inventory <> 1 or v_draft <> 1 or v_exhibits not between 1 and 50 then
    raise exception 'one draft, one inventory and 1 to 50 exhibits required' using errcode='22023';
  end if;
  insert into caseproof.audit_events(org_id,case_id,actor_type,actor_user_id,action,
      event_schema_version,correlation_id,input_sha256_hex)
    values(v_org,p_case,'human',v_actor,'dev_bundle_registered','dev-bundle-v1',p_request,v_input);
  insert into caseproof._dev_journey_operations(
      org_id,actor_id,operation,request_id,input_sha,response)
    values(v_org,v_actor,'bundle_register',p_request,v_input,
      jsonb_build_object('case_id',p_case,'sources',v_items));
  return jsonb_build_object('case_id',p_case,'sources',v_items);
end;
$function$;
revoke all on function public.caseproof_dev_register_bundle(uuid,uuid,jsonb) from public,anon;
grant execute on function public.caseproof_dev_register_bundle(uuid,uuid,jsonb) to authenticated;

create or replace function public.caseproof_dossier(p_case uuid,p_action text,p_data jsonb default '{}'::jsonb)
 returns jsonb language plpgsql security definer set search_path='' as $$
declare v_actor uuid:=auth.uid(); v_org uuid; v_signature text; v_confirm caseproof.dossier_confirmations%rowtype;
 v_request uuid; v_payload jsonb; v_hash text; v_serial text; v_snapshot caseproof.dossier_snapshots%rowtype;
 v_decision caseproof._phase4_reference_decisions%rowtype; v_brief uuid; v_entry jsonb;
 v_expected jsonb; v_reviewed jsonb;
 v_binding jsonb; v_page jsonb; v_order integer; v_part_orders integer[];
 v_start integer; v_end integer; v_b_ver uuid; v_p_ver uuid; v_p_num integer;
begin
 if v_actor is null or coalesce(auth.jwt()->>'role','')<>'authenticated'
 or coalesce(auth.jwt()->>'is_anonymous','false')='true' or p_case is null
 or p_action not in ('context','confirm','snapshot','review','decisions')
 then raise exception 'matter unavailable' using errcode='42501'; end if;
 select c.org_id into v_org from caseproof.cases c
 join caseproof.organization_members m on m.org_id=c.org_id and m.user_id=v_actor and m.active
 and m.actions @> array['case:read','evidence:read']::text[]
 join caseproof._m1_matter_grants g on g.org_id=c.org_id and g.case_id=c.id and g.user_id=v_actor
 and g.active and g.permissions @> array['case:read','evidence:read']::text[]
 where c.id=p_case and c.deleted_at is null for update of c;
 if v_org is null then raise exception 'matter unavailable' using errcode='42501'; end if;
 v_signature:=caseproof.dossier_current_signature(v_org,p_case);
 if v_signature is null then raise exception 'source bundle unavailable' using errcode='42501'; end if;
 select * into v_confirm from caseproof.dossier_confirmations
 where org_id=v_org and case_id=p_case and bundle_signature=v_signature
 order by created_at desc,request_id desc limit 1;
 if p_action='context' then
  return jsonb_build_object('bundle_signature',v_signature,'confirmation',
   case when v_confirm.request_id is null then null else jsonb_build_object(
    'request_id',v_confirm.request_id,'payload',v_confirm.payload,
    'reviewer_id',v_confirm.actor_id,'timestamp',v_confirm.created_at) end);
 end if;
 if p_action in ('confirm','review') and (not exists(
  select 1 from caseproof.organization_members m where m.org_id=v_org and m.user_id=v_actor
  and m.active and 'review:request'=any(m.actions)) or not exists(
  select 1 from caseproof._m1_matter_grants g where g.org_id=v_org and g.case_id=p_case
  and g.user_id=v_actor and g.active and g.role='reviewer' and 'review:request'=any(g.permissions)))
 then raise exception 'review permission required' using errcode='42501'; end if;
 if p_action='confirm' then
  if p_data->>'bundle_signature' is distinct from v_signature then
   raise exception 'source bundle changed' using errcode='23505'; end if;
  v_request:=(p_data->>'request_id')::uuid; v_payload:=p_data->'payload';
  if v_request is null or jsonb_typeof(v_payload->'inventory_complete') is distinct from 'boolean'
  or jsonb_typeof(v_payload->'entries') is distinct from 'array'
  or jsonb_array_length(v_payload->'entries')>512 then raise exception 'invalid confirmation'; end if;
  for v_entry in select value from jsonb_array_elements(v_payload->'entries') loop
   if v_entry->>'label' not in ('stuk','piece') or v_entry->>'number' !~ '^[0-9]{1,4}(bis|ter)?$'
   or jsonb_typeof(v_entry->'pages') is distinct from 'array'
   or jsonb_array_length(v_entry->'pages')>512 then raise exception 'invalid identity'; end if;
   if v_entry->>'source_version_id' is not null and not exists(
    select 1 from caseproof.documents d join caseproof.document_versions dv on dv.document_id=d.id and dv.org_id=d.org_id
    where d.org_id=v_org and d.case_id=p_case and dv.id=(v_entry->>'source_version_id')::uuid and dv.bundle_role='exhibit')
   then raise exception 'source outside matter' using errcode='42501'; end if;
   if v_entry ? 'source_bindings' and jsonb_typeof(v_entry->'source_bindings') is distinct from 'null' then
    if jsonb_typeof(v_entry->'source_bindings') is distinct from 'array'
       or jsonb_array_length(v_entry->'source_bindings') > 50 then
     raise exception 'invalid source bindings' using errcode='22023';
    end if;
    v_part_orders := array[]::integer[];
    for v_binding in select value from jsonb_array_elements(v_entry->'source_bindings') loop
     if jsonb_typeof(v_binding) is distinct from 'object' or v_binding->>'source_version_id' is null then
      raise exception 'invalid source binding' using errcode='22023';
     end if;
     begin
      v_b_ver := (v_binding->>'source_version_id')::uuid;
     exception when others then
      raise exception 'invalid source binding id' using errcode='22023';
     end;
     if not exists(
      select 1 from caseproof.documents d join caseproof.document_versions dv on dv.document_id=d.id and dv.org_id=d.org_id
      where d.org_id=v_org and d.case_id=p_case and dv.id=v_b_ver and dv.bundle_role='exhibit')
     then raise exception 'source outside matter' using errcode='42501'; end if;
     if v_binding ? 'part_order' and jsonb_typeof(v_binding->'part_order') is distinct from 'null' then
      if jsonb_typeof(v_binding->'part_order') is distinct from 'number'
         or (v_binding->>'part_order') !~ '^[1-9][0-9]?$' then
       raise exception 'invalid binding part order' using errcode='22023';
      end if;
      v_order := (v_binding->>'part_order')::integer;
     else
      v_order := 1;
     end if;
     if v_order not between 1 and 50 or v_order = any(v_part_orders) then
      raise exception 'invalid or duplicate binding part order' using errcode='22023';
     end if;
     v_part_orders := array_append(v_part_orders, v_order);
     v_start := null; v_end := null;
     if v_binding ? 'pdf_page_start' and jsonb_typeof(v_binding->'pdf_page_start') is distinct from 'null' then
      if jsonb_typeof(v_binding->'pdf_page_start') is distinct from 'number'
         or (v_binding->>'pdf_page_start') !~ '^[1-9][0-9]{0,2}$' then
       raise exception 'invalid binding start page' using errcode='22023';
      end if;
      v_start := (v_binding->>'pdf_page_start')::integer;
     end if;
     if v_binding ? 'pdf_page_end' and jsonb_typeof(v_binding->'pdf_page_end') is distinct from 'null' then
      if jsonb_typeof(v_binding->'pdf_page_end') is distinct from 'number'
         or (v_binding->>'pdf_page_end') !~ '^[1-9][0-9]{0,2}$' then
       raise exception 'invalid binding end page' using errcode='22023';
      end if;
      v_end := (v_binding->>'pdf_page_end')::integer;
     end if;
     if (v_start is null) <> (v_end is null)
        or (v_start is not null and (v_start not between 1 and 300 or v_end not between 1 and 300 or v_start > v_end)) then
      raise exception 'invalid binding page range' using errcode='22023';
     end if;
    end loop;
    if cardinality(v_part_orders) > 0 and (
      select array_agg(x order by x) from unnest(v_part_orders) x
    ) is distinct from (
      select array_agg(g order by g) from generate_series(1, cardinality(v_part_orders)) g
    ) then
     raise exception 'non-contiguous binding part order' using errcode='22023';
    end if;
   end if;
   for v_page in select value from jsonb_array_elements(v_entry->'pages') loop
    if jsonb_typeof(v_page) is distinct from 'object'
       or jsonb_typeof(v_page->'pdf_page') is distinct from 'number'
       or (v_page->>'pdf_page') !~ '^[1-9][0-9]{0,2}$' then
     raise exception 'invalid page mapping' using errcode='22023';
    end if;
    v_p_num := (v_page->>'pdf_page')::integer;
    if v_p_num not between 1 and 300 then
     raise exception 'page mapping out of bounds' using errcode='22023';
    end if;
    if v_page ? 'source_version_id' and jsonb_typeof(v_page->'source_version_id') is distinct from 'null' then
     begin
      v_p_ver := (v_page->>'source_version_id')::uuid;
     exception when others then
      raise exception 'invalid page mapping source id' using errcode='22023';
     end;
     if not exists(
      select 1 from caseproof.documents d join caseproof.document_versions dv on dv.document_id=d.id and dv.org_id=d.org_id
      where d.org_id=v_org and d.case_id=p_case and dv.id=v_p_ver and dv.bundle_role='exhibit')
     then raise exception 'source outside matter' using errcode='42501'; end if;
    end if;
   end loop;
  end loop;
  insert into caseproof.dossier_confirmations(org_id,case_id,request_id,bundle_signature,payload,actor_id)
   values(v_org,p_case,v_request,v_signature,v_payload,v_actor) on conflict do nothing;
  select * into v_confirm from caseproof.dossier_confirmations where org_id=v_org and case_id=p_case and request_id=v_request;
  if v_confirm.bundle_signature is distinct from v_signature or v_confirm.payload is distinct from v_payload
   or v_confirm.actor_id is distinct from v_actor then raise exception 'confirmation replay conflict' using errcode='23505'; end if;
  return jsonb_build_object('request_id',v_request,'reviewer_id',v_actor);
 end if;
 v_hash:=p_data->>'snapshot_hash';
 if v_hash is null or v_hash !~ '^[0-9a-f]{64}$' then raise exception 'invalid snapshot'; end if;
 if p_action='snapshot' then
  v_serial:=p_data->>'serialized'; v_payload:=v_serial::jsonb;
  if octet_length(v_serial)>8000000 or encode(sha256(convert_to(v_serial,'UTF8')),'hex')<>v_hash
  or v_payload->>'case_id' is distinct from p_case::text
  or v_payload->>'bundle_signature' is distinct from v_signature
  or v_payload->>'confirmation_id' is distinct from v_confirm.request_id::text
  then raise exception 'stale snapshot' using errcode='23505'; end if;
  v_brief:=(v_payload->>'brief_id')::uuid;
  if not exists(select 1 from caseproof.document_versions dv join caseproof.documents d on d.id=dv.document_id and d.org_id=dv.org_id
    where dv.id=v_brief and d.case_id=p_case and d.org_id=v_org and dv.bundle_role='draft')
  then raise exception 'draft outside matter' using errcode='42501'; end if;
  insert into caseproof.dossier_snapshots(org_id,case_id,snapshot_hash,bundle_signature,confirmation_id,serialized)
   values(v_org,p_case,v_hash,v_signature,v_confirm.request_id,v_serial) on conflict do nothing;
  return jsonb_build_object('snapshot_hash',v_hash);
 end if;
 select * into v_snapshot from caseproof.dossier_snapshots where org_id=v_org and case_id=p_case and snapshot_hash=v_hash;
 if not found or v_snapshot.bundle_signature is distinct from v_signature
  or v_snapshot.confirmation_id is distinct from v_confirm.request_id then
  raise exception 'stale dossier' using errcode='23505'; end if;
 v_payload:=v_snapshot.serialized::jsonb; v_brief:=(v_payload->>'brief_id')::uuid;
 if p_action='decisions' then
  return jsonb_build_object('decisions',(select coalesce(jsonb_agg(jsonb_build_object(
  'reference_id',reference_id,'decision',decision,'rationale',rationale,'reviewer_id',actor_id,
  'request_id',request_id,'timestamp',created_at,'reviewed_region_ids',reviewed_region_ids) order by created_at,request_id),'[]'::jsonb)
  from caseproof._phase4_reference_decisions where org_id=v_org and case_id=p_case and snapshot_sha=v_hash));
 end if;
 if not exists(select 1 from jsonb_array_elements(v_payload->'findings') f where f->>'reference_id'=p_data->>'reference_id'
  and (p_data->>'decision'<>'CONFIRMED_SUPPORTED' or f->>'technical_check'='checked'))
 or p_data->>'decision' not in ('CONFIRMED_SUPPORTED','CONFIRMED_QUALIFIED','CONFIRMED_CONTRADICTED')
 or length(p_data->>'rationale') not between 1 and 2000 then raise exception 'invalid review'; end if;
 -- Authoritative attestation check: direct authenticated RPC callers must
 -- inspect exactly the selected regions in the immutable finding snapshot.
 select coalesce(jsonb_agg(x.region_id order by x.region_id),'[]'::jsonb) into v_expected
 from (select distinct r->>'region_id' as region_id
       from jsonb_array_elements(v_payload->'findings') f,
       lateral jsonb_array_elements(coalesce(f->'visual_assessment'->'regions','[]'::jsonb)) r
       where f->>'reference_id'=p_data->>'reference_id') x;
 if p_data ? 'reviewed_region_ids' and
    (jsonb_typeof(p_data->'reviewed_region_ids') is distinct from 'array') then
   raise exception 'invalid visual attestation'; end if;
 if jsonb_array_length(coalesce(p_data->'reviewed_region_ids','[]'::jsonb))>96 then
   raise exception 'visual attestation budget'; end if;
 if exists(select 1 from jsonb_array_elements(coalesce(p_data->'reviewed_region_ids','[]'::jsonb)) x
           where jsonb_typeof(x) is distinct from 'string' or (x#>>'{}') !~ '^[0-9a-f]{64}$') then
   raise exception 'invalid visual region'; end if;
 select coalesce(jsonb_agg(x.region_id order by x.region_id),'[]'::jsonb) into v_reviewed
 from (select distinct value#>>'{}' as region_id
       from jsonb_array_elements(coalesce(p_data->'reviewed_region_ids','[]'::jsonb))) x;
 if v_reviewed is distinct from v_expected then
   raise exception 'visual regions must be inspected' using errcode='23505'; end if;
 v_request:=(p_data->>'request_id')::uuid;
 insert into caseproof._phase4_reference_decisions(org_id,case_id,brief_version_id,snapshot_sha,reference_id,request_id,actor_id,decision,rationale,reviewed_region_ids)
 values(v_org,p_case,v_brief,v_hash,p_data->>'reference_id',v_request,v_actor,p_data->>'decision',p_data->>'rationale',v_reviewed) on conflict do nothing;
 select * into v_decision from caseproof._phase4_reference_decisions where org_id=v_org and case_id=p_case and request_id=v_request;
 if v_decision.snapshot_sha is distinct from v_hash or v_decision.reference_id is distinct from p_data->>'reference_id'
 or v_decision.decision is distinct from p_data->>'decision' or v_decision.rationale is distinct from p_data->>'rationale'
 or v_decision.reviewed_region_ids is distinct from v_reviewed
 or v_decision.actor_id is distinct from v_actor then raise exception 'review replay conflict' using errcode='23505'; end if;
 return jsonb_build_object('request_id',v_request,'reviewer_id',v_actor,'reference_id',v_decision.reference_id,'decision',v_decision.decision);
end $$;
revoke all on function public.caseproof_dossier(uuid,text,jsonb) from public,anon,authenticated;
grant execute on function public.caseproof_dossier(uuid,text,jsonb) to authenticated;

create or replace function caseproof._rights_require_bundle(
  p_org uuid,p_case uuid,p_sources jsonb,p_action text
) returns void language plpgsql security definer set search_path='' as $$
declare
  v_enabled boolean;
  v_entry jsonb;
  v_doc uuid;
  v_ver uuid;
  v_sha text;
  v_known text;
  v_count integer:=0;
  v_seen uuid[]:='{}'::uuid[];
  v_expected_ids uuid[];
begin
  select enabled into v_enabled from caseproof._rights_enforcement_control where singleton;
  if v_enabled is null then
    raise exception 'rights enforcement configuration unavailable' using errcode='42501';
  end if;
  if v_enabled=false then return; end if;
  if p_sources is null or jsonb_typeof(p_sources)<>'array'
     or jsonb_array_length(p_sources) not between 1 and 52 then
     raise exception 'invalid rights bundle' using errcode='42501';
  end if;
  perform 1 from caseproof.cases c where c.org_id=p_org and c.id=p_case
    and c.deleted_at is null and c.purge_started_at is null for share;
  if not found then
    raise exception 'rights matter unavailable' using errcode='42501';
  end if;
  select coalesce(array_agg(dv.id),'{}'::uuid[]) into v_expected_ids
  from caseproof.documents d
  join caseproof.document_versions dv on dv.org_id=d.org_id and dv.document_id=d.id
  where d.org_id=p_org and d.case_id=p_case
    and not exists (
      select 1 from caseproof.dossier_draft_revisions r
      where r.org_id=p_org and r.case_id=p_case
      and ((r.version_id=dv.id and r.state='reserved')
        or (r.parent_version_id=dv.id and r.state='active'))
    );
  if cardinality(v_expected_ids)<>jsonb_array_length(p_sources) then
    raise exception 'incomplete active rights bundle' using errcode='42501';
  end if;
  for v_entry in select value from jsonb_array_elements(p_sources) loop
    if jsonb_typeof(v_entry)<>'object' then
      raise exception 'invalid rights source' using errcode='42501';
    end if;
    begin
      v_doc:=(v_entry->>'document_id')::uuid;
      v_ver:=(v_entry->>'version_id')::uuid;
    exception when others then
      raise exception 'invalid rights source' using errcode='42501';
    end;
    v_sha:=v_entry->>'sha256';
    if v_doc is null or v_ver is null or not (v_ver=any(v_expected_ids))
       or v_ver=any(v_seen)
       or v_sha is null or v_sha !~ '^[0-9a-f]{64}$' then
      raise exception 'invalid rights source scope' using errcode='42501';
    end if;
    select dv.original_sha256_hex into v_known
      from caseproof.documents d
      join caseproof.document_versions dv on dv.org_id=d.org_id
        and dv.document_id=d.id
      where d.org_id=p_org and d.case_id=p_case
        and d.id=v_doc and dv.id=v_ver;
    if v_known is distinct from v_sha then
      raise exception 'rights source digest changed' using errcode='42501';
    end if;
    perform caseproof._rights_require_source(p_org,p_case,v_doc,v_ver,p_action);
    v_count:=v_count+1;
    v_seen:=array_append(v_seen,v_ver);
  end loop;
  if v_count<1 then raise exception 'empty rights source set' using errcode='42501'; end if;
end $$;
revoke all on function caseproof._rights_require_bundle(uuid,uuid,jsonb,text)
  from public,anon,authenticated,service_role;

create or replace function caseproof._rights_export_manifest_fence()
returns trigger language plpgsql security definer set search_path='' as $$
declare
  v_enabled boolean;
  v_attestation jsonb;
  v_entries jsonb;
  v_frozen jsonb;
  v_entry jsonb;
  v_document uuid;
  v_version uuid;
  v_digest text;
  v_latest bigint;
  v_claimed bigint;
  v_count integer:=0;
  v_seen uuid[]:='{}'::uuid[];
begin
  select enabled into v_enabled
    from caseproof._rights_enforcement_control where singleton=true;
  if v_enabled is null then
    raise exception 'rights enforcement configuration unavailable'
      using errcode='42501';
  end if;
  if not v_enabled then
    return new;
  end if;

  v_attestation:=new.manifest->'rights_attestation';
  v_entries:=v_attestation->'sources';
  if jsonb_typeof(v_attestation) is distinct from 'object'
    or v_attestation->>'schema' is distinct from 'caseproof-export-rights-v1'
    or v_attestation->>'action' is distinct from 'export'
    or v_attestation->>'scope' is distinct from 'same_matter'
    or v_attestation->>'decision' is distinct from 'allow'
    or jsonb_typeof(v_entries) is distinct from 'array'
    or jsonb_array_length(v_entries) not between 1 and 52
  then
    raise exception 'signed export rights evidence missing or invalid'
      using errcode='42501';
  end if;

  select s.serialized::jsonb->'sources' into v_frozen
  from caseproof.dossier_snapshots s
  where s.org_id=new.org_id and s.case_id=new.case_id
    and s.snapshot_hash=new.snapshot_hash;
  if jsonb_typeof(v_frozen) is distinct from 'array'
     or jsonb_array_length(v_frozen)<>jsonb_array_length(v_entries)
     or new.manifest->'sources' is null
     or jsonb_array_length(new.manifest->'sources')<>jsonb_array_length(v_entries)
  then
    raise exception 'signed export rights scope mismatch' using errcode='42501';
  end if;

  perform caseproof._rights_require_bundle(
    new.org_id,new.case_id,v_frozen,'export'
  );

  for v_entry in select value from jsonb_array_elements(v_entries) loop
    if jsonb_typeof(v_entry) is distinct from 'object'
      or v_entry->>'decision' is distinct from 'allow'
      or jsonb_typeof(v_entry->'policy_version') is distinct from 'number'
      or v_entry->>'policy_version' !~ '^[1-9][0-9]{0,17}$'
    then
      raise exception 'signed export rights decision invalid' using errcode='42501';
    end if;
    begin
      v_document:=(v_entry->>'document_id')::uuid;
      v_version:=(v_entry->>'version_id')::uuid;
      v_claimed:=(v_entry->>'policy_version')::bigint;
    exception when others then
      raise exception 'signed export rights identity invalid' using errcode='42501';
    end;
    v_digest:=v_entry->>'original_sha256';
    if v_document is null or v_version is null
       or v_version=any(v_seen) or v_digest is null
       or v_digest !~ '^[0-9a-f]{64}$'
       or not exists (
         select 1 from jsonb_array_elements(v_frozen) s
         where s->>'document_id'=v_document::text
           and s->>'version_id'=v_version::text
           and s->>'sha256'=v_digest
       )
       or not exists (
         select 1 from jsonb_array_elements(new.manifest->'sources') s
         where s->>'version_id'=v_version::text
           and s->>'sha256'=v_digest
       )
    then
      raise exception 'signed export rights source mismatch' using errcode='42501';
    end if;

    perform caseproof._rights_require_source(
      new.org_id,new.case_id,v_document,v_version,'export'
    );
    select p.policy_version into v_latest
    from caseproof.source_rights_policies p
    where p.org_id=new.org_id and p.case_id=new.case_id
      and p.document_id=v_document and p.version_id=v_version
    order by p.policy_version desc limit 1;
    if v_latest is null or v_latest<>v_claimed then
      raise exception 'signed export rights version changed'
        using errcode='42501';
    end if;
    v_seen:=array_append(v_seen,v_version);
    v_count:=v_count+1;
  end loop;
  if v_count<>jsonb_array_length(v_frozen) then
    raise exception 'signed export rights incomplete' using errcode='42501';
  end if;
  return new;
end $$;
revoke all on function caseproof._rights_export_manifest_fence()
  from public,anon,authenticated,service_role;

commit;
