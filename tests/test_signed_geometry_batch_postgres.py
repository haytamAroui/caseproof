"""Real signed geometry RPC authorization, only on the private runner database."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from tests.test_reviewed_edition_postgres import connect as local_connect
from tests.test_reviewed_edition_postgres import role

pytestmark = pytest.mark.skipif(
    (os.getenv('CASEPROOF_EDITION_CHOICE_DISPOSABLE') != 'YES'
     and os.getenv('CASEPROOF_GEOMETRY_BATCH_DISPOSABLE') != 'YES'),
    reason='requires explicit isolated local PostgreSQL',
)
SCHEMA = 'caseproof-signed-ocr-geometry-batch-v1'


def connect():
    if os.getenv('CASEPROOF_EDITION_CHOICE_DISPOSABLE') == 'YES':
        return local_connect()
    # The existing GitHub disposable replay job has already created the exact
    # canonical schema in this dedicated loopback service. No inherited DSN,
    # arbitrary connection parameters or external/hosted database allowed.
    import psycopg

    from scripts.disposable_replay_candidate import disposable_environment

    env = disposable_environment()
    if (env.get('CASEPROOF_GEOMETRY_BATCH_DISPOSABLE') != 'YES'
            or env.get('CI') != 'true' or env.get('GITHUB_ACTIONS') != 'true'
            or env.get('PGHOST') != '127.0.0.1' or env.get('PGPORT') != '5432'
            or env.get('PGDATABASE') != 'caseproof_s2_ci' or env.get('PGUSER') != 'postgres'
            or env.get('PGPASSWORD') != 'caseproof_ephemeral_ci'
            or any(env.get(k) for k in ('PGHOSTADDR', 'PGSERVICE', 'PGSERVICEFILE', 'PGOPTIONS'))):
        raise RuntimeError('Expected dedicated ephemeral GitHub PostgreSQL service')
    db = psycopg.connect(host='127.0.0.1', port=5432, dbname='caseproof_s2_ci',
                         user='postgres', password='caseproof_ephemeral_ci', connect_timeout=5)
    versions = db.execute('select version from supabase_migrations.schema_migrations order by version').fetchall()
    root = Path(__file__).resolve().parents[1]
    expected = [(p.name.split('_', 1)[0],) for p in sorted((root / 'supabase/migrations').glob('*.sql'))]
    if versions != expected:
        db.close()
        raise RuntimeError('Dedicated replay migration receipts are not exact')
    db.rollback()
    return db


def sha(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def policy(db, org, case, doc, ver, actor, number, process):
    db.execute(
        'insert into caseproof.source_rights_policies(org_id,case_id,document_id,version_id,'
        'policy_version,request_id,actor_user_id,origin,classification,authorization_reference,'
        'process,export_same_matter,payload_sha256_hex) values(%s,%s,%s,%s,%s,%s,%s,'
        "'CLIENT_UPLOAD','CLIENT_CONFIDENTIAL',%s,%s,true,%s)",
        (org, case, doc, ver, number, str(uuid4()), actor, 'synthetic mandate' if process else None,
         process, 'a' * 64),
    )


def source(db, org, case, actor, i, *, permitted=True, payload=None):
    doc, ver = [str(uuid4()) for _ in range(2)]
    digest = sha(ver)
    db.execute('insert into caseproof.documents(id,org_id,case_id,source_label) values(%s,%s,%s,%s)',
               (doc, org, case, f'Synthetic{i}.pdf'))
    db.execute('insert into caseproof.document_versions(id,org_id,document_id,version_number,original_sha256_hex,'
               "byte_length,media_type,bundle_role) values(%s,%s,%s,1,%s,100,'application/pdf','exhibit')",
               (ver, org, doc, digest))
    if permitted is not None:
        policy(db, org, case, doc, ver, actor, 1, permitted)
    if payload is None:
        payload = json.dumps({'schema': 'caseproof.ocr.geometry.v1', 'original_sha256': digest,
                              'page_number': 1, 'coordinate_basis': 'pixel', 'words': [{'left': 1}]},
                             separators=(',', ':'))
    db.execute('insert into caseproof.ocr_geometry_sidecars(document_version_id,page_number,original_sha256_hex,'
               'geometry_sha256_hex,coordinate_basis,word_count,payload) values(%s,1,%s,%s,%s,1,%s)',
               (ver, digest, sha(payload), 'pixel', payload))
    return doc, {'version_id': ver, 'page_number': 1, 'original_sha256_hex': digest}, payload


@pytest.fixture
def matter():
    org, case, other_case, actor, other = [str(uuid4()) for _ in range(5)]
    with connect() as db:
        for user in (actor, other):
            db.execute('insert into auth.users(id,instance_id) values (%s,%s)', (user, org))
        db.execute("insert into caseproof.organizations(id,display_name) values(%s,'Geometry synthetic')", (org,))
        for user in (actor, other):
            db.execute('insert into caseproof.organization_members(org_id,user_id,actions) values(%s,%s,%s)',
                       (org, user, ['case:read', 'evidence:read', 'review:request']))
        for cid, user in ((case, actor), (other_case, other)):
            db.execute("insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version) "
                       "values(%s,%s,%s,'test')", (cid, org, user))
            db.execute('insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions) '
                       "values(%s,%s,%s,'reviewer',%s)",
                       (org, cid, user, ['case:read', 'evidence:read', 'review:request']))
        exhibits = [source(db, org, case, actor, i) for i in range(52)]
        foreign = source(db, org, other_case, other, 100)
        denied = source(db, org, case, actor, 101, permitted=False)
        missing = source(db, org, case, actor, 102, permitted=None)
        db.execute('analyze caseproof.ocr_geometry_sidecars')
        db.execute('analyze caseproof.document_versions')
        db.execute('analyze caseproof.documents')
    return org, case, other_case, actor, other, exhibits, foreign, denied, missing


def batch(db, case, pages):
    return db.execute('select public.caseproof_signed_ocr_geometry_batch(%s,%s::jsonb)',
                      (case, json.dumps(pages))).fetchone()[0]


def test_geometry_batch_order_and_exact_payload_mapped_300(matter):
    org, case, other_case, actor, other, exhibits, foreign, denied, missing = matter
    with connect() as db:
        role(db, 'authenticated', actor)
        for start in range(0, 52, 8):
            selected = exhibits[start:start + 8]
            output = batch(db, case, [e[1] for e in selected])
            assert output['schema'] == SCHEMA and output['state'] == 'complete'
            assert len(output['rows']) == len(selected)
            for row, (_, key, payload) in zip(output['rows'], selected, strict=True):
                assert row == {**key, 'present': True, 'geometry_sha256_hex': sha(payload),
                               'coordinate_basis': 'pixel', 'word_count': 1, 'payload': payload}
        key = {**exhibits[0][1], 'page_number': 300}
        assert batch(db, case, [key])['rows'] == [{**key, 'present': False, 'geometry_sha256_hex': None,
                                                'coordinate_basis': None, 'word_count': None, 'payload': None}]
        # Compare actual query plans under the signed actor, not an admin role.
        # No plan contents/IDs printed; only numeric planning/execution times.
        old = db.execute(
            'explain (analyze,buffers,format json) select s.page_number,s.payload '
            'from caseproof.ocr_geometry_sidecars s where s.document_version_id=%s and s.page_number=1',
            (exhibits[0][1]['version_id'],),
        ).fetchone()[0][0]
        new = db.execute(
            'explain (analyze,buffers,format json) select public.caseproof_signed_ocr_geometry_batch(%s,%s::jsonb)',
            (case, json.dumps([exhibit[1] for exhibit in exhibits[:8]])),
        ).fetchone()[0][0]
        print('GEOMETRY_LOCAL_PLAN', old['Planning Time'], old['Execution Time'],
              new['Planning Time'], new['Execution Time'], old['Plan']['Node Type'])
        # Original index-backed reader remains exact and uses caller's RLS.
        original = db.execute('select page_number,payload from public.caseproof_signed_ocr_geometry(%s,1)',
                              (exhibits[0][1]['version_id'],)).fetchall()
        assert original == [(1, exhibits[0][2])]


def test_geometry_batch_actor_case_digest_and_process_denials(matter):
    import psycopg
    org, case, other_case, actor, other, exhibits, foreign, denied, missing = matter
    key = exhibits[0][1]
    for user, cid, pages in (
        (other, case, [key]), (actor, other_case, [foreign[1]]), (actor, case, [key, foreign[1]]),
        (actor, case, [{**key, 'original_sha256_hex': '0' * 64}]),
        (actor, case, [key, denied[1]]), (actor, case, [key, missing[1]]),
        (actor, case, [key, key]), (actor, case, [{**key, 'page_number': 301}]),
        (actor, case, [{**key, 'page_number': 1.5}]), (actor, case, [key] * 9),
        (actor, case, [{**key, 'unexpected': True}]), (actor, case, []),
    ):
        with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            role(db, 'authenticated', user)
            batch(db, cid, pages)
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, 'authenticated', actor)
        db.execute("select set_config('request.jwt.claims',%s,true)",
                   (json.dumps({'role': 'authenticated', 'sub': actor, 'is_anonymous': True}),))
        batch(db, case, [key])
    with connect() as db:
        db.execute('update caseproof.ocr_geometry_sidecars set geometry_sha256_hex=%s '
                   'where document_version_id=%s and page_number=1', ('0' * 64, exhibits[2][1]['version_id']))
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, 'authenticated', actor)
        batch(db, case, [exhibits[2][1]])
    with connect() as db:
        # Other account can read its own valid evidence; no cross-matter leak.
        role(db, 'authenticated', other)
        assert batch(db, other_case, [foreign[1]])['rows'][0]['payload'] == foreign[2]
    with connect() as db:
        policy(db, org, case, exhibits[0][0], key['version_id'], actor, 2, False)
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, 'authenticated', actor)
        batch(db, case, [key])
    with connect() as db:
        db.execute('update caseproof._m1_matter_grants set active=false where case_id=%s and user_id=%s',
                   (case, actor))
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, 'authenticated', actor)
        batch(db, case, [exhibits[1][1]])
    with connect() as db:
        assert db.execute('select has_function_privilege(%s,%s,%s)',
                          ('authenticated', 'public.caseproof_signed_ocr_geometry_batch(uuid,jsonb)', 'EXECUTE')).fetchone() == (True,)
        for who in ('anon', 'service_role'):
            assert db.execute('select has_function_privilege(%s,%s,%s)',
                              (who, 'public.caseproof_signed_ocr_geometry_batch(uuid,jsonb)', 'EXECUTE')).fetchone() == (False,)
        assert db.execute("select prosecdef,provolatile,proconfig from pg_proc where oid="
                          "'public.caseproof_signed_ocr_geometry_batch(uuid,jsonb)'::regprocedure").fetchone() == (
                              False, 's', ['search_path=""'])


def test_geometry_batch_budget_split_authorizes_entire_request(matter):
    import psycopg
    org, case, other_case, actor, other, exhibits, foreign, denied, missing = matter
    large = json.dumps({'padding': '\\' * (3 * 1024 * 1024)})
    with connect() as db:
        first = source(db, org, case, actor, 200, payload=large)
        second = source(db, org, case, actor, 201, payload=large)
    with connect() as db:
        role(db, 'authenticated', actor)
        output = batch(db, case, [first[1], second[1]])
        assert output == {'schema': SCHEMA, 'state': 'split_required', 'rows': []}
        assert batch(db, case, [first[1]])['rows'][0]['payload'] == large
    with connect() as db, pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        role(db, 'authenticated', actor)
        batch(db, case, [first[1], second[1], foreign[1]])
