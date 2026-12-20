-- Read-only projection of a source version's own latest recorded rights policy,
-- without intersecting parent restrictions. Also exposes who recorded that
-- version and when (recorded_by_user_id, recorded_at). Leaves
-- public.caseproof_rights_current (effective permissions) unchanged and never
-- returns firm authorization text.
-- NOT yet applied to caseproof-dev (pending review/apply via Supabase MCP).
begin;

create function public.caseproof_rights_recorded(
  p_case uuid, p_document uuid, p_version uuid
) returns jsonb language plpgsql security definer set search_path='' as $$
declare
  v_policy jsonb;
  v_actor uuid;
  v_recorded_at timestamptz;
begin
  -- Delegates auth/membership/grant/tenant/document/version validation and
  -- omission of raw authorization_reference text to the private raw projection.
  v_policy := public._rights_current_raw(p_case, p_document, p_version);
  if v_policy->>'policy_status' is distinct from 'present' then
    return v_policy;
  end if;
  select p.actor_user_id, p.created_at
    into v_actor, v_recorded_at
  from caseproof.cases c
  join caseproof.source_rights_policies p
    on p.org_id = c.org_id
   and p.case_id = c.id
   and p.document_id = p_document
   and p.version_id = p_version
   and p.policy_version = (v_policy->>'policy_version')::bigint
  where c.id = p_case and c.deleted_at is null;
  if not found or v_actor is null or v_recorded_at is null then
    raise exception 'rights unavailable' using errcode='42501';
  end if;
  return v_policy || jsonb_build_object(
    'recorded_by_user_id', v_actor,
    'recorded_at', to_jsonb(v_recorded_at)
  );
end $$;

revoke all on function public.caseproof_rights_recorded(uuid, uuid, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.caseproof_rights_recorded(uuid, uuid, uuid)
  to authenticated;

commit;
