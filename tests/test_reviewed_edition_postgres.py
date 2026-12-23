"""Actual PostgreSQL locking/grants, only against an explicitly disposable local database.

Run after literal replay of all repository migrations. No real Supabase JWTs, project, or network.
"""
from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(os.getenv("CASEPROOF_EDITION_CHOICE_DISPOSABLE") != "YES",
                                reason="requires explicit isolated local PostgreSQL")
RID = "law-" + "b" * 64
CATALOG = "a"*64


def connect():
    import psycopg
    host = Path(os.environ["PGHOST"]).resolve()
    assert (host.parent.parent == Path("/tmp") and host.parent.name.startswith("caseproof302db.")
            and host.name == "socket" and os.environ["PGDATABASE"] == "caseproof_302_synthetic")
    # Explicit Unix socket only; never allow libpq fallbacks, services or hostaddrs.
    for field in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"):
        assert not os.environ.get(field)
    return psycopg.connect(host=str(host), dbname="caseproof_302_synthetic", port=56427, user="postgres")


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def role(c, who, actor):
    assert who in ("authenticated", "service_role")
    c.execute("set local role " + who)
    c.execute("select set_config('request.jwt.claim.sub',%s,true), "
              "set_config('request.jwt.claims',%s,true)", (actor, json.dumps({"role": who, "sub": actor})))


@pytest.fixture
def scope():
    org, case, doc, brief, reviewer, reader, alternate = [str(uuid4()) for _ in range(7)]
    with connect() as db:
        for actor in (reviewer, reader, alternate):
            db.execute("insert into auth.users(id,instance_id) values (%s,%s)", (actor,org))
        db.execute("insert into caseproof.organizations(id,display_name) values(%s,'Synthetic edition test')",(org,))
        for actor in (reviewer,reader,alternate):
            actions = ["case:read","evidence:read"] + (["review:request"] if actor != reader else [])
            db.execute("insert into caseproof.organization_members(org_id,user_id,actions) values(%s,%s,%s)",
                       (org,actor,actions))
        db.execute("insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version) values(%s,%s,%s,'test')",
                   (case,org,reviewer))
        for actor in (reviewer, reader, alternate):
            actions = ["case:read","evidence:read"] + (["review:request"] if actor != reader else [])
            db.execute("insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions)"
                       " values(%s,%s,%s,%s,%s)", (org,case,actor,"reviewer" if actor != reader else "viewer",actions))
        db.execute("insert into caseproof.documents(id,org_id,case_id,source_label) values(%s,%s,%s,'Synthetic.docx')",
                   (doc,org,case))
        db.execute("insert into caseproof.document_versions(id,org_id,document_id,version_number,original_sha256_hex,byte_length,"
                   "media_type,bundle_role) values(%s,%s,%s,1,%s,11,'application/vnd.openxmlformats-officedocument.wordprocessingml.document','draft')",
                   (brief,org,doc,"f"*64))
        sig = db.execute("select caseproof.dossier_current_signature(%s,%s)", (org,case)).fetchone()[0]
        parent = {"case_id":case,"brief_id":brief,"bundle_signature":sig,"confirmation_id":None,
                  "server_receipt":"a"*64,"sources":[],"findings":[{"reference_id":RID}],
                  "legal_check":{"rows":[{"reference_id":RID,"edition_resolution":{
                      "reason":"edition_choice_required","candidate_ids":["archive-fr"],"catalog_sha256":CATALOG}}]}}
        parent_hash=sha(canon(parent))
        db.execute("insert into caseproof.dossier_snapshots(org_id,case_id,snapshot_hash,bundle_signature,serialized)"
                   " values(%s,%s,%s,%s,%s)", (org,case,parent_hash,sig,canon(parent)))
    return case,brief,org,reviewer,reader,alternate,parent,parent_hash


def command(s, req, actor=None):
    case,brief,_,reviewer,_,_,parent,parent_hash=s
    actor = actor or reviewer
    choice={"catalog_sha256":CATALOG, "edition_id":"archive-fr","reference_id":RID,"parent_snapshot_hash":parent_hash,
            "request_id":req,"actor_id":actor}
    child=deepcopy(parent)
    child.update(legal_edition_choice=choice, legal_edition_bindings={RID:choice}, server_receipt="e"*64)
    child["legal_check"]["rows"][0]["edition_resolution"]={"catalog_sha256":CATALOG,"state":"pinned_text",
        "selected_edition_id":"archive-fr","applicability":"human_review_required"}
    ser=canon(child)
    return actor,case,brief,req,parent_hash,sha(ser),ser


def commit(c,args):
    return c.execute("select public.caseproof_reviewed_edition_commit(%s,%s,%s,%s,%s,%s,%s)",args).fetchone()[0]


def test_atomic_edition_choice_reader_denial_replay_history_and_rollback(scope):
    import psycopg
    case,brief,org,reviewer,reader,other,parent,parent_hash=scope
    args=command(scope,str(uuid4()))
    for who,actor,query,params in [
        ("authenticated",reviewer,"select public.caseproof_reviewed_edition_commit(%s,%s,%s,%s,%s,%s,%s)",args),
        ("authenticated",reader,"select public.caseproof_edition_review_authorize(%s)",(case,)),
        ("authenticated",reviewer,"select * from caseproof.reviewed_edition_choices",()),
        ("service_role",reader,"select public.caseproof_reviewed_edition_commit(%s,%s,%s,%s,%s,%s,%s)",command(scope,str(uuid4()),reader)),
    ]:
        with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            role(db,who,actor)
            db.execute(query,params)
    with connect() as db, db.transaction(force_rollback=True):
        role(db,"service_role",reviewer)
        assert commit(db,args)["snapshot_hash"]==args[-2]
    with connect() as db:
        assert db.execute("select count(*) from caseproof.reviewed_edition_choices where case_id=%s",(case,)).fetchone()==(0,)
        assert db.execute("select count(*) from caseproof.dossier_snapshots where case_id=%s",(case,)).fetchone()==(1,)
    with connect() as db:
        role(db,"service_role",reviewer)
        first=commit(db,args)
        assert commit(db,args)==first
    with connect() as db, pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
        role(db,"service_role",other)
        commit(db,command(scope,args[3],other))
    with connect() as db:
        role(db,"authenticated",reviewer)
        assert db.execute("select public.caseproof_edition_review_authorize(%s)",(case,)).fetchone()[0]=={"authorized":True}
        ctx=db.execute("select public.caseproof_dossier(%s,'context','{}')",(case,)).fetchone()[0]
        assert ctx["edition_selection_head"]=={"brief_id":brief,"snapshot_hash":args[-2]}
        assert db.execute("select public.caseproof_dossier_historical_read(%s,%s)",(case,parent_hash)).fetchone()[0]["serialized"]==canon(parent)
        assert db.execute("select public.caseproof_dossier_snapshot_read(%s,%s)",(case,args[-2])).fetchone()[0]["serialized"]==args[-1]
        with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
            db.execute("select public.caseproof_dossier_snapshot_read(%s,%s)",(case,parent_hash))
    with connect() as db:
        db.execute("update caseproof._m1_matter_grants set active=false where org_id=%s and case_id=%s and user_id=%s",
                   (org,case,reviewer))
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db,"service_role",reviewer)
        commit(db,args)


def test_two_reviewers_commit_same_parent_once(scope):
    import psycopg
    case,_,_,reviewer,_,other,_,_=scope
    barrier=Barrier(2)
    def writer(actor):
        with connect() as db:
            role(db,"service_role",actor)
            barrier.wait(timeout=10)
            try:
                return commit(db,command(scope,str(uuid4()),actor))["actor_id"]
            except psycopg.errors.UniqueViolation:
                db.rollback()
                return "stale"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(writer,(reviewer,other)))
    assert results.count("stale")==1
    with connect() as db:
        assert db.execute("select count(*) from caseproof.reviewed_edition_choices where case_id=%s",(case,)).fetchone()==(1,)
        assert db.execute("select count(*) from caseproof.dossier_snapshots where case_id=%s",(case,)).fetchone()==(2,)
