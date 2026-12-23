"""Actual signed rights batch behavior against the dedicated disposable replay only."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic, sleep
from uuid import uuid4

import pytest

from tests.test_reviewed_edition_postgres import role
from tests.test_signed_geometry_batch_postgres import connect, policy
from tests.test_signed_geometry_batch_postgres import matter as matter
from tests.test_signed_geometry_batch_postgres import pytestmark as pytestmark

# Reuse the guarded isolated replay connection and fixture, not a live DSN.

RPC = "public.caseproof_rights_bundle_snapshot(uuid,jsonb)"
MISSING = {"policy_status": "missing"}


def identity(source):
    return {"document_id": source[0], "version_id": source[1]["version_id"]}


def batch(db, case, items):
    return db.execute(
        "select public.caseproof_rights_bundle_snapshot(%s,%s::jsonb)",
        (case, json.dumps(items)),
    ).fetchone()[0]


def current(db, case, item):
    old = db.execute(
        "select public.caseproof_rights_current(%s,%s,%s)",
        (case, item["document_id"], item["version_id"]),
    ).fetchone()[0]
    old.pop("effective_parent_policy_versions", None)
    return old


def derivative(db, org, case, actor, *, with_parent=True):
    document, parent, child = [str(uuid4()) for _ in range(3)]
    db.execute(
        "insert into caseproof.documents(id,org_id,case_id,source_label) values(%s,%s,%s,'Synthetic.docx')",
        (document, org, case),
    )
    for n, version in enumerate((parent, child), start=1):
        db.execute(
            "insert into caseproof.document_versions(id,org_id,document_id,version_number,"
            "original_sha256_hex,byte_length,media_type,bundle_role) values"
            "(%s,%s,%s,%s,%s,100,'application/vnd.openxmlformats-officedocument.wordprocessingml.document','draft')",
            (version, org, document, n, str(n) * 64),
        )
    if with_parent:
        policy(db, org, case, document, parent, actor, 1, True)
    # Exercise the existing actual derivative-inheritance trigger, not a stub.
    db.execute(
        "insert into caseproof.dossier_draft_revisions(org_id,case_id,request_id,actor_id,document_id,"
        "parent_version_id,version_id,parent_snapshot_hash,reference_id,command_sha256,original_sha256,byte_length)"
        " values(%s,%s,%s,%s,%s,%s,%s,%s,'synthetic',%s,%s,100)",
        (org, case, str(uuid4()), actor, document, parent, child, "a" * 64, "b" * 64, "2" * 64),
    )
    if not with_parent:
        # Even an explicitly recorded child ALLOW cannot mask a missing ancestor.
        policy(db, org, case, document, child, actor, 1, True)
    return {"document_id": document, "version_id": parent}, {"document_id": document, "version_id": child}


def test_rights_bundle_exact_52_parity_and_derivative_revocation(matter):
    org, case, _, actor, _, exhibits, _, denied, missing = matter
    with connect() as db:
        parent, child = derivative(db, org, case, actor)
        parent_missing, child_missing = derivative(db, org, case, actor, with_parent=False)
    with connect() as db:
        role(db, "authenticated", actor)
        # Exact response membership, shape, order, and effective-policy parity.
        items = [identity(source) for source in reversed(exhibits)]
        for selected in (items[:1], items, [parent, child, child_missing, identity(denied), identity(missing)]):
            actual = batch(db, case, selected)
            assert actual == {"case_id": case, "sources": [
                {**item, "policy": current(db, case, item)} for item in selected
            ]}
        assert batch(db, case, [parent_missing, child_missing])["sources"] == [
            {**parent_missing, "policy": MISSING}, {**child_missing, "policy": MISSING}
        ]
        # Numeric local performance only, no source/policy data or identity logs.
        plan = db.execute(
            "explain (analyze,buffers,format json) select public.caseproof_rights_bundle_snapshot(%s,%s::jsonb)",
            (case, json.dumps(items)),
        ).fetchone()[0][0]
        print("RIGHTS_BUNDLE_LOCAL_PLAN", plan["Planning Time"], plan["Execution Time"])
    with connect() as db:
        policy(db, org, case, parent["document_id"], parent["version_id"], actor, 2, False)
    with connect() as db:
        role(db, "authenticated", actor)
        output = batch(db, case, [child, parent])
        assert output["sources"] == [{**item, "policy": current(db, case, item)} for item in (child, parent)]
        assert all(not row["policy"]["process"] and not row["policy"]["authorization_reference_present"]
                   for row in output["sources"])
        assert [row["policy"]["policy_version"] for row in output["sources"]] == [1, 2]


def test_rights_bundle_malformed_actor_scope_and_acl_denials(matter):
    import psycopg

    org, case, other_case, actor, other, exhibits, foreign, _, _ = matter
    item, foreign_item = identity(exhibits[0]), identity(foreign)
    invalid = (
        [], [item] * 53, [item, item], [None], [item["version_id"]],
        [{**item, "unexpected": True}], [{**item, "document_id": None}], [{}],
        [{**item, "version_id": 1}], [{**item, "version_id": "not-uuid"}],
        [{**item, "version_id": str(uuid4())}],
        [{**item, "version_id": "00000000-0000-0000-0000-000000000000"}],
        [{**item, "document_id": identity(exhibits[1])["document_id"]}],
        [item, foreign_item], {"sources": [item]}, None,
    )
    for bad in invalid:
        with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            role(db, "authenticated", actor)
            batch(db, case, bad)
    for who, cid, items in ((other, case, [item]), (actor, other_case, [foreign_item])):
        with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            role(db, "authenticated", who)
            batch(db, cid, items)
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, "authenticated", actor)
        db.execute("select set_config('request.jwt.claims',%s,true)",
                   (json.dumps({"role": "authenticated", "sub": actor, "is_anonymous": True}),))
        batch(db, case, [item])
    with connect() as db:
        role(db, "authenticated", other)
        assert batch(db, other_case, [foreign_item])["sources"][0]["policy"] == current(db, other_case, foreign_item)
    with connect() as db:
        db.execute("update caseproof._m1_matter_grants set active=false where case_id=%s and user_id=%s", (case, actor))
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, "authenticated", actor)
        batch(db, case, [item])
    with connect() as db:
        assert db.execute("select has_function_privilege('authenticated',%s,'EXECUTE')", (RPC,)).fetchone() == (True,)
        for who in ("anon", "service_role"):
            assert db.execute("select has_function_privilege(%s,%s,'EXECUTE')", (who, RPC)).fetchone() == (False,)
        assert db.execute(
            "select prosecdef,provolatile,proconfig from pg_proc where oid=%s::regprocedure", (RPC,),
        ).fetchone() == (False, "s", ['search_path=""'])
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, "authenticated", actor)
        db.execute("select * from caseproof.source_rights_policies")
    # Revocation of the other half of the grant boundary is also checked.
    with connect() as db:
        db.execute("update caseproof._m1_matter_grants set active=true where case_id=%s and user_id=%s", (case, actor))
        db.execute("update caseproof.organization_members set active=false where org_id=%s and user_id=%s",
                   (org, actor))
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, "authenticated", actor)
        batch(db, case, [item])
    # Purge fence despite restored membership and still-active matter grant.
    with connect() as db:
        db.execute("update caseproof.organization_members set active=true where org_id=%s and user_id=%s",
                   (org, actor))
        db.execute("update caseproof.cases set purge_started_at=clock_timestamp() where id=%s", (case,))
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, "authenticated", actor)
        batch(db, case, [item])


def test_rights_bundle_one_statement_snapshot_then_fresh_revocation(matter):
    """A committed change during the statement cannot create a mixed rights projection."""
    org, case, _, actor, _, exhibits, _, _, _ = matter
    items = [identity(source) for source in exhibits[:2]]
    reader_pid: Queue[int] = Queue()

    def read_at_statement_start():
        with connect() as db:
            role(db, "authenticated", actor)
            reader_pid.put(db.info.backend_pid)
            return batch(db, case, items)

    # Block the reader's policy-table lookup after it has started its statement,
    # then commit both policy changes. This proves snapshot consistency on PG,
    # not merely that the call has been declared STABLE in its catalog.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect() as writer:
            writer.execute("lock table caseproof.source_rights_policies in access exclusive mode")
            future = pool.submit(read_at_statement_start)
            pid = reader_pid.get(timeout=10)
            deadline = monotonic() + 10
            while monotonic() < deadline:
                waited = writer.execute(
                    "select exists(select 1 from pg_locks where pid=%s and not granted "
                    "and relation='caseproof.source_rights_policies'::regclass)", (pid,),
                ).fetchone()[0]
                if waited:
                    break
                sleep(0.01)
            else:
                raise RuntimeError("Reader never reached its authorization snapshot")
            for item in items:
                policy(writer, org, case, item["document_id"], item["version_id"], actor, 2, False)
        result = future.result(timeout=10)
    assert [row["policy"]["policy_version"] for row in result["sources"]] == [1, 1]
    assert all(row["policy"]["process"] is True for row in result["sources"])
    with connect() as db:
        role(db, "authenticated", actor)
        refreshed = batch(db, case, items)
        assert [row["policy"]["policy_version"] for row in refreshed["sources"]] == [2, 2]
        assert all(row["policy"]["process"] is False for row in refreshed["sources"])