"""Replay the three recovery RPCs on the isolated migration schema, never on a linked project."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from tests.test_reviewed_edition_postgres import role
from tests.test_signed_geometry_batch_postgres import connect
from tests.test_signed_geometry_batch_postgres import pytestmark as pytestmark


def ident():
    return str(uuid4())


@pytest.fixture
def db():
    conn = connect()
    try:
        # The disposable replay bootstrap emulates storage.objects with bucket and
        # name only. The actual Storage schema exposes this canonical ownership field.
        conn.execute("alter table storage.objects add column if not exists owner_id text")
        conn.execute("alter table storage.objects add column if not exists created_at timestamptz, "
                     "add column if not exists updated_at timestamptz")
        yield conn
    finally:
        conn.rollback()
        conn.close()


def record(db, run, kind, value, state="CREATED"):
    db.execute(
        "insert into caseproof.test_run_registry(run_id,resource_type,resource_id,state,created_at) "
        "values(%s,%s,%s,%s,now()-interval '6 hours')",
        (run, kind, value, state),
    )


def manifest(db, run):
    return db.execute("select public.caseproof_m05_recovery_manifest(%s)", (run,)).fetchone()[0]


def service(db):
    role(db, "service_role", ident())


def admin(db):
    db.execute("reset role")


def denied(db, fn):
    from psycopg.errors import InsufficientPrivilege

    with pytest.raises(InsufficientPrivilege), db.transaction():
        fn()


def test_rpc_acl_staleness_and_atomic_finalization(db):
    for rpc in ("caseproof_m05_recovery_manifest(uuid)", "caseproof_m05_finish_empty(uuid)",
                "caseproof_m05_cleanup_stale_journey(uuid,uuid)"):
        for caller, allowed in (("anon", False), ("authenticated", False), ("service_role", True)):
            assert db.execute("select has_function_privilege(%s,%s,'execute')", (caller, "public." + rpc)).fetchone()[0] is allowed
    run = ident()
    record(db, run, "run", run)
    reservation = f"owner:caseproof-ci-owner-{run}@example.com"
    record(db, run, "auth_user", reservation, "RESERVED")
    service(db)
    result = manifest(db, run)
    assert result["absent_email_reservations"] == [reservation]
    assert all(items == [] for key, items in result.items() if key != "absent_email_reservations")
    denied(db, lambda: db.execute("select public.caseproof_m05_finish_empty(%s)", (run,)))
    admin(db)
    assert db.execute("select count(*) from caseproof.test_run_registry where run_id=%s", (run,)).fetchone()[0] == 2
    db.execute("update caseproof.test_run_registry set created_at=now() where run_id=%s and resource_type='auth_user'", (run,))
    service(db)
    denied(db, lambda: manifest(db, run))
    admin(db)
    db.execute("delete from caseproof.test_run_registry where run_id=%s and resource_type='auth_user'", (run,))
    service(db)
    for _ in range(2):
        assert db.execute("select public.caseproof_m05_finish_empty(%s)", (run,)).fetchone()[0] is True


def test_absent_auth_and_matter_require_exact_absence(db):
    run, owner, case = ident(), ident(), ident()
    record(db, run, "run", run)
    record(db, run, "auth_user", "owner:" + owner)
    record(db, run, "matter", case)
    service(db)
    got = manifest(db, run)
    assert got["absent_matters"] == [case] and got["absent_auth_accounts"] == ["owner:" + owner]
    admin(db)
    db.execute("insert into auth.users(id,instance_id,email) values(%s,%s,%s)",
               (ident(), ident(), f"caseproof-ci-owner-{run}@example.com"))
    service(db)
    denied(db, lambda: manifest(db, run))


def shared_fixture(db):
    run, owner, guest, foreign = [ident() for _ in range(4)]
    for user in (owner, guest, foreign):
        db.execute("insert into auth.users(id,instance_id,email) values(%s,%s,%s)",
                   (user, ident(), f"caseproof-ci-synthetic-{user}@example.com"))
    record(db, run, "run", run)
    record(db, run, "auth_user", "owner:" + owner)
    ids = db.execute("select public.caseproof_dev_journey_setup(%s,%s,%s,%s)",
                     (run, owner, guest, foreign)).fetchone()[0]
    db.execute("update caseproof._dev_journey_fixtures set created_at=now()-interval '6 hours' where run_id=%s", (run,))
    return run, owner, ids["org_id"], guest, foreign


def add_matter(db, run, owner, org, *, journal=True, receipt=True):
    case, req = ident(), ident()
    db.execute("insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version,created_at,updated_at) "
               "values(%s,%s,%s,'caseproof-dev-txt-v1',now()-interval '6 hours',now()-interval '6 hours')", (case, org, owner))
    db.execute("insert into caseproof.audit_events(org_id,case_id,actor_type,actor_user_id,action,event_schema_version,"
               "correlation_id,input_sha256_hex,occurred_at) values(%s,%s,'human',%s,'dev_matter_created','dev-txt-v1',%s,%s,now()-interval '6 hours')",
               (org, case, owner, req, "1"*64))
    if receipt:
        db.execute("insert into caseproof._dev_journey_operations(org_id,actor_id,operation,request_id,input_sha,response,created_at)"
                   "values(%s,%s,'create',%s,%s,%s::jsonb,now()-interval '6 hours')",
                   (org, owner, req, "1"*64, json.dumps({"org_id": org, "case_id": case})))
    if journal:
        record(db, run, "matter", case)
    return case


def add_original(db, owner, org, case):
    doc, ver, sha, filename = ident(), ident(), "a"*64, "test.pdf"
    db.execute("insert into caseproof.documents(id,org_id,case_id,source_label) values(%s,%s,%s,%s)",
               (doc, org, case, filename))
    db.execute("insert into caseproof.document_versions(id,org_id,document_id,version_number,original_sha256_hex,"
               "byte_length,media_type,bundle_role) values(%s,%s,%s,1,%s,7,'application/pdf','exhibit')", (ver, org, doc, sha))
    src = {"role": "exhibit", "filename": filename, "document_id": doc, "version_id": ver,
           "sha256": sha, "byte_length": 7, "media_type": "application/pdf"}
    db.execute("insert into caseproof._dev_journey_operations(org_id,actor_id,operation,request_id,input_sha,response,created_at)"
               "values(%s,%s,'bundle_register',%s,%s,%s::jsonb,now()-interval '6 hours')",
               (org, owner, ident(), "2"*64, json.dumps({"case_id": case, "sources": [src]})))
    name = "/".join((org, case, doc, ver, sha))
    db.execute("insert into storage.objects(bucket_id,name,owner_id,created_at,updated_at) values('caseproof-originals-dev',%s,%s,now()-interval '6 hours',now()-interval '6 hours')", (name, owner))
    return name


def test_multi_matter_exact_receipts_storage_and_preserved_shared_accounts(db):
    run, owner, org, guest, foreign = shared_fixture(db)
    a = add_matter(db, run, owner, org)
    b = add_matter(db, run, owner, org, journal=False)
    name = add_original(db, owner, org, b)
    service(db)
    got = manifest(db, run)
    assert set(got["proven_matter_ids"]) == {a, b}
    assert set(got["storage_prefixes"]) == {f"{org}/{a}", f"{org}/{b}"}
    assert got["storage_paths"] == [name] and got["retained_shared_auth"] == ["owner:" + owner]
    assert not got["deletable_auth_accounts"]
    denied(db, lambda: db.execute("select public.caseproof_m05_cleanup_stale_journey(%s,%s)", (run, owner)))
    admin(db)
    # This DELETE only simulates the Storage API in an isolated rollback-only DB.
    db.execute("delete from storage.objects where bucket_id='caseproof-originals-dev' and name=%s", (name,))
    service(db)
    replay = manifest(db, run)
    assert not replay["storage_paths"] and replay["storage_prefixes"] == got["storage_prefixes"]
    assert db.execute("select public.caseproof_m05_cleanup_stale_journey(%s,%s)", (run, owner)).fetchone()[0] is True
    assert db.execute("select public.caseproof_m05_finish_empty(%s)", (run,)).fetchone()[0] is True
    admin(db)
    assert db.execute("select count(*) from caseproof.cases where id in (%s,%s)", (a,b)).fetchone()[0] == 0
    assert db.execute("select count(*) from auth.users where id in (%s,%s,%s)", (owner,guest,foreign)).fetchone()[0] == 3


@pytest.mark.parametrize("damage", ["missing_create", "foreign_owner", "unknown_object", "cross_org_membership", "legal_hold",
                                      "recent_case", "recent_op", "recent_object", "unsupported_fk"])
def test_any_unproved_object_or_case_denies_entire_manifest_without_writes(db, damage):
    run, owner, org, guest, foreign = shared_fixture(db)
    case = add_matter(db, run, owner, org, receipt=damage != "missing_create")
    name = add_original(db, owner, org, case)
    if damage == "recent_case":
        db.execute("update caseproof.cases set updated_at=now() where id=%s", (case,))
    if damage == "recent_op":
        db.execute("update caseproof._dev_journey_operations set created_at=now() where org_id=%s", (org,))
    if damage == "recent_object":
        db.execute("update storage.objects set updated_at=now() where name=%s", (name,))
    if damage == "unsupported_fk":
        db.execute("insert into caseproof.idempotency_records(org_id,case_id,operation,idempotency_key,input_sha256_hex,response_reference)"
                   "values(%s,%s,'synthetic','key',%s,'ref')", (org, case, "3"*64))
    if damage == "legal_hold":
        db.execute("update caseproof.cases set legal_hold=true where id=%s", (case,))
    if damage == "foreign_owner":
        db.execute("update storage.objects set owner_id=%s where name=%s", (foreign, name))
    if damage == "unknown_object":
        db.execute("insert into storage.objects(bucket_id,name,owner_id,created_at,updated_at) values('caseproof-originals-dev',%s,%s,now()-interval '6 hours',now()-interval '6 hours')",
                   (name + "-other", owner))
    if damage == "cross_org_membership":
        db.execute("insert into caseproof.organization_members(org_id,user_id,actions) values(%s,%s,%s)",
                   (org, foreign, ["case:read"]))
    service(db)
    denied(db, lambda: manifest(db, run))
    admin(db)
    assert db.execute("select count(*) from storage.objects where name=%s", (name,)).fetchone()[0] == 1
    assert db.execute("select count(*) from caseproof.cases where id=%s", (case,)).fetchone()[0] == 1

def add_edit_audit(db, org, case, owner, request, digest):
    db.execute(
        "insert into caseproof.audit_events(org_id,case_id,actor_type,actor_user_id,action,event_schema_version,"
        "correlation_id,input_sha256_hex,occurred_at) values(%s,%s,'human',%s,'dossier_document_edit_reviewed',"
        "'dossier-document-edit-v1',%s,%s,now()-interval '6 hours')",
        (org, case, owner, request, digest),
    )


def test_fresh_profile_missing_edit_relation_rejects_edit_audit(db):
    assert db.execute("select to_regclass('caseproof.dossier_document_edit_reviews')").fetchone()[0] is None
    run, owner, org, _, _ = shared_fixture(db)
    case = add_matter(db, run, owner, org)
    name = add_original(db, owner, org, case)
    add_edit_audit(db, org, case, owner, ident(), "e"*64)
    service(db)
    denied(db, lambda: manifest(db, run))
    admin(db)
    assert db.execute("select count(*) from storage.objects where name=%s", (name,)).fetchone()[0] == 1


def install_historical_edit_relation(db):
    # Use the actual DEV-applied DDL (including its original FK constraints, RLS,
    # grants and retention trigger), not an invented test-table schema. Its other
    # historical RPCs and permissions are intentionally outside this scoped test.
    path = (Path(__file__).resolve().parents[1] / "db/historical_applied"
            / "20261105081249_caseproof_document_wide_docx_editor_dev_authorization.sql")
    sql = path.read_text(encoding="utf-8")
    start = sql.index("create table caseproof.dossier_document_edit_reviews (")
    stop = sql.index("create function public.caseproof_dossier_document_edit_review(", start)
    db.execute(sql[start:stop])


@pytest.mark.parametrize("matching", [True, False])
def test_historical_edit_review_exact_provenance(db, matching):
    install_historical_edit_relation(db)
    run, owner, org, guest, _ = shared_fixture(db)
    case = add_matter(db, run, owner, org)
    name = add_original(db, owner, org, case)
    request, command = ident(), "e"*64
    add_edit_audit(db, org, case, owner, request, command)
    # Review points to an existing immutable source version. A different actor's
    # otherwise identical review must not license cleanup of this editor audit.
    db.execute(
        "insert into caseproof.dossier_document_edit_reviews(org_id,case_id,actor_id,request_id,parent_version_id,"
        "snapshot_hash,original_sha256,command_sha256,candidate_sha256,rationale)"
        "values(%s,%s,%s,%s,%s,%s,%s,%s,%s,'Synthetic review only')",
        (org, case, owner if matching else guest, request, name.split("/")[-2], "b"*64, "a"*64, command, "c"*64),
    )
    service(db)
    if matching:
        assert manifest(db, run)["storage_paths"] == [name]
    else:
        denied(db, lambda: manifest(db, run))
