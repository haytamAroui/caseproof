-- DEV fixture cleanup only. Never enumerate general Auth accounts or delete Storage metadata.
begin;

create function public.caseproof_m05_recovery_manifest(p_run uuid)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
 f caseproof._dev_journey_fixtures%rowtype;
 root_time timestamptz;
 c uuid;
 proven uuid[] := '{}';
 absent_cases uuid[] := '{}';
 absent_accounts text[] := '{}';
 retained text[] := '{}';
 deletable text[] := '{}';
 entry record;
 uid uuid;
 role_name text;
 canonical_email text;
 absent text[] := '{}';
 paths text[] := '{}';
 prefixes text[] := '{}';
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
        or (f.run_id is not null and uid<>case role_name when 'owner' then f.owner_id
           when 'ungranted' then f.guest_id else f.foreign_id end)
     then raise exception 'M05_AUTH_OWNERSHIP_CONFLICT' using errcode='42501'; end if;
     -- Legacy DEV fixtures journaled only a borrowed CI owner. Non-run-scoped
     -- identities are RETAINED, never deleted, including the last such fixture.
     if f.run_id is not null and role_name='owner' and uid=f.owner_id
        and exists(select 1 from auth.users where id=uid and email ~ '^caseproof-ci-[a-zA-Z0-9._+-]+@example[.]com$'
           and position(p_run::text in email)=0)
     then retained:=array_append(retained,entry.resource_id); continue; end if;
     if exists(select 1 from caseproof.test_run_registry where resource_type='auth_user'
          and run_id<>p_run and split_part(resource_id,':',2)=uid::text)
       or exists(select 1 from caseproof.organization_members m where m.user_id=uid and (
         f.run_id is null or m.org_id not in(f.org_id,f.foreign_org_id)))
       or exists(select 1 from caseproof._dev_journey_fixtures where run_id<>p_run
          and uid in(owner_id,guest_id,foreign_id))
     then raise exception 'M05_AUTH_OWNERSHIP_CONFLICT' using errcode='42501'; end if;
     if exists(select 1 from auth.users where id=uid and email=canonical_email) then
       deletable:=array_append(deletable,entry.resource_id);
     elsif f.run_id is null and not exists(select 1 from auth.users where id=uid or lower(email)=canonical_email) then
       absent_accounts:=array_append(absent_accounts,entry.resource_id);
     else raise exception 'M05_AUTH_PAIR_UNPROVED' using errcode='42501'; end if;
   end if;
 end loop;
 if f.run_id is null then
   if exists(select 1 from caseproof.test_run_registry where run_id=p_run and resource_type='storage_file') then
     raise exception 'M05_FIXTURE_BINDING_MISSING' using errcode='42501';
   end if;
   for entry in select resource_id,state from caseproof.test_run_registry where run_id=p_run and resource_type='matter' loop
     c:=entry.resource_id::uuid;
     if c::text<>entry.resource_id or entry.state<>'CREATED'
       or exists(select 1 from caseproof.cases where id=c)
       or exists(select 1 from caseproof._m1_matter_grants where case_id=c)
       or exists(select 1 from caseproof.audit_events where case_id=c)
       or exists(select 1 from caseproof._dev_journey_operations where response->>'case_id'=c::text)
       or exists(select 1 from storage.objects where bucket_id='caseproof-originals-dev' and split_part(name,'/',2)=c::text)
       or exists(select 1 from caseproof.test_run_registry where run_id<>p_run and resource_type='matter' and resource_id=c::text)
     then raise exception 'M05_CASE_ABSENCE_UNPROVED' using errcode='42501'; end if;
     absent_cases:=array_append(absent_cases,c);
   end loop;
   return jsonb_build_object('storage_paths',paths,'storage_prefixes',prefixes,'absent_email_reservations',absent,
     'absent_auth_accounts',absent_accounts,'retained_shared_auth',retained,'deletable_auth_accounts',deletable,
     'proven_matter_ids',proven,'absent_matters',absent_cases);
 end if;
 if (cardinality(retained)=0 and exists(select 1 from (values('owner',f.owner_id),('ungranted',f.guest_id),('foreign',f.foreign_id)) roles(r,id)
    where not exists(select 1 from caseproof.test_run_registry t where t.run_id=p_run
       and t.resource_type='auth_user' and t.resource_id=r||':'||id::text and state='CREATED')))
    or (cardinality(retained)>0 and cardinality(deletable)>0)
    or f.org_id=f.foreign_org_id or f.created_at>=now()-interval '4 hours'
    or exists(select 1 from caseproof._dev_journey_fixtures x where x.run_id<>p_run
         and (x.org_id in(f.org_id,f.foreign_org_id) or x.foreign_org_id in(f.org_id,f.foreign_org_id)))
    or exists(select 1 from caseproof.organization_members m where
        (m.org_id=f.org_id and m.user_id not in(f.owner_id,f.guest_id))
        or (m.org_id=f.foreign_org_id and m.user_id<>f.foreign_id))
    or exists(select 1 from caseproof.cases where org_id=f.foreign_org_id)
    or exists(select 1 from caseproof._dev_journey_operations where org_id=f.foreign_org_id or (org_id=f.org_id and actor_id<>f.owner_id))
 then raise exception 'M05_FIXTURE_BINDING_INCOMPLETE' using errcode='42501'; end if;
 -- Reused fixture owners can still act without advancing the resource journal.
 -- Require quiescence of the actual tenant's matters, durable operations and audit trail.
 if exists(select 1 from caseproof.cases t where t.org_id in(f.org_id,f.foreign_org_id)
       and greatest(t.created_at,t.updated_at)>=now()-interval '4 hours')
   or exists(select 1 from caseproof._dev_journey_operations t where t.org_id in(f.org_id,f.foreign_org_id)
       and t.created_at>=now()-interval '4 hours')
   or exists(select 1 from caseproof.audit_events t where t.org_id in(f.org_id,f.foreign_org_id)
       and t.occurred_at>=now()-interval '4 hours')
 then raise exception 'M05_RECENT_FIXTURE_ACTIVITY' using errcode='42501'; end if;
 -- Every matter, including a crash before its journal write, must have an exact
 -- insert receipt AND matching owner audit. Journal membership alone never suffices.
 for c in select id from caseproof.cases where org_id=f.org_id order by id loop
   if not exists(select 1 from caseproof.cases where org_id=f.org_id and id=c and created_by_user=f.owner_id
        and effective_policy_version='caseproof-dev-txt-v1' and legal_hold is false
        and deleted_at is null and purge_started_at is null)
      or 1<>(select count(*) from caseproof._dev_journey_operations op join caseproof.audit_events a
         on a.org_id=op.org_id and a.case_id=c and a.actor_type='human' and a.actor_user_id=op.actor_id
         and a.correlation_id=op.request_id and a.input_sha256_hex=op.input_sha
         and a.action='dev_matter_created' and a.event_schema_version='dev-txt-v1'
         where op.org_id=f.org_id and op.actor_id=f.owner_id and op.operation='create'
         and op.response->>'org_id'=f.org_id::text and op.response->>'case_id'=c::text)
      or exists(select 1 from caseproof.test_run_registry where run_id<>p_run and resource_type='matter' and resource_id=c::text)
      or exists(select 1 from caseproof.audit_events where org_id=f.org_id and case_id=c
         and (actor_type is distinct from 'human' or actor_user_id is distinct from f.owner_id))
   then raise exception 'M05_MATTER_OWNERSHIP_CONFLICT' using errcode='42501'; end if;
   if exists(select 1 from caseproof._m2_correction_plans where org_id=f.org_id and case_id=c)
      or exists(select 1 from caseproof.idempotency_records where org_id=f.org_id and case_id=c)
      or exists(select 1 from caseproof.matter_condition_specs where org_id=f.org_id and case_id=c)
   then raise exception 'M05_UNSUPPORTED_DEPENDENTS' using errcode='42501'; end if;
   -- The DEV-only historical document-editor migration is deliberately absent in
   -- fresh canonical replay. Never infer that an edit audit is safe without its
   -- real review table; avoid referencing a missing table for ordinary no-edit runs.
   if to_regclass('caseproof.dossier_document_edit_reviews') is null then
     if exists(select 1 from caseproof.audit_events a
         where a.org_id=f.org_id and a.case_id=c
         and a.action in ('dossier_document_edit_reviewed','dossier_document_edit_reserved')) then
       raise exception 'M05_EDIT_PROVENANCE_UNAVAILABLE' using errcode='42501'; end if;
   else
    if exists(select 1 from caseproof.dossier_document_edit_reviews d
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
    then raise exception 'M05_UNRECOGNIZED_DOCUMENT_EDIT' using errcode='42501'; end if;
   end if;
 -- Mirror the existing cleanup RPC's pre-deletion guard before returning any names.
 if (exists(select 1 from caseproof.audit_events where case_id=c and action not in
     ('dev_matter_created','dev_bundle_registered','dev_txt_registered','dev_txt_ingested','dev_binary_ingested',
      'dev_unconfirmed_source','dev_authored_brief','dev_brief_corrected','m2_review_disposition','dossier_draft_reserved','dossier_draft_activated',
      'dossier_document_edit_reviewed','dossier_document_edit_reserved','source_rights_changed'))
    or exists(select 1 from caseproof._m1_matter_grants g
       where g.org_id=f.org_id and g.case_id=c and g.user_id<>f.owner_id)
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
   proven:=array_append(proven,c);
   prefixes:=array_append(prefixes,f.org_id::text||'/'||c::text);
 end loop;
 if exists(select 1 from caseproof.test_run_registry t where t.run_id=p_run and t.resource_type='matter'
       and (t.state<>'CREATED' or not(t.resource_id=any(proven::text[])))) then
   raise exception 'M05_UNSCOPED_MATTER_JOURNAL' using errcode='42501'; end if;
 -- A positive link requires the exact durable owner registration and immutable document version.
 -- Forward-journaled derivatives can instead match the owner's exact draft revision.
 -- Zero or multiple matches never authorize deleting that object. Never trust a prefix alone.
 for entry in select o.name,to_jsonb(o)->>'owner_id' as owner_id,
      (to_jsonb(o)->>'created_at')::timestamptz as created_at,
      (to_jsonb(o)->>'updated_at')::timestamptz as updated_at from storage.objects o where o.bucket_id='caseproof-originals-dev'
     and split_part(o.name,'/',1) in(f.org_id::text,f.foreign_org_id::text)
     order by o.name loop
   if entry.created_at is null or entry.updated_at is null
      or greatest(entry.created_at,entry.updated_at)>=now()-interval '4 hours'
   then raise exception 'M05_STORAGE_NOT_STALE' using errcode='42501'; end if;
   c:=split_part(entry.name,'/',2)::uuid;
   if c is null or not(c=any(proven)) or split_part(entry.name,'/',1)<>f.org_id::text or entry.owner_id is distinct from f.owner_id::text or c is null or split_part(entry.name,'/',2)<>c::text then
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
      and (split_part(t.resource_id,'/',1)<>f.org_id::text or not(split_part(t.resource_id,'/',2)=any(proven::text[]))
           or t.resource_id !~ '^[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f]{64}$')) then
   raise exception 'M05_UNSCOPED_STORAGE_JOURNAL' using errcode='42501';
 end if;
 return jsonb_build_object('storage_paths',paths,'storage_prefixes',prefixes,'absent_email_reservations',absent,
     'absent_auth_accounts',absent_accounts,'retained_shared_auth',retained,'deletable_auth_accounts',deletable,
     'proven_matter_ids',proven,'absent_matters',absent_cases);
end $$;

-- Post-storage transaction: all source objects must already have been deleted through
-- the Storage API. Never delete an Auth identity here. Borrowed CI accounts remain.
create function public.caseproof_m05_cleanup_stale_journey(p_run uuid,p_owner uuid)
returns boolean language plpgsql security definer set search_path='' as $cleanup$
declare
 v caseproof._dev_journey_fixtures%rowtype;
 c uuid;
 manifest jsonb;
begin
 if auth.role() is distinct from 'service_role' or p_run is null or p_owner is null then
   raise exception 'M05_SERVICE_ROLE_REQUIRED' using errcode='42501'; end if;
 perform 1 from caseproof.test_run_registry where run_id=p_run and resource_type='run'
    and resource_id=p_run::text for update;
 if not found then raise exception 'M05_ROOT_MISSING' using errcode='42501'; end if;
 select * into v from caseproof._dev_journey_fixtures where run_id=p_run for update;
 if v.run_id is not null then
   if v.owner_id<>p_owner then raise exception 'M05_OWNER_MISMATCH' using errcode='42501'; end if;
   -- Serialize inclusion of new matters/memberships on both fixture organizations.
   perform 1 from caseproof.organizations where id in(v.org_id,v.foreign_org_id) order by id for update;
   perform 1 from caseproof.cases where org_id in(v.org_id,v.foreign_org_id) order by id for update;
 end if;
 manifest:=public.caseproof_m05_recovery_manifest(p_run);
 if jsonb_array_length(manifest->'storage_paths')<>0 or exists(select 1 from caseproof.test_run_registry where
       run_id=p_run and resource_type='storage_file') then
   raise exception 'M05_STORAGE_NOT_EMPTY' using errcode='42501'; end if;
 if v.run_id is null then
   return (manifest->'deletable_auth_accounts') ? ('owner:'||p_owner::text) or
          (manifest->'absent_auth_accounts') ? ('owner:'||p_owner::text);
 end if;
 for c in select value::uuid from jsonb_array_elements_text(manifest->'proven_matter_ids') as entry(value) loop
   perform set_config('caseproof.dev_review_cleanup','single_fixture',true);
   delete from caseproof._m2_review_receipts where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_review_events where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_review_heads where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_check_runs where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_brief_assertions where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_brief_references where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_brief_events where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_brief_heads where org_id=v.org_id and case_id=c;
   delete from caseproof._m2_brief_versions where org_id=v.org_id and case_id=c;
   delete from caseproof._m1_exhibit_events where org_id=v.org_id and case_id=c;
   delete from caseproof._m1_exhibit_heads where org_id=v.org_id and case_id=c;
   -- Parsed manifests cascade with their exact parent source.
   delete from caseproof._dev_journey_sources where org_id=v.org_id and case_id=c;
   delete from caseproof.audit_events where org_id=v.org_id and case_id=c;
   delete from caseproof.document_versions where org_id=v.org_id and document_id in
      (select id from caseproof.documents where org_id=v.org_id and case_id=c);
   delete from caseproof.documents where org_id=v.org_id and case_id=c;
   delete from caseproof._m1_matter_grants where org_id=v.org_id and case_id=c;
   delete from caseproof.cases where org_id=v.org_id and id=c;
   perform set_config('caseproof.dev_review_cleanup','',true);
 end loop;
 -- The loop and all registry retirements share the same transaction. On any failure
 -- both the fixture and all retry evidence survive. Do not remove any Auth identity.
 delete from caseproof._dev_journey_operations where org_id=v.org_id;
 delete from caseproof.organization_members where org_id in(v.org_id,v.foreign_org_id);
 delete from caseproof._dev_journey_fixtures where run_id=p_run and owner_id=p_owner;
 delete from caseproof.organizations where id in(v.org_id,v.foreign_org_id);
 delete from caseproof.test_run_registry where run_id=p_run and (
    (resource_type='auth_user' and (manifest->'retained_shared_auth') ? resource_id) or
    (resource_type='matter' and (manifest->'proven_matter_ids') ? resource_id));
 return true;
end $cleanup$;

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
 if exists(select 1 from caseproof.test_run_registry where run_id=p_run and created_at>=now()-interval '4 hours')
 then raise exception 'M05_RUN_NOT_STALE' using errcode='42501'; end if;
 delete from caseproof.test_run_registry where run_id=p_run and resource_type='run' and resource_id=p_run::text;
 if public.caseproof_m05_verify_empty(p_run) is distinct from true then
   raise exception 'M05_FINAL_RESIDUAL' using errcode='42501';
 end if;
 return true;
end $$;

revoke all on function public.caseproof_m05_cleanup_stale_journey(uuid,uuid) from public,anon,authenticated,service_role;
grant execute on function public.caseproof_m05_cleanup_stale_journey(uuid,uuid) to service_role;
revoke all on function public.caseproof_m05_recovery_manifest(uuid) from public,anon,authenticated,service_role;
revoke all on function public.caseproof_m05_finish_empty(uuid) from public,anon,authenticated,service_role;
grant execute on function public.caseproof_m05_recovery_manifest(uuid) to service_role;
grant execute on function public.caseproof_m05_finish_empty(uuid) to service_role;
commit;
