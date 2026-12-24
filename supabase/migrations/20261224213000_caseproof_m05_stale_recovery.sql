-- DEV fixture cleanup only. Never enumerate general Auth accounts or delete Storage metadata.
begin;

create function public.caseproof_m05_recovery_manifest(p_run uuid)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
 f caseproof._dev_journey_fixtures%rowtype;
 root_time timestamptz;
 c uuid;
 n int;
 entry record;
 uid uuid;
 role_name text;
 canonical_email text;
 absent text[] := '{}';
 paths text[] := '{}';
begin
 if auth.role() is distinct from 'service_role' or p_run is null then
   raise exception 'M05_SERVICE_ROLE_REQUIRED' using errcode='42501';
 end if;
 select created_at into strict root_time from caseproof.test_run_registry
 where run_id=p_run and resource_type='run' and resource_id=p_run::text for update;
 -- No active CI work: require both root and last durable resource to be stale.
 if root_time>=now()-interval '4 hours' or exists(select 1 from caseproof.test_run_registry
     where run_id=p_run and created_at>=now()-interval '4 hours') then
   raise exception 'M05_RUN_NOT_STALE' using errcode='42501';
 end if;
 select * into f from caseproof._dev_journey_fixtures where run_id=p_run;
 for entry in select resource_id,state from caseproof.test_run_registry where run_id=p_run
     and resource_type='auth_user' order by resource_id loop
   role_name:=split_part(entry.resource_id,':',1);
   if role_name not in ('owner','ungranted','foreign') then
     raise exception 'M05_UNKNOWN_AUTH_ROLE' using errcode='42501';
   end if;
   canonical_email:='caseproof-ci-'||role_name||'-'||p_run::text||'@example.com';
   if entry.resource_id=role_name||':'||canonical_email and entry.state='RESERVED' then
     if f.run_id is not null or exists(select 1 from auth.users where lower(email)=canonical_email) then
       raise exception 'M05_AUTH_RESERVATION_UNRESOLVED' using errcode='42501';
     end if;
     absent:=array_append(absent,entry.resource_id);
   else
     uid:=split_part(entry.resource_id,':',2)::uuid;
     if entry.resource_id<>role_name||':'||uid::text or entry.state<>'CREATED'
       or not exists(select 1 from auth.users where id=uid and email=canonical_email)
       or exists(select 1 from caseproof.test_run_registry where resource_type='auth_user'
          and run_id<>p_run and split_part(resource_id,':',2)=uid::text)
       or exists(select 1 from caseproof.organization_members m where m.user_id=uid and (
         f.run_id is null or m.org_id not in(f.org_id,f.foreign_org_id)))
       or exists(select 1 from caseproof._dev_journey_fixtures where run_id<>p_run
          and uid in(owner_id,guest_id,foreign_id))
       or (f.run_id is not null and uid<>case role_name when 'owner' then f.owner_id
          when 'ungranted' then f.guest_id else f.foreign_id end)
     then raise exception 'M05_AUTH_OWNERSHIP_CONFLICT' using errcode='42501'; end if;
   end if;
 end loop;
 if f.run_id is null then
   if exists(select 1 from caseproof.test_run_registry where run_id=p_run
      and resource_type in ('matter','storage_file')) then
     raise exception 'M05_FIXTURE_BINDING_MISSING' using errcode='42501';
   end if;
   return jsonb_build_object('storage_paths',paths,'absent_email_reservations',absent);
 end if;
 if exists(select 1 from (values('owner',f.owner_id),('ungranted',f.guest_id),('foreign',f.foreign_id)) roles(r,id)
    where not exists(select 1 from caseproof.test_run_registry t where t.run_id=p_run
       and t.resource_type='auth_user' and t.resource_id=r||':'||id::text and state='CREATED'))
   or exists(select 1 from caseproof.cases where org_id=f.foreign_org_id)
 then raise exception 'M05_FIXTURE_BINDING_INCOMPLETE' using errcode='42501'; end if;
 select count(*),(array_agg(id))[1] into n,c from caseproof.cases where org_id=f.org_id;
 if n>1 or (select count(*) from caseproof.test_run_registry where run_id=p_run and resource_type='matter')<>n then
   raise exception 'M05_AMBIGUOUS_MATTER_SCOPE' using errcode='42501';
 end if;
 if n=1 and (not exists(select 1 from caseproof.test_run_registry where run_id=p_run
          and resource_type='matter' and resource_id=c::text and state='CREATED')
      or not exists(select 1 from caseproof.cases where org_id=f.org_id and id=c and created_by_user=f.owner_id
        and effective_policy_version='caseproof-dev-txt-v1')
      or exists(select 1 from caseproof.test_run_registry where run_id<>p_run and resource_type='matter' and resource_id=c::text)
      or exists(select 1 from caseproof._dev_journey_operations where org_id=f.org_id and actor_id<>f.owner_id)
      or exists(select 1 from caseproof._m1_matter_grants where org_id=f.org_id and case_id=c and user_id<>f.owner_id)
      or exists(select 1 from caseproof.audit_events where org_id=f.org_id and case_id=c
         and (actor_type is distinct from 'human' or actor_user_id is distinct from f.owner_id))) then
   raise exception 'M05_MATTER_OWNERSHIP_CONFLICT' using errcode='42501';
 end if;
 -- Mirror the existing cleanup RPC's pre-deletion guard before returning any names.
 if n=1 and (exists(select 1 from caseproof.audit_events where case_id=c and action not in
     ('dev_matter_created','dev_bundle_registered','dev_txt_registered','dev_txt_ingested','dev_binary_ingested',
      'dev_unconfirmed_source','dev_authored_brief','dev_brief_corrected','m2_review_disposition','dossier_draft_reserved','dossier_draft_activated',
      'dossier_document_edit_reviewed','dossier_document_edit_reserved','source_rights_changed'))
    or exists(select 1 from caseproof._m1_matter_grants g
       where g.org_id=f.org_id and g.case_id=c and g.user_id<>f.owner_id)
    or exists(select 1 from caseproof.dossier_document_edit_reviews d
       where d.org_id=f.org_id and d.case_id=c
       and d.actor_id is distinct from f.owner_id)
    or exists(select 1 from caseproof.audit_events a
       where a.org_id=f.org_id and a.case_id=c
       and a.action in ('dossier_document_edit_reviewed','dossier_document_edit_reserved')
       and (a.event_schema_version is distinct from 'dossier-document-edit-v1'
         or a.actor_type is distinct from 'human'
         or a.actor_user_id is distinct from f.owner_id
         or not exists(
           select 1 from caseproof.dossier_document_edit_reviews d
           where d.org_id=f.org_id and d.case_id=c and d.actor_id=f.owner_id
             and d.command_sha256=a.input_sha256_hex
             and (a.action='dossier_document_edit_reviewed'
                  or exists(
                    select 1 from caseproof.dossier_draft_revisions r
                    where r.org_id=f.org_id and r.case_id=c and r.actor_id=f.owner_id
                    and r.command_sha256=d.command_sha256
                    and r.reference_id='doc-edit:'||d.request_id::text
                  ))
         )))
    or exists(select 1 from caseproof.audit_events a
       where a.org_id=f.org_id and a.case_id=c
       and (a.actor_type<>'human' or a.actor_user_id is distinct from f.owner_id))
    or exists(select 1 from caseproof._m1_exhibit_events e
       where e.org_id=f.org_id and e.case_id=c and e.actor_user_id<>f.owner_id)
    or exists(select 1 from caseproof._m2_check_runs ch
       where ch.org_id=f.org_id and ch.case_id=c and ch.actor_id<>f.owner_id)
    or exists(select 1 from caseproof.dossier_draft_revisions r
       where r.org_id=f.org_id and r.case_id=c and r.actor_id<>f.owner_id)
    or exists(select 1 from caseproof._dev_journey_operations op
       where op.org_id=f.org_id and op.actor_id<>f.owner_id)
    or exists(select 1 from caseproof._m2_brief_versions where case_id=c and
       (actor_id<>f.owner_id or parser_id<>'dev-ingested-txt-brief-v1'))
    or exists(select 1 from caseproof._m2_review_events where case_id=c and actor_id<>f.owner_id)
) then
   raise exception 'M05_UNRECOGNIZED_FIXTURE_ACTIVITY' using errcode='42501'; end if;
 -- A positive link requires the exact durable owner registration and immutable document version.
 -- Forward-journaled derivatives can instead match the owner's exact draft revision.
 -- Zero or multiple matches never authorize deleting that object. Never trust a prefix alone.
 for entry in select o.name,to_jsonb(o)->>'owner_id' as owner_id from storage.objects o where o.bucket_id='caseproof-originals-dev'
     and split_part(o.name,'/',1) in(f.org_id::text,f.foreign_org_id::text)
     order by o.name loop
   if entry.owner_id is distinct from f.owner_id::text or c is null or split_part(entry.name,'/',2)<>c::text then
     raise exception 'M05_UNOWNED_STORAGE' using errcode='42501';
   end if;
   if exists(select 1 from caseproof.test_run_registry t where t.run_id<>p_run and t.resource_type='storage_file' and t.resource_id=entry.name)
     or not exists(select 1 from caseproof.documents d join caseproof.document_versions v
          on v.document_id=d.id and v.org_id=d.org_id
         where d.case_id=c and d.org_id=f.org_id and entry.name=concat_ws('/',f.org_id,c,d.id,v.id,v.original_sha256_hex) and (
            1=(select count(*) from caseproof._dev_journey_operations op
             cross join lateral jsonb_array_elements(op.response->'sources') j
             where op.org_id=f.org_id and op.actor_id=f.owner_id and op.operation='bundle_register'
               and op.response->>'case_id'=c::text and j->>'document_id'=d.id::text and j->>'version_id'=v.id::text
               and j->>'sha256'=v.original_sha256_hex and j->>'media_type'=v.media_type
               and j->>'byte_length'=v.byte_length::text and j->>'role'=v.bundle_role and j->>'filename'=d.source_label)
            or (exists(select 1 from caseproof.test_run_registry t where t.run_id=p_run and t.resource_type='storage_file' and t.resource_id=entry.name)
              and exists(select 1 from caseproof.dossier_draft_revisions r
              where r.case_id=c and r.org_id=f.org_id and r.actor_id=f.owner_id and r.document_id=d.id and r.version_id=v.id
                and r.original_sha256=v.original_sha256_hex))))
   then raise exception 'M05_STORAGE_PROVENANCE_UNPROVED' using errcode='42501'; end if;
   paths:=array_append(paths,entry.name);
 end loop;
 -- The caller may retain prior exact paths to resume after a delete. They must not
 -- cause an HTTP DELETE against another org/matter, or an unverified existing object.
 if exists(select 1 from caseproof.test_run_registry t where t.run_id=p_run and t.resource_type='storage_file'
      and (c is null or split_part(t.resource_id,'/',1)<>f.org_id::text or split_part(t.resource_id,'/',2)<>c::text
           or t.resource_id !~ '^[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f]{64}$')) then
   raise exception 'M05_UNSCOPED_STORAGE_JOURNAL' using errcode='42501';
 end if;
 return jsonb_build_object('storage_paths',paths,'absent_email_reservations',absent);
end $$;

-- Removing the last retry marker and independent residue verification are atomic.
create function public.caseproof_m05_finish_empty(p_run uuid)
returns boolean language plpgsql security definer set search_path='' as $$
begin
 if auth.role() is distinct from 'service_role' or p_run is null then
   raise exception 'M05_SERVICE_ROLE_REQUIRED' using errcode='42501';
 end if;
 perform 1 from caseproof.test_run_registry where run_id=p_run and resource_type='run'
    and resource_id=p_run::text for update;
 if not found then return public.caseproof_m05_verify_empty(p_run); end if;
 delete from caseproof.test_run_registry where run_id=p_run and resource_type='run' and resource_id=p_run::text;
 if public.caseproof_m05_verify_empty(p_run) is distinct from true then
   raise exception 'M05_FINAL_RESIDUAL' using errcode='42501';
 end if;
 return true;
end $$;

revoke all on function public.caseproof_m05_recovery_manifest(uuid) from public,anon,authenticated,service_role;
revoke all on function public.caseproof_m05_finish_empty(uuid) from public,anon,authenticated,service_role;
grant execute on function public.caseproof_m05_recovery_manifest(uuid) to service_role;
grant execute on function public.caseproof_m05_finish_empty(uuid) to service_role;
commit;
