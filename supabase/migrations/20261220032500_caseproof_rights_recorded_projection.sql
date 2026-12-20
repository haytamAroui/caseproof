-- Atomic read-only snapshot of a source version's recorded AND effective
-- rights policy from a single statement snapshot. Eliminates torn reads between
-- separate recorded/effective RPC calls, exposes inherited_from_version_id so
-- trigger-copied rows are never misattributed as manual decisions, exposes
-- effective_block_reason, exposes who recorded the version and when
-- (recorded_by_user_id, recorded_at), and enforces purge_started_at is null.
-- Leaves public.caseproof_rights_current and public._rights_current_raw
-- unchanged and never returns firm authorization_reference text.
-- NOT yet applied to caseproof-dev (pending review/apply via Supabase MCP).
begin;

create function public.caseproof_rights_snapshot(
  p_case uuid, p_document uuid, p_version uuid
) returns jsonb language plpgsql security definer set search_path='' as $$
declare
  v_recorded jsonb;
  v_effective jsonb;
  v_actor uuid;
  v_recorded_at timestamptz;
  v_inherited_from uuid;
  v_current uuid := p_version;
  v_parent uuid;
  v_parent_policy jsonb;
  v_depth integer := 0;
  v_block_reason text := null;
  v_purge_started timestamptz;
begin
  -- _rights_current_raw enforces fresh auth.uid(), non-anonymous authenticated
  -- JWT, active org membership + matter grant (case:read, evidence:read),
  -- tenant/document/version match, c.deleted_at is null, and omits raw
  -- authorization_reference text.
  v_recorded := public._rights_current_raw(p_case, p_document, p_version);
  v_effective := public.caseproof_rights_current(p_case, p_document, p_version);

  select c.purge_started_at into v_purge_started
  from caseproof.cases c
  where c.id = p_case and c.deleted_at is null;
  if not found or v_purge_started is not null then
    raise exception 'rights unavailable' using errcode='42501';
  end if;

  if v_recorded->>'policy_status' is distinct from 'present' then
    return jsonb_build_object(
      'recorded', jsonb_build_object('policy_status', 'missing'),
      'effective', jsonb_build_object('policy_status', 'missing'),
      'effective_parent_policy_versions', '[]'::jsonb,
      'effective_block_reason', 'self_missing',
      'recorded_by_user_id', null,
      'recorded_at', null,
      'inherited_from_version_id', null
    );
  end if;

  select p.actor_user_id, p.created_at, p.inherited_from_version_id
    into v_actor, v_recorded_at, v_inherited_from
  from caseproof.cases c
  join caseproof.source_rights_policies p
    on p.org_id = c.org_id
   and p.case_id = c.id
   and p.document_id = p_document
   and p.version_id = p_version
   and p.policy_version = (v_recorded->>'policy_version')::bigint
  where c.id = p_case and c.deleted_at is null and c.purge_started_at is null;
  if not found or v_actor is null or v_recorded_at is null then
    raise exception 'rights unavailable' using errcode='42501';
  end if;

  if v_effective->>'policy_status' is distinct from 'present' then
    -- Determine exact parent block reason along the same ancestry chain used by
    -- public.caseproof_rights_current (without trusting client hints).
    v_block_reason := 'parent_missing';
    loop
      select r.parent_version_id into v_parent
      from caseproof.dossier_draft_revisions r
      join caseproof.documents d
        on d.org_id = r.org_id and d.id = r.document_id and d.case_id = r.case_id
      where r.case_id = p_case and r.document_id = p_document
        and r.version_id = v_current;
      exit when not found;
      if v_parent is null or v_parent = v_current or v_depth >= 32 then
        raise exception 'invalid derivative rights ancestry' using errcode='42501';
      end if;
      v_parent_policy := public._rights_current_raw(p_case, p_document, v_parent);
      if v_parent_policy->>'policy_status' is distinct from 'present' then
        v_block_reason := 'parent_missing';
        exit;
      end if;
      if v_parent_policy->>'origin' is distinct from v_recorded->>'origin'
        or v_parent_policy->>'classification' is distinct from v_recorded->>'classification' then
        v_block_reason := 'parent_classification_mismatch';
        exit;
      end if;
      v_current := v_parent;
      v_depth := v_depth + 1;
    end loop;
  end if;

  return jsonb_build_object(
    'recorded', v_recorded,
    'effective', case
      when v_effective->>'policy_status' = 'present'
        then v_effective - 'effective_parent_policy_versions'
      else jsonb_build_object('policy_status', 'missing')
    end,
    'effective_parent_policy_versions', coalesce(
      v_effective->'effective_parent_policy_versions',
      '[]'::jsonb
    ),
    'effective_block_reason', v_block_reason,
    'recorded_by_user_id', v_actor,
    'recorded_at', to_jsonb(v_recorded_at),
    'inherited_from_version_id', v_inherited_from
  );
end $$;

revoke all on function public.caseproof_rights_snapshot(uuid, uuid, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.caseproof_rights_snapshot(uuid, uuid, uuid)
  to authenticated;

commit;
