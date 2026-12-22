-- PR #289 forward-only migration: tenant-scoped immutable OCR page cache and
-- scalable 1,000-page / 300-pages-per-PDF durable page worker limits.
begin;

create table caseproof.ocr_page_cache (
  org_id uuid not null,
  case_id uuid not null,
  document_id uuid not null,
  source_version_id uuid not null,
  original_sha256 text not null check (original_sha256 ~ '^[0-9a-f]{64}$'),
  page_number integer not null check (page_number between 1 and 300),
  engine_version text not null check (length(engine_version) between 1 and 512),
  languages text not null check (length(languages) between 1 and 64),
  cache_kind text not null check (cache_kind in ('ocr_page', 'visual_page')),
  serialized text not null check (octet_length(serialized) <= 524288),
  artifact_hash text not null check (artifact_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default clock_timestamp(),
  primary key (
    org_id,
    case_id,
    source_version_id,
    original_sha256,
    page_number,
    engine_version,
    languages,
    cache_kind
  ),
  foreign key (org_id, case_id) references caseproof.cases(org_id, id) on delete cascade,
  foreign key (org_id, document_id) references caseproof.documents(org_id, id) on delete cascade,
  foreign key (org_id, source_version_id) references caseproof.document_versions(org_id, id) on delete cascade
);
alter table caseproof.ocr_page_cache enable row level security;
alter table caseproof.ocr_page_cache force row level security;
revoke all on caseproof.ocr_page_cache from public, anon, authenticated, service_role;

create function public.caseproof_ocr_cache(
  p_case uuid,
  p_action text,
  p_data jsonb default '{}'::jsonb
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  actor uuid := auth.uid();
  org uuid;
  v_doc uuid;
  v_ver uuid;
  v_sha text;
  v_page integer;
  v_engine text;
  v_langs text;
  v_kind text;
  v_enabled boolean;
  v_serialized text;
  v_hash text;
  v_existing caseproof.ocr_page_cache%rowtype;
begin
  if p_case is null or p_action is null or p_data is null
     or jsonb_typeof(p_data) is distinct from 'object'
     or actor is null
     or coalesce(auth.jwt()->>'role', '') is distinct from 'authenticated'
     or coalesce(auth.jwt()->>'is_anonymous', 'false') = 'true'
     or p_action not in ('get', 'put') then
    raise exception 'ocr cache unavailable' using errcode = '42501';
  end if;

  select c.org_id into org
  from caseproof.cases c
  join caseproof.organization_members m
    on m.org_id = c.org_id and m.user_id = actor and m.active
   and m.actions @> array['case:read', 'evidence:read', 'review:request']::text[]
  join caseproof._m1_matter_grants g
    on g.org_id = c.org_id and g.case_id = c.id and g.user_id = actor and g.active
   and g.role = 'reviewer'
   and g.permissions @> array['case:read', 'evidence:read', 'review:request']::text[]
  where c.id = p_case and c.deleted_at is null
  for share of c, m, g;
  if org is null then
    raise exception 'ocr cache unavailable' using errcode = '42501';
  end if;

  begin
    v_doc := (p_data->>'document_id')::uuid;
    v_ver := (p_data->>'source_version_id')::uuid;
  exception when others then
    raise exception 'invalid ocr cache source' using errcode = '22023';
  end;
  v_sha := p_data->>'original_sha256';
  v_engine := p_data->>'engine_version';
  v_langs := p_data->>'languages';
  v_kind := p_data->>'cache_kind';
  if v_doc is null or v_ver is null
     or v_sha is null or v_sha !~ '^[0-9a-f]{64}$'
     or jsonb_typeof(p_data->'page_number') is distinct from 'number'
     or (p_data->>'page_number')::numeric <> trunc((p_data->>'page_number')::numeric)
     or v_engine is null or length(v_engine) not between 1 and 512
     or v_langs is null or length(v_langs) not between 1 and 64
     or v_kind is null or v_kind not in ('ocr_page', 'visual_page') then
    raise exception 'invalid ocr cache key' using errcode = '22023';
  end if;
  v_page := (p_data->>'page_number')::integer;
  if v_page not between 1 and 300 then
    raise exception 'invalid ocr cache page' using errcode = '22023';
  end if;

  if not exists (
    select 1
    from caseproof.document_versions dv
    join caseproof.documents d on d.id = dv.document_id and d.org_id = dv.org_id
    where d.org_id = org and d.case_id = p_case
      and d.id = v_doc and dv.id = v_ver
      and dv.original_sha256_hex = v_sha
      and dv.media_type = 'application/pdf'
      and dv.bundle_role = 'exhibit'
  ) then
    raise exception 'ocr cache source unavailable' using errcode = '42501';
  end if;

  select enabled into v_enabled from caseproof._rights_enforcement_control where singleton = true;
  if v_enabled is null then
    raise exception 'rights enforcement configuration unavailable' using errcode = '42501';
  end if;
  if v_enabled = true then
    perform caseproof._rights_require_source(org, p_case, v_doc, v_ver, 'process');
  end if;

  if p_action = 'get' then
    select * into v_existing
    from caseproof.ocr_page_cache r
    where r.org_id = org and r.case_id = p_case
      and r.source_version_id = v_ver and r.original_sha256 = v_sha
      and r.page_number = v_page and r.engine_version = v_engine
      and r.languages = v_langs and r.cache_kind = v_kind;
    if not found then
      return jsonb_build_object('hit', false);
    end if;
    return jsonb_build_object(
      'hit', true,
      'serialized', v_existing.serialized,
      'artifact_hash', v_existing.artifact_hash
    );
  end if;

  v_serialized := p_data->>'serialized';
  v_hash := p_data->>'artifact_hash';
  if v_serialized is null or octet_length(v_serialized) > 524288
     or v_hash is null or v_hash !~ '^[0-9a-f]{64}$'
     or encode(sha256(convert_to(v_serialized, 'UTF8')), 'hex') is distinct from v_hash then
    raise exception 'invalid ocr cache payload' using errcode = '22023';
  end if;

  insert into caseproof.ocr_page_cache (
    org_id, case_id, document_id, source_version_id, original_sha256,
    page_number, engine_version, languages, cache_kind, serialized, artifact_hash
  ) values (
    org, p_case, v_doc, v_ver, v_sha,
    v_page, v_engine, v_langs, v_kind, v_serialized, v_hash
  ) on conflict do nothing;

  select * into v_existing
  from caseproof.ocr_page_cache r
  where r.org_id = org and r.case_id = p_case
    and r.source_version_id = v_ver and r.original_sha256 = v_sha
    and r.page_number = v_page and r.engine_version = v_engine
    and r.languages = v_langs and r.cache_kind = v_kind;
  if not found or v_existing.artifact_hash is distinct from v_hash
     or v_existing.serialized is distinct from v_serialized then
    raise exception 'ocr cache replay conflict' using errcode = '23505';
  end if;

  return jsonb_build_object('stored', true, 'artifact_hash', v_hash);
end $$;
revoke all on function public.caseproof_ocr_cache(uuid, text, jsonb)
  from public, anon, authenticated, service_role;
grant execute on function public.caseproof_ocr_cache(uuid, text, jsonb) to authenticated;

do $$
declare
  v_name text;
begin
  for v_name in
    select c.conname
    from pg_constraint c
    where c.conrelid = 'caseproof.page_jobs'::regclass
      and c.contype = 'c'
      and (
        pg_get_constraintdef(c.oid) ilike '%octet_length(manifest)%'
        or pg_get_constraintdef(c.oid) ilike '%claims%'
        or pg_get_constraintdef(c.oid) ilike '%stored_bytes%'
      )
  loop
    execute format('alter table caseproof.page_jobs drop constraint %I', v_name);
  end loop;
end $$;

alter table caseproof.page_jobs
  add constraint page_jobs_manifest_bytes_check check (octet_length(manifest) <= 524288),
  add constraint page_jobs_claims_check check (claims between 0 and 1024),
  add constraint page_jobs_stored_bytes_check check (stored_bytes between 0 and 67108864);

create or replace function public.caseproof_page_job(
  p_case uuid,
  p_request uuid,
  p_action text,
  p_data jsonb default '{}'::jsonb
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  actor uuid := auth.uid();
  org uuid;
  signature text;
  job caseproof.page_jobs%rowtype;
  manifest_json jsonb;
  entry jsonb;
  entry_keys integer;
  artifact jsonb;
  old caseproof.page_results%rowtype;
  serialized text;
  hashed text;
  key text;
  result jsonb;
  expected integer;
begin
  if p_case is null or p_action is null or p_data is null
     or jsonb_typeof(p_data) is distinct from 'object'
     or actor is null
     or coalesce(auth.jwt()->>'role', '') is distinct from 'authenticated'
     or coalesce(auth.jwt()->>'is_anonymous', 'false') = 'true'
     or p_request is null
     or p_action not in ('enqueue', 'status', 'claim', 'heartbeat', 'put', 'page', 'finish', 'yield', 'cancel') then
    raise exception 'page job unavailable' using errcode = '42501';
  end if;
  select c.org_id into org
  from caseproof.cases c
  join caseproof.organization_members m
    on m.org_id = c.org_id and m.user_id = actor and m.active
   and m.actions @> array['case:read', 'evidence:read', 'review:request']::text[]
  join caseproof._m1_matter_grants g
    on g.org_id = c.org_id and g.case_id = c.id and g.user_id = actor and g.active
   and g.role = 'reviewer'
   and g.permissions @> array['case:read', 'evidence:read', 'review:request']::text[]
  where c.id = p_case and c.deleted_at is null
  for update of c for share of m, g;
  if org is null then
    raise exception 'page job unavailable' using errcode = '42501';
  end if;
  signature := public.caseproof_dossier(p_case, 'context')->>'bundle_signature';
  if p_action = 'enqueue' then
    serialized := p_data->>'manifest';
    hashed := p_data->>'manifest_hash';
    manifest_json := serialized::jsonb;
    if serialized is null or octet_length(serialized) > 524288 or hashed is null
       or encode(sha256(convert_to(serialized, 'UTF8')), 'hex') is distinct from hashed
       or manifest_json->>'schema' is distinct from 'caseproof-page-job-v1'
       or manifest_json->>'case_id' is distinct from p_case::text
       or manifest_json->>'request_id' is distinct from p_request::text
       or manifest_json->>'bundle_signature' is distinct from signature
       or length(coalesce(manifest_json->>'engine_version', '')) not between 1 and 512
       or (select count(*) from jsonb_object_keys(manifest_json)) <> 6
       or jsonb_typeof(manifest_json->'pages') is distinct from 'array' then
      raise exception 'invalid page manifest' using errcode = '22023';
    end if;
    expected := jsonb_array_length(manifest_json->'pages');
    if expected not between 1 and 1000
       or (select count(distinct (value->>'version_id', value->>'pdf_page'))
           from jsonb_array_elements(manifest_json->'pages')) <> expected then
      raise exception 'invalid page inventory' using errcode = '22023';
    end if;
    for entry in select value from jsonb_array_elements(manifest_json->'pages') loop
      entry_keys := (select count(*) from jsonb_object_keys(entry));
      if entry_keys not in (5, 6)
         or (entry_keys = 6
             and (not (entry ? 'cited') or jsonb_typeof(entry->'cited') is distinct from 'boolean'))
         or jsonb_typeof(entry->'pdf_page') is distinct from 'number'
         or (entry->>'pdf_page')::integer not between 1 and 300
         or jsonb_typeof(entry->'needs_ocr') is distinct from 'boolean'
         or not exists (
           select 1 from caseproof.document_versions dv
           join caseproof.documents d on d.id = dv.document_id and d.org_id = dv.org_id
           where d.org_id = org and d.case_id = p_case
             and dv.id = (entry->>'version_id')::uuid
             and d.id = (entry->>'document_id')::uuid
             and dv.original_sha256_hex = entry->>'original_sha256'
             and dv.media_type = 'application/pdf'
             and dv.bundle_role = 'exhibit'
         ) then
        raise exception 'page source unavailable' using errcode = '42501';
      end if;
    end loop;
    insert into caseproof.page_jobs(org_id, case_id, request_id, actor_id, manifest, manifest_hash, bundle_signature)
    values(org, p_case, p_request, actor, serialized, hashed, signature)
    on conflict do nothing;
  end if;
  select * into job from caseproof.page_jobs j
  where j.org_id = org and j.case_id = p_case and j.request_id = p_request for update;
  if not found or job.actor_id <> actor then
    raise exception 'page job unavailable' using errcode = '42501';
  end if;
  if job.bundle_signature is distinct from signature then
    raise exception 'page input changed' using errcode = '23505';
  end if;
  if p_action = 'enqueue' and (job.manifest_hash is distinct from hashed or job.manifest is distinct from serialized) then
    raise exception 'page manifest replay conflict' using errcode = '23505';
  end if;
  manifest_json := job.manifest::jsonb;
  if p_action = 'cancel' then
    if job.state <> 'succeeded' then
      update caseproof.page_jobs set state = 'cancelled', lease_token = null, lease_until = null
      where org_id = org and case_id = p_case and request_id = p_request;
    end if;
  elsif p_action = 'claim' then
    if job.state not in ('queued', 'running') or job.deadline_at <= clock_timestamp() or job.claims >= 1024
       or (job.state = 'running' and job.lease_until > clock_timestamp()) then
      raise exception 'page job not claimable' using errcode = '23505';
    end if;
    update caseproof.page_jobs
    set state = 'running', lease_token = gen_random_uuid(),
        lease_until = least(deadline_at, clock_timestamp() + interval '120 seconds'),
        claims = claims + 1
    where org_id = org and case_id = p_case and request_id = p_request;
  elsif p_action in ('heartbeat', 'put', 'finish', 'yield') then
    if job.state <> 'running' or job.deadline_at <= clock_timestamp() or job.lease_until <= clock_timestamp()
       or job.lease_token is null or job.lease_token is distinct from (p_data->>'lease_token')::uuid then
      raise exception 'page lease lost' using errcode = '23505';
    end if;
    if p_action = 'heartbeat' then
      update caseproof.page_jobs set lease_until = least(deadline_at, clock_timestamp() + interval '120 seconds')
      where org_id = org and case_id = p_case and request_id = p_request;
    elsif p_action = 'put' then
      key := p_data->>'page_key';
      serialized := p_data->>'serialized';
      hashed := p_data->>'artifact_hash';
      artifact := serialized::jsonb;
      if serialized is null or octet_length(serialized) > 262144 or hashed is null
         or encode(sha256(convert_to(serialized, 'UTF8')), 'hex') is distinct from hashed
         or artifact->>'schema' is distinct from 'caseproof-page-artifact-v1'
         or artifact->>'actor_id' is distinct from actor::text
         or artifact->>'org_id' is distinct from org::text
         or artifact->>'case_id' is distinct from p_case::text
         or artifact->>'request_id' is distinct from p_request::text
         or artifact->>'manifest_hash' is distinct from job.manifest_hash
         or artifact->>'engine_version' is distinct from manifest_json->>'engine_version'
         or artifact->>'semantic_support' is distinct from 'not_assessed'
         or coalesce(artifact->>'server_receipt', '') !~ '^[0-9a-f]{64}$'
         or coalesce(artifact->>'state', '') not in ('text_extracted', 'ocr_candidate', 'ocr_unavailable')
         or not exists (
           select 1 from jsonb_array_elements(manifest_json->'pages') p
           where (p->>'version_id') || ':' || (p->>'pdf_page') = key
             and p->>'document_id' = artifact->>'document_id'
             and p->>'version_id' = artifact->>'version_id'
             and p->>'original_sha256' = artifact->>'original_sha256'
             and p->>'pdf_page' = artifact->>'pdf_page'
         ) then
        raise exception 'invalid page artifact' using errcode = '22023';
      end if;
      select * into old from caseproof.page_results r
      where r.org_id = org and r.case_id = p_case and r.request_id = p_request and r.page_key = key;
      if found then
        if old.artifact_hash is distinct from hashed or old.serialized is distinct from serialized then
          raise exception 'page artifact replay conflict' using errcode = '23505';
        end if;
      else
        update caseproof.page_jobs set stored_bytes = stored_bytes + octet_length(serialized)
        where org_id = org and case_id = p_case and request_id = p_request;
        insert into caseproof.page_results values(org, p_case, p_request, key, serialized, hashed);
      end if;
    elsif p_action = 'finish' then
      if (select count(*) from caseproof.page_results r
          where r.org_id = org and r.case_id = p_case and r.request_id = p_request)
         <> jsonb_array_length(manifest_json->'pages') then
        raise exception 'page results incomplete' using errcode = '23505';
      end if;
      update caseproof.page_jobs set state = 'succeeded', lease_token = null, lease_until = null
      where org_id = org and case_id = p_case and request_id = p_request;
    else
      update caseproof.page_jobs set state = 'queued', lease_token = null, lease_until = null
      where org_id = org and case_id = p_case and request_id = p_request;
    end if;
  end if;
  if p_action = 'page' then
    select jsonb_build_object('serialized', r.serialized, 'artifact_hash', r.artifact_hash) into result
    from caseproof.page_results r
    where r.org_id = org and r.case_id = p_case and r.request_id = p_request
      and r.page_key = p_data->>'page_key';
    if result is null then
      raise exception 'page unavailable' using errcode = '42501';
    end if;
  else
    select jsonb_build_object(
      'request_id', j.request_id, 'actor_id', j.actor_id, 'org_id', j.org_id,
      'state', j.state, 'manifest', j.manifest, 'manifest_hash', j.manifest_hash,
      'deadline_at', j.deadline_at,
      'lease_token', case when p_action = 'claim' then j.lease_token else null end,
      'lease_until', j.lease_until, 'claims', j.claims,
      'results', coalesce(
        (select jsonb_agg(
          jsonb_build_object('page_key', r.page_key, 'artifact_hash', r.artifact_hash)
          order by r.page_key
        ) from caseproof.page_results r
         where r.org_id = org and r.case_id = p_case and r.request_id = p_request),
        '[]'::jsonb
      )
    ) into result
    from caseproof.page_jobs j
    where j.org_id = org and j.case_id = p_case and j.request_id = p_request;
  end if;
  if p_action not in ('status', 'page') then
    insert into caseproof.page_job_events(org_id, case_id, request_id, operation)
    values(org, p_case, p_request, p_action);
  end if;
  return result;
end $$;
revoke all on function public.caseproof_page_job(uuid, uuid, text, jsonb)
  from public, anon, authenticated;
grant execute on function public.caseproof_page_job(uuid, uuid, text, jsonb) to authenticated;

create or replace function caseproof._rights_page_worker_fence()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  v_enabled boolean;
  v_manifest jsonb;
  v_pages jsonb;
  v_page jsonb;
  v_doc uuid;
  v_ver uuid;
  v_digest text;
  v_known text;
begin
  select enabled into v_enabled from caseproof._rights_enforcement_control
  where singleton = true;
  if v_enabled is null then
    raise exception 'rights enforcement configuration unavailable' using errcode = '42501';
  end if;
  if v_enabled = false then return new; end if;

  if tg_table_name = 'page_jobs' then
    if tg_op = 'UPDATE' and new.state <> 'running' then return new; end if;
    begin v_manifest := new.manifest::jsonb;
    exception when others then
      raise exception 'rights page manifest unavailable' using errcode = '42501';
    end;
    v_pages := v_manifest->'pages';
    if jsonb_typeof(v_pages) is distinct from 'array'
       or jsonb_array_length(v_pages) not between 1 and 1000 then
      raise exception 'rights page manifest unavailable' using errcode = '42501';
    end if;
    for v_page in select value from jsonb_array_elements(v_pages) loop
      begin
        v_doc := (v_page->>'document_id')::uuid;
        v_ver := (v_page->>'version_id')::uuid;
      exception when others then
        raise exception 'rights page source malformed' using errcode = '42501';
      end;
      v_digest := v_page->>'original_sha256';
      select dv.original_sha256_hex into v_known
      from caseproof.documents d
      join caseproof.document_versions dv on dv.org_id = d.org_id
        and dv.document_id = d.id
      where d.org_id = new.org_id and d.case_id = new.case_id
        and d.id = v_doc and dv.id = v_ver;
      if v_known is null or v_digest is distinct from v_known then
        raise exception 'rights page source mismatch' using errcode = '42501';
      end if;
      perform caseproof._rights_require_source(
        new.org_id, new.case_id, v_doc, v_ver, 'process'
      );
    end loop;
  elsif tg_table_name = 'page_results' then
    select j.manifest::jsonb into v_manifest
    from caseproof.page_jobs j
    where j.org_id = new.org_id and j.case_id = new.case_id
      and j.request_id = new.request_id;
    if v_manifest is null or jsonb_typeof(v_manifest->'pages') is distinct from 'array' then
      raise exception 'rights page job unavailable' using errcode = '42501';
    end if;
    select p.value into v_page from jsonb_array_elements(v_manifest->'pages') p(value)
    where (p.value->>'version_id') || ':' || (p.value->>'pdf_page') = new.page_key;
    if v_page is null then
      raise exception 'rights page key unavailable' using errcode = '42501';
    end if;
    begin
      v_doc := (v_page->>'document_id')::uuid;
      v_ver := (v_page->>'version_id')::uuid;
    exception when others then
      raise exception 'rights page source malformed' using errcode = '42501';
    end;
    v_digest := v_page->>'original_sha256';
    select dv.original_sha256_hex into v_known
    from caseproof.documents d
    join caseproof.document_versions dv on dv.org_id = d.org_id and dv.document_id = d.id
    where d.org_id = new.org_id and d.case_id = new.case_id
      and d.id = v_doc and dv.id = v_ver;
    if v_known is null or v_digest is distinct from v_known then
      raise exception 'rights page source mismatch' using errcode = '42501';
    end if;
    perform caseproof._rights_require_source(
      new.org_id, new.case_id, v_doc, v_ver, 'process'
    );
  else
    raise exception 'rights worker trigger misconfigured' using errcode = '42501';
  end if;
  return new;
end $$;
revoke all on function caseproof._rights_page_worker_fence()
  from public, anon, authenticated, service_role;

commit;
