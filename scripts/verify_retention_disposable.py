"""Full migration + negative retention SQL tests, disposable PostgreSQL only."""
from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg

from scripts.verify_s2_002_database import SCHEMA_BOOTSTRAP, _env, _run

ROOT = Path(__file__).resolve().parents[1]


def ack_fixture(actor: str, release_id: str, snapshot: str) -> dict[str, str]:
    return {
        "schema": "caseproof-release-ack-v1",
        "intent": "AUTHORIZE_REVIEW_RECORD_RELEASE",
        "actor_id": actor,
        "actor_label": f"Account {actor}",
        "actor_label_type": "account_id",
        "release_id": release_id,
        "snapshot_hash": snapshot,
        "release_type": "complete_review",
        "acknowledged_at": datetime.now(UTC).isoformat(),
        "notice": "Synthetic disposable fixture records release intent, not legal approval.",
    }


def _verify_rights_snapshot_concurrency(guest, owner, org, case, doc, version, restrictive_policy):
    """Call the installed RPC using the signed role; no pause hooks in the RPC."""
    snapshot = "select public.caseproof_rights_snapshot(%s::uuid,%s::uuid,%s::uuid)"
    args = (case, doc, version)

    def signed(connection, user):
        connection.execute("set local role authenticated")
        connection.execute("select set_config('request.jwt.claim.sub',%s,true)", (user,))
        connection.execute("select set_config('request.jwt.claims',%s,true)",
                           ('{"role":"authenticated"}',))

    def race(writer_action):
        with psycopg.connect() as reader, psycopg.connect() as writer:
            # At READ COMMITTED, a new SQL statement gets a new snapshot. Hold
            # this statement after its snapshot begins but before the RPC runs.
            reader.execute("set transaction isolation level read committed")
            reader.execute("set local statement_timeout='15s'")
            signed(reader, guest)
            key = uuid4().int & ((1 << 63) - 1)
            writer.execute("select pg_advisory_xact_lock(%s::bigint)", (key,))
            observed = []
            errors = []

            def read_pinned():
                try:
                    row = reader.execute(
                        "with gate as materialized ("
                        "select %s::uuid as version, pg_advisory_xact_lock(%s::bigint)) "
                        "select public.caseproof_rights_snapshot(%s::uuid,%s::uuid,gate.version) "
                        "from gate", (version, key, case, doc),
                    ).fetchone()
                    observed.append(row[0])
                except Exception as exc:
                    errors.append(exc)

            thread = threading.Thread(target=read_pinned)
            thread.start()
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    blocked = writer.execute(
                        "select pg_backend_pid()=any(pg_blocking_pids(%s))",
                        (reader.info.backend_pid,),
                    ).fetchone()[0]
                    if blocked:
                        break
                    time.sleep(0.02)
                else:
                    raise AssertionError("snapshot reader did not reach deterministic barrier")
                writer_action(writer)
                writer.commit()  # commits change and releases barrier atomically
            finally:
                writer.rollback()  # also releases barrier if setup/writer failed
                thread.join(timeout=17)
            if thread.is_alive():
                raise AssertionError("rights reader did not finish")
            if errors:
                raise errors[0]
            return observed[0]

    def inspect():
        with psycopg.connect() as reader:
            signed(reader, guest)
            return reader.execute(snapshot, args).fetchone()[0]

    def restrict_policy(writer):
        signed(writer, owner)
        writer.execute("select public.caseproof_rights_manage(%s,%s,%s,2,%s,%s::jsonb)",
                       (*args, str(uuid4()), restrictive_policy))

    before = inspect()
    old = race(restrict_policy)
    after = inspect()
    if old != before or not before["recorded"]["export"] or after["recorded"]["export"]:
        raise AssertionError("a policy change leaked into the in-flight snapshot")
    if (after["recorded"]["policy_version"], after["effective"]["policy_version"]) != (3, 3):
        raise AssertionError("next statement did not see the complete new policy")

    def revoke_view(writer):
        changed = writer.execute(
            "update caseproof._m1_matter_grants set active=false "
            "where org_id=%s and case_id=%s and user_id=%s and active",
            (org, case, guest),
        )
        if changed.rowcount != 1:
            raise AssertionError("test viewer grant was not active")

    if race(revoke_view) != after:
        raise AssertionError("revocation changed a statement already in flight")
    try:
        inspect()
    except psycopg.errors.InsufficientPrivilege:
        pass  # a new statement MUST see the committed grant revocation
    else:
        raise AssertionError("revoked viewer could still start a rights read")
    print("RIGHTS_SNAPSHOT_CONCURRENT_POLICY_AND_GRANT_REVOCATION_PASSED", flush=True)


def main():
    env = _env()
    _run(SCHEMA_BOOTSTRAP + """
create role service_role nologin;
create schema extensions;
create extension pgcrypto with schema extensions;
alter table auth.users add column email_confirmed_at timestamptz;
create function auth.jwt() returns jsonb language sql stable as $$
 select coalesce(nullif(current_setting('request.jwt.claims',true),''),'{}')::jsonb
$$;
create function auth.role() returns text language sql stable as $$
 select auth.jwt()->>'role'
$$;
grant usage on schema auth to anon,service_role;
grant execute on all functions in schema auth to anon,authenticated,service_role;
create schema supabase_migrations;
create table supabase_migrations.schema_migrations(version text primary key);
create schema storage;
create table storage.buckets(id text primary key,name text,public boolean,file_size_limit bigint,allowed_mime_types text[]);
create table storage.objects(bucket_id text,name text, primary key(bucket_id,name));
alter table storage.objects enable row level security;
grant usage on schema storage to authenticated;
grant select,insert on storage.objects to authenticated;
""", env)
    paths = sorted((ROOT / 'supabase/migrations').glob('*.sql'))
    delayed = next(p for p in paths if 'm05_ocr_sidecar_cleanup_fk' in p.name)
    retention = next(p for p in paths if 'matter_retention' in p.name)
    fence = next(p for p in paths if 'retention_storage_fence' in p.name)
    dossier = next(p for p in paths if 'complete_dossier_journey' in p.name)
    attestation = next(p for p in paths if 'regional_review_attestation' in p.name)
    revisions = next(p for p in paths if 'dossier_draft_revisions' in p.name)
    revision_indexes = next(p for p in paths if 'dossier_draft_revision_fk_indexes' in p.name)
    fixture_ownership = next(p for p in paths if 'f5_correction_fixture_ownership' in p.name)
    f6_release = next(p for p in paths if 'f6_reviewed_release_ledger' in p.name)
    f6_action_guard = next(p for p in paths if 'f6_reject_null_release_action' in p.name)
    rights = next(p for p in paths if 'caseproof_data_rights_ledger_shadow' in p.name)
    rights_fence = next(p for p in paths if 'caseproof_rights_grant_revocation_fence' in p.name)
    rights_enforce = next(p for p in paths if 'caseproof_rights_enforcement_gates' in p.name)
    rights_bundle = next(p for p in paths if 'caseproof_rights_active_bundle_fence' in p.name)
    rights_worker = next(p for p in paths if 'caseproof_rights_page_worker_fence' in p.name)
    rights_docx = next(p for p in paths if 'caseproof_rights_docx_revision_fence' in p.name)
    rights_rpc = next(p for p in paths if 'caseproof_rights_legacy_rpc_fence' in p.name)
    rights_derivatives = next(p for p in paths if 'caseproof_rights_derivative_inheritance' in p.name)
    rights_projection = next(p for p in paths if 'caseproof_rights_effective_parent_projection' in p.name)
    luna = next(p for p in paths if 'caseproof_luna_private_ledger' in p.name)
    rights_recorded = next(p for p in paths if 'caseproof_rights_recorded_projection' in p.name)
    rights_fixture = next(p for p in paths if 'caseproof_rights_signed_fixture_grant' in p.name)
    rights_export_manifest = next(p for p in paths if 'caseproof_signed_export_rights_manifest_fence' in p.name)
    release_ack_fence = next(p for p in paths if 'caseproof_release_acknowledgement_fence' in p.name)
    platform_hardening = next(p for p in paths if 'caseproof_platform_hardening' in p.name)
    signed_conditions = next(p for p in paths if 'caseproof_signed_matter_conditions' in p.name)
    review_omission = next(p for p in paths if 'caseproof_signed_review_omission_disposition' in p.name)
    for path in paths:
        if path in (delayed, retention, fence, dossier, attestation, revisions, revision_indexes, fixture_ownership, f6_release, f6_action_guard, rights, rights_fence, rights_enforce, rights_bundle, rights_worker, rights_docx, rights_rpc, rights_derivatives, rights_projection, rights_recorded, luna, rights_fixture, rights_export_manifest, release_ack_fence, platform_hardening, signed_conditions, review_omission):
            continue
        _run(path.read_text(), env)
        _run(f"insert into supabase_migrations.schema_migrations values('{path.name.split('_')[0]}');", env)
    _run(delayed.read_text(), env)
    _run(retention.read_text(), env)
    _run(fence.read_text(), env)
    _run(dossier.read_text(), env)
    _run(attestation.read_text(), env)
    _run(revisions.read_text(), env)
    _run(revision_indexes.read_text(), env)
    _run(fixture_ownership.read_text(), env)
    # F6 depends on retention guards, reviewed snapshot RPC and draft revisions.
    _run(f6_release.read_text(), env)
    _run(f6_action_guard.read_text(), env)
    # Ledger depends on F6's final typed action constraints and retention guard.
    _run(rights.read_text(), env)
    _run(rights_fence.read_text(), env)
    _run(rights_enforce.read_text(), env)
    _run(rights_bundle.read_text(), env)
    _run(rights_worker.read_text(), env)
    _run(rights_docx.read_text(), env)
    _run(rights_rpc.read_text(), env)
    _run(rights_derivatives.read_text(), env)
    _run(rights_projection.read_text(), env)
    _run(rights_recorded.read_text(), env)
    _run(luna.read_text(), env)
    _run(rights_fixture.read_text(), env)
    _run(rights_export_manifest.read_text(), env)
    _run(release_ack_fence.read_text(), env)
    _run(platform_hardening.read_text(), env)
    _run(signed_conditions.read_text(), env)
    _run(review_omission.read_text(), env)
    print('RETENTION_FULL_SCHEMA_INSTALLED', flush=True)
    owner, guest, org, case, other, doc, version = (str(uuid4()) for _ in range(7))
    _run(f"""
insert into auth.users(id,instance_id) values('{owner}','{org}'),('{guest}','{org}');
insert into caseproof.organizations(id,display_name) values('{org}','Synthetic');
insert into caseproof.organization_members(org_id,user_id,actions) values
 ('{org}','{owner}',array['case:read','evidence:read']),('{org}','{guest}',array['case:read','evidence:read']);
insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version) values
 ('{case}','{org}','{owner}','retention-test'),('{other}','{org}','{owner}','retention-test');
insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions) values
 ('{org}','{case}','{owner}','reviewer',array['case:read','evidence:read']),
 ('{org}','{other}','{owner}','reviewer',array['case:read','evidence:read']);
insert into caseproof.documents(id,org_id,case_id,source_label) values('{doc}','{org}','{case}','Synthetic');
insert into caseproof.document_versions(id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type)
 values('{version}','{org}','{doc}',1,repeat('a',64),10,'application/pdf');
insert into storage.objects values('caseproof-originals-dev','{org}/{case}/leftover');
""", env)

    def actor(user, sql):
        return f"begin; set local role authenticated; set local request.jwt.claim.sub='{user}'; set local request.jwt.claims='{{\"role\":\"authenticated\"}}'; {sql}; commit;"

    # PR 1: signed rights RPC, legacy unknown, cross-matter, concurrency and purge.
    policy = json.dumps({
        "origin": "CLIENT_UPLOAD", "classification": "CLIENT_CONFIDENTIAL",
        "authorization_reference": "synthetic-contract-1",
        "process": True, "export": True,
    }, separators=(",", ":"))
    def rights_call(request, expected, *, document=doc, source=version):
        return (f"select (public.caseproof_rights_manage('{case}','{document}',"
                f"'{source}',{expected},'{request}','{policy}'::jsonb)"
                "->>'policy_version')")

    missing = (f"select (public.caseproof_rights_current('{case}',"
               f"'{doc}','{version}')->>'policy_status')")
    if _run(actor(owner, missing), env) != 'missing':
        raise AssertionError('legacy document must not inherit any rights approval')
    _run(actor(owner, rights_call(uuid4(), 0)), env, should_pass=False)
    _run(f"""
        update caseproof.organization_members
          set actions=array_append(actions,'rights:manage')
          where org_id='{org}' and user_id='{owner}';
        update caseproof._m1_matter_grants
          set permissions=array_append(permissions,'rights:manage')
          where org_id='{org}' and case_id='{case}' and user_id='{owner}';
    """, env)
    _run(actor(guest, rights_call(uuid4(), 0)), env, should_pass=False)
    _run(actor(owner, rights_call(uuid4(), 0, document=doc, source=uuid4())),
         env, should_pass=False)
    # PR2 owner switch defaults OFF: no existing workflow regresses.
    if _run("select enabled from caseproof._rights_enforcement_control", env) != 'f':
        raise AssertionError('rights enforcement must default to disabled')
    # A missing operator control record is NEVER interpreted as disabled.
    missing_control = f"""
    begin;
    delete from caseproof._rights_enforcement_control;
    do $absent$
    begin
      begin
        perform caseproof._rights_require_source(
          '{org}','{case}','{doc}','{version}','process');
        raise exception 'absent rights control was accepted';
      exception when insufficient_privilege then
        if SQLERRM <> 'rights enforcement configuration unavailable' then raise; end if;
      end;
    end $absent$;
    rollback;
    """
    _run(missing_control, env)
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    source_gate = (f"select caseproof._rights_require_source('{org}','{case}',"
                   f"'{doc}','{version}',")
    _run(source_gate + "'process')", env, should_pass=False)
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    first_request = uuid4()
    if _run(actor(owner, rights_call(first_request, 0)), env) != '1':
        raise AssertionError('first rights policy version absent')
    if _run(actor(owner, rights_call(first_request, 0)), env) != '1':
        raise AssertionError('identical signed replay must be idempotent')
    _run(actor(owner, rights_call(first_request, 1)), env, should_pass=False)
    # The database boundary cannot be bypassed through service-only RPCs.
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    if _run(source_gate + "'process')", env) != '1':
        raise AssertionError('explicit process permission not accepted')
    if _run(source_gate + "'export')", env) != '1':
        raise AssertionError('same-matter export permission not accepted')
    _run(source_gate + "'indexForSearch')", env, should_pass=False)
    _run(source_gate + "'unrecognized_action')", env, should_pass=False)
    _run(f"select caseproof._rights_require_source('{org}','{other}',"
         f"'{doc}','{version}','export')", env, should_pass=False)
    source_payload = json.dumps({"sources": [{
        "document_id": doc, "version_id": version, "sha256": "a" * 64,
    }]}, separators=(",", ":"))
    _run(f"insert into caseproof.dossier_snapshots("
         f"org_id,case_id,snapshot_hash,bundle_signature,serialized)"
         f" values('{org}','{case}',repeat('f',64),'synthetic-rights',"
         f"'{source_payload}')", env)
    _run(f"insert into caseproof.dossier_snapshots("
         f"org_id,case_id,snapshot_hash,bundle_signature,serialized)"
         f" values('{org}','{other}',repeat('e',64),'synthetic-rights',"
         f"'{source_payload}')", env, should_pass=False)
    # PR203: the frozen source scope, exact latest policy version and ALLOW
    # decision must all be bound by the release record's server HMAC. Exercise
    # a privileged direct INSERT inside a disposable rollback-only transaction:
    # PostgreSQL independently rejects forged/missing rights evidence.
    synthetic_scope = [{
        "document_id": doc, "version_id": version,
        "original_sha256": "a" * 64,
        "decision": "allow", "policy_version": 1,
    }]
    valid_rights_manifest = {
        "schema": "caseproof-export-rights-v1",
        "action": "export", "scope": "same_matter", "decision": "allow",
        "sources": synthetic_scope,
    }
    def insert_rights_manifest(evidence):
        rid = str(uuid4())
        release_payload = json.dumps({
            "rights_attestation": evidence,
            "sources": [{"version_id": version, "sha256": "a" * 64,
                         "role": "exhibit"}],
            "review_completeness": {"release_type": "complete_review"},
            "release_acknowledgement": ack_fixture(owner, rid, "f" * 64),
        }, separators=(",", ":"))
        return (
            "insert into caseproof.dossier_releases("
            "org_id,case_id,release_id,actor_id,brief_id,snapshot_hash,manifest,artifacts"
            f") values('{org}','{case}','{rid}','{owner}','{version}',"
            f"repeat('f',64),'{release_payload}'::jsonb,'{{}}'::jsonb)"
        )
    _run("begin; " + insert_rights_manifest(valid_rights_manifest) + "; rollback;", env)
    for broken in (
        None,
        {**valid_rights_manifest, "sources": [{**synthetic_scope[0], "policy_version": 2}]},
        {**valid_rights_manifest, "sources": [{**synthetic_scope[0], "original_sha256": "b" * 64}]},
        {**valid_rights_manifest, "sources": [{**synthetic_scope[0], "document_id": str(uuid4())}]},
        {**valid_rights_manifest, "sources": [{**synthetic_scope[0], "decision": "deny"}]},
    ):
        sql = insert_rights_manifest(broken)
        _run(f"""
            do $pr203$ begin
              begin
                {sql};
                raise exception 'forged signed rights release accepted';
              exception when insufficient_privilege then
                if SQLERRM not like 'signed export rights%' then raise; end if;
              end;
            end $pr203$;
        """, env)
    print('RIGHTS_SIGNED_EXPORT_MANIFEST_SQL_VERSION_SCOPE_DENIAL_PASSED', flush=True)
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    print('RIGHTS_SQL_TRANSACTIONAL_OPT_IN_DENY_ALLOW_SCOPE_PASSED', flush=True)

    _run(actor(guest, missing), env, should_pass=False)
    if _run(actor(owner, missing), env) != 'present':
        raise AssertionError('signed policy projection absent after write')
    _run("update caseproof.source_rights_policies set process=false", env,
         should_pass=False)
    _run("delete from caseproof.source_rights_policies", env,
         should_pass=False)
    # A different matter in the same organization must not be able to
    # masquerade as this source, even when the user owns both matters.
    other_doc, other_version = str(uuid4()), str(uuid4())
    _run(f"""
        insert into caseproof.documents(id,org_id,case_id,source_label)
          values('{other_doc}','{org}','{other}','foreign synthetic');
        insert into caseproof.document_versions(
          id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type
        ) values('{other_version}','{org}','{other_doc}',1,repeat('b',64),10,'application/pdf');
    """, env)
    _run(actor(owner, rights_call(uuid4(), 0, document=other_doc, source=other_version)),
         env, should_pass=False)
    _run(actor(owner,
         f"select public.caseproof_rights_current('{case}','{other_doc}','{other_version}')"),
         env, should_pass=False)

    # Two independent DB connections race to append version 2. The case row
    # lock forces one writer to observe stale expected_version=1.
    outcomes: list[str] = []
    barrier = threading.Barrier(2)
    def racing_policy_write() -> None:
        with psycopg.connect() as con:
            try:
                con.execute("set local role authenticated")
                con.execute("select set_config('request.jwt.claim.sub',%s,true)", (owner,))
                con.execute("select set_config('request.jwt.claims',%s,true)",
                            ('{"role":"authenticated"}',))
                barrier.wait(timeout=10)
                con.execute(
                    "select public.caseproof_rights_manage(%s,%s,%s,%s,%s,%s::jsonb)",
                    (case, doc, version, 1, str(uuid4()), policy),
                )
                con.commit()
                outcomes.append('accepted')
            except psycopg.errors.UniqueViolation:
                con.rollback()
                outcomes.append('stale')
    threads = [threading.Thread(target=racing_policy_write) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    if any(thread.is_alive() for thread in threads) or sorted(outcomes)!=['accepted','stale']:
        raise AssertionError(f'concurrent rights writes not serialized: {outcomes}')
    if _run(f"select count(*) from caseproof.source_rights_policies "
            f"where case_id='{case}'", env) != '2':
        raise AssertionError('rights history must append exactly one winning version')
    if _run(f"select count(*) from caseproof.audit_events "
            f"where case_id='{case}' and action='source_rights_changed'", env) != '2':
        raise AssertionError('every policy change must have one atomic audit event')
    print('RIGHTS_SIGNED_SCOPE_REPLAY_CONCURRENCY_APPEND_ONLY_PASSED', flush=True)
    # Rights revocation is a new immutable policy version, not an update to
    # earlier approvals. The transactional SQL gate must use latest only.
    revoked_policy = json.dumps({
        "origin": "CLIENT_UPLOAD", "classification": "CLIENT_CONFIDENTIAL",
        "authorization_reference": "synthetic-contract-1",
        "process": False, "export": False,
    }, separators=(",", ":"))
    revoke_rights = (
        f"select (public.caseproof_rights_manage('{case}','{doc}','{version}',"
        f"2,'{uuid4()}','{revoked_policy}'::jsonb)->>'policy_version')"
    )
    if _run(actor(owner, revoke_rights), env) != '3':
        raise AssertionError('revoked policy did not append immutable version 3')
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    _run(source_gate + "'process')", env, should_pass=False)
    _run(source_gate + "'export')", env, should_pass=False)
    # A privileged direct table write must be fenced in the SQL transaction,
    # even when a previously allowed snapshot is still in the database.
    revoke_id = str(uuid4())
    revoke_manifest = json.dumps({
        "review_completeness": {"release_type": "complete_review"},
        "release_acknowledgement": ack_fixture(owner, revoke_id, "f" * 64),
    }, separators=(",", ":"))
    denial = f"""
    do $rights_trigger$
    begin
      begin
        insert into caseproof.dossier_releases(
          org_id,case_id,release_id,actor_id,brief_id,
          snapshot_hash,manifest,artifacts
        ) values(
          '{org}','{case}','{revoke_id}','{owner}','{version}',
          repeat('f',64),'{revoke_manifest}'::jsonb,'{{}}'::jsonb
        );
        raise exception 'protected release inserted after rights revocation';
      exception when insufficient_privilege then
        if SQLERRM <> 'source rights denied or unknown' then
          raise;
        end if;
      end;
    end $rights_trigger$;
    """
    _run(denial, env)
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    if _run(f"select count(*) from caseproof.source_rights_policies "
            f"where case_id='{case}'", env) != '3':
        raise AssertionError('revocation must preserve all three versions')
    if _run(f"select count(*) from caseproof.audit_events "
            f"where case_id='{case}' and action='source_rights_changed'", env) != '3':
        raise AssertionError('revocation missing atomic audit event')
    print('RIGHTS_SQL_RELEASE_TRIGGER_REVOKED_LATEST_VERSION_PASSED', flush=True)
    # Even a privileged direct SQL reservation of a corrected draft must
    # fail closed when its parent snapshot has no approved source policy.
    child = str(uuid4())
    _run(f"""
      update caseproof.document_versions set bundle_role='draft'
      where org_id='{org}' and id='{other_version}';
      insert into caseproof.document_versions(
        id,org_id,document_id,version_number,original_sha256_hex,
        byte_length,media_type,bundle_role
      ) values (
        '{child}','{org}','{other_doc}',2,repeat('c',64),10,
        'application/pdf','draft'
      );
      insert into caseproof.dossier_snapshots(
        org_id,case_id,snapshot_hash,bundle_signature,serialized
      ) values (
        '{org}','{other}',repeat('d',64),'synthetic-revision',
        jsonb_build_object('sources',jsonb_build_array(
          jsonb_build_object(
            'document_id','{other_doc}','version_id','{other_version}',
            'sha256',repeat('b',64)
          )
        ))::text
      );
    """, env)
    revision_denial = f"""
      insert into caseproof.dossier_draft_revisions(
        org_id,case_id,request_id,actor_id,document_id,parent_version_id,
        version_id,parent_snapshot_hash,reference_id,command_sha256,
        original_sha256,byte_length
      ) values (
        '{org}','{other}','{uuid4()}','{owner}','{other_doc}',
        '{other_version}','{child}',repeat('d',64),
        'synthetic-reference',repeat('e',64),repeat('c',64),10
      )
    """
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    _run(
        "do $rights_revision$ begin begin " + revision_denial
        + "; raise exception 'revoked revision unexpectedly permitted'; "
        + "exception when insufficient_privilege then "
        + "if SQLERRM <> 'source rights denied or unknown' then raise; end if; "
        + "end; end $rights_revision$;", env,
    )
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    if _run(f"select count(*) from caseproof.dossier_draft_revisions "
            f"where case_id='{other}'", env) != '0':
        raise AssertionError('unknown-rights DOCX revision persisted')
    print('RIGHTS_SQL_DOCX_REVISION_UNKNOWN_DENIED_PASSED', flush=True)
    # Restricted parents must produce restricted derivative versions. The
    # initial test rights seed runs with enforcement OFF; it does NOT infer
    # approval and must not weaken the copied DENY. Same-case scope only.
    _run(f"""
      update caseproof._m1_matter_grants
       set permissions=array_append(permissions,'rights:manage')
       where org_id='{org}' and case_id='{other}' and user_id='{owner}';
    """, env)
    restricted = json.dumps({
        "origin": "CLIENT_UPLOAD", "classification": "CLIENT_CONFIDENTIAL",
        "authorization_reference": "synthetic-restricted-parent",
        "process": False, "export": False,
        "indexForSearch": False, "useAcrossMatters": False,
    }, separators=(",", ":"))
    _run(actor(owner, f"""
      select public.caseproof_rights_manage(
        '{other}','{other_doc}','{other_version}',0,'{uuid4()}',
        '{restricted}'::jsonb
      )
    """), env)
    _run(revision_denial, env)
    inherited = _run(f"""
      select concat_ws(':',process::text,export_same_matter::text,
        index_for_search::text,use_across_matters::text,
        inherited_from_version_id::text)
      from caseproof.source_rights_policies
      where org_id='{org}' and case_id='{other}' and version_id='{child}'
    """, env)
    if inherited != f'false:false:false:false:{other_version}':
        raise AssertionError('restricted parent policy not copied unchanged to derivative')
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    _run(f"""
      do $rights_restricted$
      begin
        begin
          perform caseproof._rights_require_source(
            '{org}','{other}','{other_doc}','{child}','export'
          );
          raise exception 'restricted derivative export was accepted';
        exception when insufficient_privilege then
          if SQLERRM <> 'source rights denied or unknown' then raise; end if;
        end;
      end $rights_restricted$
    """, env)
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    print('RIGHTS_RESTRICTED_PARENT_DERIVATIVE_EXPORT_DENIED_PASSED', flush=True)
    # Valid version with NO rights policy returns missing + self_missing.
    unrecorded_ver = str(uuid4())
    _run(f"""
        insert into caseproof.document_versions(
          id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type
        ) values('{unrecorded_ver}','{org}','{other_doc}',3,repeat('f',64),10,'application/pdf');
    """, env)
    snap_missing = _run(actor(owner, f"""
      select concat_ws(':',
        s->'recorded'->>'policy_status',
        s->'effective'->>'policy_status',
        s->>'effective_block_reason',
        (s->'recorded_by_user_id' = 'null'::jsonb)::text,
        (s->'recorded_at' = 'null'::jsonb)::text,
        (s->'inherited_from_version_id' = 'null'::jsonb)::text)
      from (select public.caseproof_rights_snapshot('{other}','{other_doc}','{unrecorded_ver}') s) q
    """), env)
    if snap_missing != 'missing:missing:self_missing:true:true:true':
        raise AssertionError(f'missing snapshot mismatch: {snap_missing}')
    # Inherited derivative row: snapshot must expose inherited_from_version_id
    # before any manual override on the child version.
    snap_inherited = _run(actor(owner, f"""
      select concat_ws(':',
        s->'recorded'->>'policy_status',
        s->'recorded'->>'policy_version',
        s->'recorded'->>'export',
        s->>'inherited_from_version_id',
        (s->'effective_block_reason' = 'null'::jsonb)::text,
        ((s->'recorded') ? 'authorization_reference')::text)
      from (select public.caseproof_rights_snapshot('{other}','{other_doc}','{child}') s) q
    """), env)
    if snap_inherited != f'present:1:false:{other_version}:true:false':
        raise AssertionError(f'inherited snapshot mismatch: {snap_inherited}')
    # Recorded vs effective projection: updating the child's own policy to
    # export=true must remain visible in snapshot.recorded while
    # snapshot.effective keeps export=false due to parent, and clears
    # inherited_from_version_id.
    child_override = json.dumps({
        "origin": "CLIENT_UPLOAD", "classification": "CLIENT_CONFIDENTIAL",
        "authorization_reference": "synthetic-child-private-ref",
        "process": False, "export": True,
        "indexForSearch": False, "useAcrossMatters": False,
    }, separators=(",", ":"))
    _run(actor(owner, f"""
      select public.caseproof_rights_manage(
        '{other}','{other_doc}','{child}',1,'{uuid4()}',
        '{child_override}'::jsonb
      )
    """), env)
    rec_check = _run(actor(owner, f"""
      select concat_ws(':',
        s->'recorded'->>'policy_status', s->'recorded'->>'policy_version', s->'recorded'->>'export',
        ((s->'recorded') ? 'authorization_reference')::text,
        s->'recorded'->>'authorization_reference_present',
        (s->>'recorded_by_user_id' = '{owner}')::text,
        (coalesce(s->>'recorded_at','') <> '')::text,
        (s->'inherited_from_version_id' = 'null'::jsonb)::text,
        s->'effective'->>'policy_status', s->'effective'->>'policy_version', s->'effective'->>'export',
        (s->'effective_block_reason' = 'null'::jsonb)::text,
        jsonb_array_length(s->'effective_parent_policy_versions')::text)
      from (select public.caseproof_rights_snapshot('{other}','{other_doc}','{child}') s) q
    """), env)
    if rec_check != 'present:2:true:false:true:true:true:true:present:2:false:true:1':
        raise AssertionError(f'recorded vs effective snapshot mismatch: {rec_check}')
    # Guest without matter grant is denied 42501.
    _run(actor(guest, f"select public.caseproof_rights_snapshot('{other}','{other_doc}','{child}')"),
         env, should_pass=False)
    # Viewer with case:read + evidence:read (NO rights:manage) CAN inspect snapshot.
    _run(f"""
      insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions)
      values('{org}','{other}','{guest}','viewer',array['case:read','evidence:read'])
      on conflict (org_id,case_id,user_id) do update
        set active=true, role='viewer', permissions=array['case:read','evidence:read'];
    """, env)
    reader_snap = _run(actor(guest, f"""
      select (public.caseproof_rights_snapshot('{other}','{other_doc}','{child}')->'recorded'->>'policy_version')
    """), env)
    if reader_snap != '2':
        raise AssertionError(f'viewer snapshot failed: {reader_snap}')
    _verify_rights_snapshot_concurrency(guest, owner, org, other, other_doc, child, restricted)
    # Active purge hides snapshot (42501), matching caseproof_rights_manage.
    _run(f"update caseproof.cases set purge_started_at=clock_timestamp() where id='{other}'", env)
    _run(actor(owner, f"select public.caseproof_rights_snapshot('{other}','{other_doc}','{child}')"),
         env, should_pass=False)
    _run(f"update caseproof.cases set purge_started_at=null where id='{other}'", env)
    # Clean up temporary viewer grant so downstream retention checks stay untouched.
    _run(f"delete from caseproof._m1_matter_grants where org_id='{org}' and case_id='{other}' and user_id='{guest}'", env)
    print('RIGHTS_ATOMIC_SNAPSHOT_RECORDED_VS_EFFECTIVE_PASSED', flush=True)
    # A prior queued page job may remain after permissions are revoked,
    # but it must not resume processing or emit new OCR artifacts.
    page_request = str(uuid4())
    page_manifest = json.dumps({
        "schema": "caseproof-page-job-v1", "case_id": case,
        "request_id": page_request, "bundle_signature": "synthetic",
        "engine_version": "rights-regression",
        "pages": [{"document_id": doc, "version_id": version,
                   "original_sha256": "a" * 64,
                   "pdf_page": 1, "needs_ocr": False}],
    }, separators=(",", ":"))
    _run(f"""
      insert into caseproof.page_jobs(
        org_id,case_id,request_id,actor_id,manifest,manifest_hash,bundle_signature
      ) values(
        '{org}','{case}','{page_request}','{owner}',
        '{page_manifest}',repeat('a',64),'synthetic'
      );
    """, env)
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    worker_denial = f"""
    do $worker_denied$
    begin
      begin
        update caseproof.page_jobs set state='running'
        where case_id='{case}' and request_id='{page_request}';
        raise exception 'revoked worker resumed';
      exception when insufficient_privilege then
        if SQLERRM <> 'source rights denied or unknown' then raise; end if;
      end;
      begin
        insert into caseproof.page_results(
          org_id,case_id,request_id,page_key,serialized,artifact_hash
        ) values (
          '{org}','{case}','{page_request}','{version}:1','{{}}',repeat('b',64)
        );
        raise exception 'revoked OCR artifact inserted';
      exception when insufficient_privilege then
        if SQLERRM <> 'source rights denied or unknown' then raise; end if;
      end;
    end $worker_denied$;
    """
    _run(worker_denial, env)
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    print('RIGHTS_SQL_REVOKED_PAGE_WORKER_LEASE_AND_RESULT_DENIED_PASSED', flush=True)
    # An attacker must not omit an active matter source from frozen evidence.
    # Latest version 3 is already revoked: the incomplete-scope error must
    # be raised BEFORE interpreting individual policy permission flags.
    second_doc, second_version = str(uuid4()), str(uuid4())
    _run(f"""
        insert into caseproof.documents(id,org_id,case_id,source_label)
          values('{second_doc}','{org}','{case}','second synthetic');
        insert into caseproof.document_versions(
          id,org_id,document_id,version_number,original_sha256_hex,byte_length,media_type
        ) values('{second_version}','{org}','{second_doc}',1,repeat('c',64),10,'application/pdf');
    """, env)
    _run("update caseproof._rights_enforcement_control set enabled=true", env)
    omitted = f"""
    do $bundle$
    begin
      begin
        perform caseproof._rights_require_bundle(
          '{org}','{case}',('{source_payload}'::jsonb)->'sources','export');
        raise exception 'omitted active source accepted';
      exception when insufficient_privilege then
        if SQLERRM <> 'incomplete active rights bundle' then raise; end if;
      end;
    end $bundle$;
    """
    _run(omitted, env)
    _run("update caseproof._rights_enforcement_control set enabled=false", env)
    print('RIGHTS_SQL_OMITTED_ACTIVE_SOURCE_DENIED_PASSED', flush=True)

    # F6 release grants are independent of ordinary report/review access.
    export_call = f"select (public.caseproof_dossier_export_release('{case}','authorize')->>'authorized')"
    status_call = (
        f"select (public.caseproof_dossier_export_release('{case}','status',"
        f"'{uuid4()}')->>'state')"
    )
    _run(actor(owner, export_call), env, should_pass=False)
    _run(actor(guest, export_call), env, should_pass=False)
    _run(f"""
update caseproof.organization_members set actions=array_append(actions,'export:request')
 where org_id='{org}' and user_id='{owner}';
update caseproof._m1_matter_grants set permissions=array_append(permissions,'export:request')
 where org_id='{org}' and case_id='{case}' and user_id='{owner}';
""", env)
    if _run(actor(owner, export_call), env) != "true":
        raise AssertionError('explicit signed export grant not recognized')
    if _run(actor(owner, status_call), env) != "absent":
        raise AssertionError('unknown release not reported as absent')
    _run(actor(guest, export_call), env, should_pass=False)
    # NULL must be rejected at dispatch, before manifest or snapshot validation.
    # A generic failure alone would let the old vulnerable fall-through pass.
    _run(actor(owner, f"""do $test$
    begin
      begin
        perform public.caseproof_dossier_export_release('{case}', NULL, '{uuid4()}', '{{}}'::jsonb);
        raise exception 'NULL action accepted';
      exception when insufficient_privilege then
        if SQLERRM <> 'release unavailable' then raise; end if;
      end;
    end $test$"""), env)
    print('F6_NULL_ACTION_REJECTED_AT_DISPATCH_42501_PASSED', flush=True)
    _run(actor(owner,
               f"select public.caseproof_dossier_export_release('{other}','authorize')"),
         env, should_pass=False)
    _run(actor(owner, "select count(*) from caseproof.dossier_releases"),
         env, should_pass=False)
    _run(f"update caseproof._m1_matter_grants set active=false where org_id='{org}' and case_id='{case}' and user_id='{owner}'", env)
    _run(actor(owner, export_call), env, should_pass=False)
    _run(f"update caseproof._m1_matter_grants set active=true where org_id='{org}' and case_id='{case}' and user_id='{owner}'", env)
    release_id = str(uuid4())
    retention_manifest = json.dumps({
        "scope": "synthetic-retention-only",
        "review_completeness": {"release_type": "complete_review"},
        "release_acknowledgement": ack_fixture(owner, release_id, "a" * 64),
    }, separators=(",", ":"))
    _run(f"""
insert into caseproof.dossier_releases(
 org_id,case_id,release_id,actor_id,brief_id,snapshot_hash,manifest,artifacts
) values (
 '{org}','{case}','{release_id}','{owner}','{version}',repeat('a',64),
 '{retention_manifest}'::jsonb,
 '{{"json":"eA=="}}'::jsonb
);
""", env)
    if _run(f"select count(*) from caseproof.dossier_releases where release_id='{release_id}'", env) != "1":
        raise AssertionError('fixture release not persisted')
    # PR204: the database must independently reject forged actor, stale
    # snapshot and absent release acknowledgment even for privileged INSERTs.
    for modification in ("actor", "snapshot", "missing"):
        negative_id = str(uuid4())
        forged = {
            "scope": "synthetic-retention-only",
            "review_completeness": {"release_type": "complete_review"},
            "release_acknowledgement": ack_fixture(owner, negative_id, "a" * 64),
        }
        if modification == "actor":
            forged["release_acknowledgement"]["actor_id"] = str(uuid4())
        elif modification == "snapshot":
            forged["release_acknowledgement"]["snapshot_hash"] = "f" * 64
        else:
            forged.pop("release_acknowledgement")
        forged_json = json.dumps(forged, separators=(",", ":"))
        _run(f"""
do $pr204$
begin
  begin
    insert into caseproof.dossier_releases(
      org_id,case_id,release_id,actor_id,brief_id,snapshot_hash,manifest,artifacts
    ) values(
      '{org}','{case}','{negative_id}','{owner}','{version}',repeat('a',64),
      '{forged_json}'::jsonb,'{{"json":"eA=="}}'::jsonb
    );
    raise exception 'forged acknowledgment INSERT accepted';
  exception when insufficient_privilege then
    if SQLERRM <> 'release acknowledgment missing or actor/snapshot mismatch' then
      raise;
    end if;
  end;
end $pr204$;
""", env)
    print("PR204_DISPOSABLE_RELEASE_ACTOR_SNAPSHOT_FENCE_PASSED", flush=True)
    # Fill the bounded per-matter release ledger using synthetic fixture rows.
    # A distinct signed release request must reject capacity before snapshot
    # parsing; a replay of an existing release remains a separate read action.
    _run(f"""
insert into caseproof.dossier_releases(
 org_id,case_id,release_id,actor_id,brief_id,snapshot_hash,manifest,artifacts
)
select '{org}','{case}',r.rid,'{owner}','{version}',repeat('a',64),
 jsonb_build_object(
   'scope','synthetic-retention-only',
   'review_completeness',jsonb_build_object('release_type','complete_review'),
   'release_acknowledgement',jsonb_build_object(
     'schema','caseproof-release-ack-v1',
     'intent','AUTHORIZE_REVIEW_RECORD_RELEASE',
     'actor_id','{owner}', 'actor_label','Account {owner}',
     'actor_label_type','account_id',
     'release_id',r.rid::text,
     'snapshot_hash',repeat('a',64), 'release_type','complete_review',
     'acknowledged_at',clock_timestamp()::text,
     'notice','Synthetic disposable fixture records release intent, not legal approval.'
   )
 ),
 '{{"json":"eA=="}}'::jsonb
from (select gen_random_uuid() as rid from generate_series(1,49)) r;
""", env)
    if _run(f"select count(*) from caseproof.dossier_releases where case_id='{case}'", env) != "50":
        raise AssertionError('release capacity fixture incomplete')
    new_release = str(uuid4())
    release_attempt = f"""
select public.caseproof_dossier_export_release(
  '{case}','release','{new_release}',
  jsonb_build_object(
    'manifest', jsonb_build_object(
      'schema','caseproof-reviewed-release-v1',
      'case_id','{case}', 'release_id','{new_release}',
      'snapshot_hash',repeat('a',64),
      'server_receipt',repeat('b',64),
      'manifest_sha256',repeat('c',64),
      'artifacts','{{}}'::jsonb
    ),
    'contents',jsonb_build_object('json','eA==','markdown','eA==','docx','eA=='),
    'human_decisions','[]'::jsonb
  ),'{owner}'
);
"""
    # A browser JWT with export permissions must still be unable to write
    # signed release bytes directly via the published PostgreSQL function.
    _run(actor(owner, release_attempt), env, should_pass=False)
    trusted_release = (
        "begin; set local role service_role;"
        " set local request.jwt.claims='{\"role\":\"service_role\"}';"
        + release_attempt + " commit;"
    )
    try:
        _run(trusted_release, env)
    except AssertionError as error:
        if "release capacity reached" not in str(error):
            raise
    else:
        raise AssertionError('release capacity did not fail closed')
    print('F6_DIRECT_SIGNED_WRITE_DENIED_AND_CAPACITY_FENCED_PASSED', flush=True)
    print('F6_SEPARATE_EXPORT_GRANT_RLS_REVOKE_AND_RELEASE_RETENTION_FIXTURE_PASSED', flush=True)
    service = "set request.jwt.claims='{\"role\":\"service_role\"}'; "
    soft = f"select public.caseproof_soft_delete_matter('{case}')"
    _run(actor(guest, soft), env, should_pass=False)
    # Two genuine DB connections: an upload already racing with uncommitted
    # deletion must wait on the case lock, then fail after deletion commits.
    with psycopg.connect() as deletion, psycopg.connect() as upload:
        deletion.execute("set local role authenticated")
        deletion.execute(f"set local request.jwt.claim.sub='{owner}'")
        deletion.execute("set local request.jwt.claims='{\"role\":\"authenticated\"}'")
        deletion.execute("select public.caseproof_soft_delete_matter(%s)", (case,))
        pid = upload.info.backend_pid
        outcome = []

        def racing_upload():
            try:
                upload.execute("insert into storage.objects values('caseproof-originals-dev',%s)",
                               (f"{org}/{case}/racing-upload",))
                upload.commit()
                outcome.append('unexpected-success')
            except psycopg.errors.InsufficientPrivilege:
                upload.rollback()
                outcome.append('denied')

        worker = threading.Thread(target=racing_upload)
        worker.start()
        with psycopg.connect(autocommit=True) as observer:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                row = observer.execute("select wait_event_type from pg_stat_activity where pid=%s", (pid,)).fetchone()
                if row and row[0] == 'Lock':
                    break
                time.sleep(0.05)
            else:
                raise AssertionError('racing upload did not wait on deletion lock')
        deletion.commit()
        worker.join(timeout=5)
        if worker.is_alive() or outcome != ['denied']:
            raise AssertionError('racing upload was not denied after deletion committed')
    print('RETENTION_REAL_CONCURRENT_STORAGE_UPLOAD_DENIED', flush=True)
    _run(actor(owner, soft), env)  # idempotent creator retry
    if _run(actor(owner, f"select count(*) from caseproof.cases where id='{case}'"), env) != '0':
        raise AssertionError('deleted case visible')
    if _run(actor(owner, f"select count(*) from caseproof.documents where id='{doc}'"), env) != '0':
        raise AssertionError('deleted original metadata visible')
    _run(f"update caseproof._m1_matter_grants set active=true where case_id='{case}'", env, should_pass=False)
    _run(f"insert into caseproof.documents(org_id,case_id,source_label) values('{org}','{case}','late write')", env, should_pass=False)
    _run(f"insert into storage.objects values('caseproof-originals-dev','{org}/{case}/late-upload')", env, should_pass=False)
    finish = f"select public.caseproof_retention('finalize','{case}')"
    _run(actor(owner, finish), env, should_pass=False)
    _run(service + finish, env, should_pass=False)  # grace not elapsed
    _run(f"update caseproof.cases set deleted_at=now()-interval '31 days',legal_hold=true where id='{case}'", env)
    _run(service + finish, env, should_pass=False)
    _run(f"update caseproof.cases set legal_hold=false where id='{case}';", env)
    _run(service + f"select public.caseproof_retention('plan','{case}')", env)
    _run(f"update caseproof.cases set legal_hold=true where id='{case}'", env, should_pass=False)
    _run(service + finish, env, should_pass=False)  # files remain
    _run(f"delete from storage.objects where name='{org}/{case}/leftover'", env)
    _run(service + finish, env)
    _run(service + finish, env)  # completed retry
    if _run(f"select count(*) from caseproof.cases where id='{other}'", env) != '1':
        raise AssertionError('other matter deleted')
    if _run(f"select count(*) from caseproof.document_versions where id='{version}'", env) != '0':
        raise AssertionError('version remains')
    if _run(f"select count(*) from caseproof.dossier_releases where release_id='{release_id}'", env) != '0':
        raise AssertionError('release bytes remain after matter purge')
    if _run("select erased_audit_events from caseproof.erasure_receipts", env) != '4':
        raise AssertionError('minimal erasure audit missing')
    if _run(f"select count(*) from caseproof.source_rights_policies where case_id='{case}'", env) != '0':
        raise AssertionError('rights policy history survived authorized matter purge')
    print('RIGHTS_EXISTING_PURGE_ERASES_POLICY_AND_AUDIT_PASSED', flush=True)
    print('RETENTION_SQL_DENIAL_HOLD_STORAGE_RETRY_SCOPE_AND_RECEIPT_PASSED')


if __name__ == '__main__':
    main()
