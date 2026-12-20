-- Read-only projection of a source version's own latest recorded rights policy,
-- without intersecting parent restrictions. Leaves public.caseproof_rights_current
-- (effective permissions) unchanged and never returns firm authorization text.
-- NOT yet applied to caseproof-dev (pending review/apply via Supabase MCP).
begin;

create function public.caseproof_rights_recorded(
  p_case uuid, p_document uuid, p_version uuid
) returns jsonb language plpgsql security definer set search_path='' as $$
begin
  -- Delegates directly to the private raw projection, which enforces fresh
  -- signed auth.uid(), non-anonymous JWT, active org membership, active matter
  -- grant (case:read, evidence:read), tenant/document/version match and omits
  -- raw authorization_reference text.
  return public._rights_current_raw(p_case, p_document, p_version);
end $$;

revoke all on function public.caseproof_rights_recorded(uuid, uuid, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.caseproof_rights_recorded(uuid, uuid, uuid)
  to authenticated;

commit;
