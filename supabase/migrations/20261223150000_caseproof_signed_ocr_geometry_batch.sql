-- Bounded, signed read-only geometry lookup for the dossier report. This does
-- not alter historical sidecars, RLS or the single-page crop reader.
begin;

create function public.caseproof_signed_ocr_geometry_batch(
  p_case uuid, p_pages jsonb
) returns jsonb language plpgsql stable security invoker set search_path = '' as $$
declare
  v_entry jsonb;
  v_doc uuid;
  v_version uuid;
  v_page integer;
  v_sha text;
  v_key text;
  v_seen text[] := '{}'::text[];
  v_rights jsonb;
  v_rows jsonb := '[]'::jsonb;
  v_row jsonb;
  v_result jsonb;
  v_sidecar record;
  v_body_limit constant integer := 16785408; -- 16 MiB + 8192 JSON envelope bytes
  v_schema constant text := 'caseproof-signed-ocr-geometry-batch-v1';
begin
  if auth.uid() is null or coalesce(auth.jwt()->>'role','') <> 'authenticated'
     or coalesce(auth.jwt()->>'is_anonymous','false') = 'true'
     or p_case is null or jsonb_typeof(p_pages) is distinct from 'array'
     or octet_length(p_pages::text) > 4096 then
    raise exception 'geometry unavailable' using errcode = '42501';
  end if;
  if jsonb_array_length(p_pages) not between 1 and 8 then
    raise exception 'geometry unavailable' using errcode = '42501';
  end if;

  -- Validate every requested key and authorize all sources BEFORE returning
  -- even the split_required signal. Invalid or foreign source cannot masquerade
  -- as absent geometry. Existing RLS still filters the join and lookup below.
  for v_entry in select value from jsonb_array_elements(p_pages) loop
    if jsonb_typeof(v_entry) is distinct from 'object' then
      raise exception 'geometry unavailable' using errcode = '42501';
    end if;
    if (select count(*) from jsonb_object_keys(v_entry)) <> 3
       or jsonb_typeof(v_entry->'version_id') is distinct from 'string'
       or jsonb_typeof(v_entry->'original_sha256_hex') is distinct from 'string'
       or jsonb_typeof(v_entry->'page_number') is distinct from 'number'
       or (v_entry->>'version_id') !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
       or (v_entry->>'original_sha256_hex') !~ '^[0-9a-f]{64}$'
       or (v_entry->>'page_number') !~ '^[0-9]{1,3}$' then
      raise exception 'geometry unavailable' using errcode = '42501';
    end if;
    v_version := (v_entry->>'version_id')::uuid;
    v_page := (v_entry->>'page_number')::integer;
    v_sha := v_entry->>'original_sha256_hex';
    v_key := v_version::text || ':' || v_page::text;
    if v_page not between 1 and 300 or v_key = any(v_seen) then
      raise exception 'geometry unavailable' using errcode = '42501';
    end if;
    v_seen := array_append(v_seen, v_key);

    -- The version PK lookup retains its own RLS. The existing rights snapshot
    -- then independently proves the exact requested case/document/version,
    -- current matter grants and non-deleted/non-purging case. Avoid duplicating
    -- both document and case RLS trees in this lookup.
    select v.document_id into v_doc
    from caseproof.document_versions v
    where v.id = v_version and v.original_sha256_hex = v_sha
      and v.media_type = 'application/pdf' and v.bundle_role = 'exhibit';
    if not found then
      raise exception 'geometry unavailable' using errcode = '42501';
    end if;
    -- This existing authenticated STABLE snapshot uses the same statement's
    -- effective rights (no private ledger privileges granted to the caller).
    v_rights := public.caseproof_rights_snapshot(p_case, v_doc, v_version)->'effective';
    if v_rights->>'policy_status' is distinct from 'present'
       or v_rights->>'origin' is distinct from 'CLIENT_UPLOAD'
       or v_rights->>'classification' is distinct from 'CLIENT_CONFIDENTIAL'
       or v_rights->'process' is distinct from 'true'::jsonb
       or v_rights->'authorization_reference_present' is distinct from 'true'::jsonb then
      raise exception 'geometry unavailable' using errcode = '42501';
    end if;
  end loop;

  -- Read only exact primary-key matches. Keep the text payload untouched so
  -- the client can verify the exact original digest, geometry digest and page.
  -- Missing pages, including pages beyond the older sidecar storage limit, are
  -- explicit absent records, not evidence that an unreviewed page is correct.
  for v_entry in select value from jsonb_array_elements(p_pages) loop
    v_version := (v_entry->>'version_id')::uuid;
    v_page := (v_entry->>'page_number')::integer;
    v_sha := v_entry->>'original_sha256_hex';
    select s.original_sha256_hex, s.geometry_sha256_hex, s.coordinate_basis,
           s.word_count, s.payload into v_sidecar
    from caseproof.ocr_geometry_sidecars s
    where s.document_version_id = v_version and s.page_number = v_page;
    if found then
      if v_sidecar.original_sha256_hex is distinct from v_sha
         or octet_length(v_sidecar.payload) > 8388608
         or encode(sha256(convert_to(v_sidecar.payload,'UTF8')), 'hex')
            is distinct from v_sidecar.geometry_sha256_hex then
        raise exception 'geometry unavailable' using errcode = '42501';
      end if;
      v_row := jsonb_build_object(
        'version_id',v_version,'page_number',v_page,'original_sha256_hex',v_sha,
        'present',true,'geometry_sha256_hex',v_sidecar.geometry_sha256_hex,
        'coordinate_basis',v_sidecar.coordinate_basis,'word_count',v_sidecar.word_count,
        'payload',v_sidecar.payload);
    else
      v_row := jsonb_build_object(
        'version_id',v_version,'page_number',v_page,'original_sha256_hex',v_sha,
        'present',false,'geometry_sha256_hex',null,'coordinate_basis',null,
        'word_count',null,'payload',null);
    end if;
    v_rows := v_rows || jsonb_build_array(v_row);
    v_result := jsonb_build_object('schema',v_schema,'state','complete','rows',v_rows);
    if octet_length(v_result::text) > v_body_limit then
      if jsonb_array_length(p_pages) > 1 then
        return jsonb_build_object('schema',v_schema,'state','split_required','rows','[]'::jsonb);
      end if;
      raise exception 'geometry unavailable' using errcode = '42501';
    end if;
  end loop;
  return v_result;
end $$;
revoke all on function public.caseproof_signed_ocr_geometry_batch(uuid,jsonb)
  from public, anon, authenticated, service_role;
grant execute on function public.caseproof_signed_ocr_geometry_batch(uuid,jsonb) to authenticated;

commit;
