-- Additive bounded rights read: the same caller and statement snapshot for
-- every exact requested source version. No change to grants, mutation gates,
-- final export authority or the original single-source RPCs.
begin;

create function public.caseproof_rights_bundle_snapshot(
  p_case uuid, p_sources jsonb
) returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare
  item jsonb;
  v_document uuid;
  v_version uuid;
  v_seen uuid[] := array[]::uuid[];
  v_result jsonb := '[]'::jsonb;
  v_policy jsonb;
  v_uuid constant text := '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';
  v_nil constant uuid := '00000000-0000-0000-0000-000000000000';
begin
  if auth.uid() is null or coalesce(auth.jwt()->>'role','') <> 'authenticated'
     or coalesce(auth.jwt()->>'is_anonymous','false') = 'true'
     or p_case is null or p_case = v_nil
     or jsonb_typeof(p_sources) is distinct from 'array' then
    raise exception 'rights unavailable' using errcode='42501';
  end if;
  if jsonb_array_length(p_sources) not between 1 and 52
     or octet_length(p_sources::text) > 16384 then
    raise exception 'rights unavailable' using errcode='42501';
  end if;

  -- Each source is resolved again through the established signed reader.
  -- Deliberately allow an exact historical subset (including two distinct
  -- revisions of the same document); never use a client-supplied policy.
  for item in select value from jsonb_array_elements(p_sources) with ordinality
    order by ordinality
  loop
    if jsonb_typeof(item) is distinct from 'object' then
      raise exception 'rights unavailable' using errcode='42501';
    end if;
    if item - array['document_id','version_id'] <> '{}'::jsonb
       or jsonb_typeof(item->'document_id') is distinct from 'string'
       or jsonb_typeof(item->'version_id') is distinct from 'string'
       or (item->>'document_id') !~ v_uuid
       or (item->>'version_id') !~ v_uuid then
      raise exception 'rights unavailable' using errcode='42501';
    end if;
    v_document := (item->>'document_id')::uuid;
    v_version := (item->>'version_id')::uuid;
    if v_document = v_nil or v_version = v_nil or v_version = any(v_seen) then
      raise exception 'rights unavailable' using errcode='42501';
    end if;
    v_seen := array_append(v_seen,v_version);
    -- Both functions are STABLE. Do not call the legacy VOLATILE
    -- current-policy RPC, which can read different committed snapshots.
    v_policy := public.caseproof_rights_snapshot(p_case,v_document,v_version)->'effective';
    if jsonb_typeof(v_policy) is distinct from 'object'
       or coalesce(v_policy->>'policy_status','') not in ('present','missing') then
      raise exception 'rights unavailable' using errcode='42501';
    end if;
    -- The signed gate consumes only the effective flags and version. Do not
    -- expose recorded actor/time, inherited source IDs or mandate text.
    v_result := v_result || jsonb_build_array(jsonb_build_object(
      'document_id',v_document,'version_id',v_version,'policy',v_policy
    ));
  end loop;
  return jsonb_build_object('case_id',p_case,'sources',v_result);
end $$;

revoke all on function public.caseproof_rights_bundle_snapshot(uuid,jsonb)
  from public,anon,authenticated,service_role;
grant execute on function public.caseproof_rights_bundle_snapshot(uuid,jsonb)
  to authenticated;

commit;