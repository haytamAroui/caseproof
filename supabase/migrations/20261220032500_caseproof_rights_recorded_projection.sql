-- Recorded and effective source rights, from the calling statement's snapshot.
-- Deliberately do not call the legacy VOLATILE RPCs: their nested queries can
-- observe newer commits at READ COMMITTED. No authorization to act is conferred
-- by this read model; mutation/worker/export gates independently recheck rights.
begin;

create function public.caseproof_rights_snapshot(
  p_case uuid, p_document uuid, p_version uuid
) returns jsonb language plpgsql stable security definer set search_path='' as $$
declare
  v_user uuid := auth.uid();
  v_org uuid;
  v_current uuid := p_version;
  v_parent uuid;
  v_seen uuid[] := array[p_version];
  v_depth integer := 0;
  v_policy caseproof.source_rights_policies%rowtype;
  v_missing constant jsonb := '{"policy_status":"missing"}'::jsonb;
  v_recorded jsonb := v_missing;
  v_effective jsonb := v_missing;
  v_versions jsonb := '[]'::jsonb;
  v_reason text;
  v_actor uuid;
  v_recorded_at timestamptz;
  v_inherited uuid;
begin
  if v_user is null or coalesce(auth.jwt()->>'role','') <> 'authenticated'
     or coalesce(auth.jwt()->>'is_anonymous','false') = 'true'
     or p_case is null or p_document is null or p_version is null then
    raise exception 'rights unavailable' using errcode='42501';
  end if;

  -- Mirror the signed read boundary of _rights_current_raw; also exclude
  -- a matter being purged. Both grant checks are specific to this caller.
  select c.org_id into v_org
  from caseproof.cases c
  join caseproof.organization_members m on m.org_id=c.org_id
    and m.user_id=v_user and m.active
    and m.actions @> array['case:read','evidence:read']::text[]
  join caseproof._m1_matter_grants g on g.org_id=c.org_id and g.case_id=c.id
    and g.user_id=v_user and g.active
    and g.permissions @> array['case:read','evidence:read']::text[]
  join caseproof.documents d on d.org_id=c.org_id and d.case_id=c.id
    and d.id=p_document
  where c.id=p_case and c.deleted_at is null and c.purge_started_at is null;
  if not found then
    raise exception 'rights unavailable' using errcode='42501';
  end if;

  loop
    -- Every version, including every ancestor, must belong to this exact
    -- document and tenant. A missing version is not a missing policy.
    perform 1 from caseproof.document_versions v
      where v.org_id=v_org and v.document_id=p_document and v.id=v_current;
    if not found then
      raise exception 'rights unavailable' using errcode='42501';
    end if;
    select p.* into v_policy from caseproof.source_rights_policies p
      where p.org_id=v_org and p.case_id=p_case and p.document_id=p_document
        and p.version_id=v_current
      order by p.policy_version desc limit 1;
    if not found then
      v_reason := case when v_depth=0 then 'self_missing' else 'parent_missing' end;
      exit;
    end if;

    if v_depth=0 then
      v_actor := v_policy.actor_user_id;
      v_recorded_at := v_policy.created_at;
      v_inherited := v_policy.inherited_from_version_id;
      if v_actor is null or v_recorded_at is null then
        raise exception 'rights unavailable' using errcode='42501';
      end if;
      v_recorded := jsonb_build_object(
        'policy_status','present','policy_version',v_policy.policy_version,
        'origin',v_policy.origin,'classification',v_policy.classification,
        'authorization_reference_present',v_policy.authorization_reference is not null,
        'process',v_policy.process,'indexForSearch',v_policy.index_for_search,
        'useAcrossMatters',v_policy.use_across_matters,'export',v_policy.export_same_matter
      );
      v_effective := v_recorded;
    else
      if v_policy.origin::text is distinct from (v_recorded->>'origin')
        or v_policy.classification::text is distinct from (v_recorded->>'classification') then
        v_reason := 'parent_classification_mismatch';
        exit;
      end if;
      -- An ancestor can only narrow the child's recorded rights.
      v_effective := v_effective || jsonb_build_object(
        'authorization_reference_present',
          (v_effective->>'authorization_reference_present')::boolean and v_policy.authorization_reference is not null,
        'process',(v_effective->>'process')::boolean and v_policy.process,
        'indexForSearch',(v_effective->>'indexForSearch')::boolean and v_policy.index_for_search,
        'useAcrossMatters',(v_effective->>'useAcrossMatters')::boolean and v_policy.use_across_matters,
        'export',(v_effective->>'export')::boolean and v_policy.export_same_matter
      );
      v_versions := v_versions || jsonb_build_array(jsonb_build_object(
        'version_id',v_current,'policy_version',v_policy.policy_version));
    end if;

    select r.parent_version_id into v_parent from caseproof.dossier_draft_revisions r
      where r.org_id=v_org and r.case_id=p_case and r.document_id=p_document and r.version_id=v_current;
    exit when not found;
    if v_parent is null or v_parent=any(v_seen) or v_depth>=32 then
      raise exception 'invalid derivative rights ancestry' using errcode='42501';
    end if;
    v_seen := array_append(v_seen,v_parent);
    v_current := v_parent;
    v_depth := v_depth+1;
  end loop;

  return jsonb_build_object(
    'recorded',v_recorded,
    'effective',case when v_reason is null then v_effective else v_missing end,
    'effective_parent_policy_versions',case when v_reason is null then v_versions else '[]'::jsonb end,
    'effective_block_reason',v_reason,
    'recorded_by_user_id',v_actor,'recorded_at',v_recorded_at,
    'inherited_from_version_id',v_inherited
  );
end $$;

revoke all on function public.caseproof_rights_snapshot(uuid, uuid, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.caseproof_rights_snapshot(uuid, uuid, uuid)
  to authenticated;

commit;
