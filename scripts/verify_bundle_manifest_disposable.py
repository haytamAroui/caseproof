"""Installed SQL regression for staged intake. Dedicated local disposable PostgreSQL only."""

from __future__ import annotations

from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from scripts.verify_s2_002_database import _env

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _sources(n):
    return [
        {
            "filename": f"synthetic-{i}",
            "role": ("draft", "inventory")[i] if i < 2 else "exhibit",
            "media_type": (DOCX, "text/plain")[i] if i < 2 else PDF,
            "sha256": f"{i:064x}",
            "byte_length": 10 + i,
        }
        for i in range(n)
    ]


def _masked(conn, sql, args=()):
    try:
        with conn.transaction():  # a savepoint, never replay a mutation
            conn.execute(sql, args)
    except psycopg.errors.InsufficientPrivilege:
        return
    raise AssertionError("Expected masked/denied SQL result")


def check(conn, *, prior=False):
    """Call the installed public writer+reader, as the same signed test actor."""
    if not prior:
        for role in ("anon", "authenticated", "service_role"):
            allowed = conn.execute(
                "select has_function_privilege(%s, 'public.caseproof_dev_bundle_manifest_original(uuid)', 'execute')",
                (role,),
            ).fetchone()[0]
            assert allowed is False
    actor, other, org = (uuid4() for _ in range(3))
    conn.execute("insert into auth.users(id,instance_id) values (%s,%s),(%s,%s)", (actor, org, other, org))
    conn.execute("insert into caseproof.organizations(id,display_name) values(%s,'Synthetic intake')", (org,))
    actions = ["case:read", "evidence:read", "finding:write", "review:request"]
    permissions = ["case:read", "evidence:read", "evidence:upload", "draft:check", "review:request"]
    for user in (actor, other):
        conn.execute(
            "insert into caseproof.organization_members(org_id,user_id,actions) values(%s,%s,%s)",
            (org, user, actions),
        )

    def sign(user):
        conn.execute("set local role authenticated")
        conn.execute(
            "select set_config('request.jwt.claim.sub',%s,true), set_config('request.jwt.claims',%s,true)",
            (str(user), '{"role":"authenticated"}'),
        )

    read = "select public.caseproof_dev_bundle_manifest(%s)"
    for n in (3, 4, 52):
        case, request = uuid4(), uuid4()
        conn.execute("reset role")
        conn.execute(
            "insert into caseproof.cases(id,org_id,created_by_user,effective_policy_version)"
            " values(%s,%s,%s,'synthetic')",
            (case, org, actor),
        )
        conn.execute(
            "insert into caseproof._m1_matter_grants(org_id,case_id,user_id,role,permissions)"
            " values(%s,%s,%s,'reviewer',%s)",
            (org, case, actor, permissions),
        )
        sign(actor)
        original = conn.execute(
            "select public.caseproof_dev_register_bundle(%s,%s,%s)", (case, request, Jsonb(_sources(n)))
        ).fetchone()[0]["sources"]
        if prior and n != 4:
            _masked(conn, read, (case,))
            continue

        rows = conn.execute(read, (case,)).fetchone()[0]["sources"]
        assert len(rows) == n
        assert [{k: r[k] for k in o} for r, o in zip(rows, original, strict=True)] == original
        assert all(r["version_number"] == 1 for r in rows)
        # A committed corrected draft overlays precisely the original draft; never its siblings.
        if n == 52 and not prior:
            conn.execute("reset role")
            revised, draft = uuid4(), original[0]
            conn.execute(
                "insert into caseproof.document_versions(id,org_id,document_id,version_number,"
                "original_sha256_hex,byte_length,media_type,bundle_role)"
                " values(%s,%s,%s,2,repeat('e',64),29,%s,'draft')",
                (revised, org, draft["document_id"], DOCX),
            )
            conn.execute(
                "insert into caseproof.dossier_draft_revisions(org_id,case_id,request_id,actor_id,"
                "document_id,parent_version_id,version_id,parent_snapshot_hash,reference_id,"
                "command_sha256,original_sha256,byte_length,state,activated_at) "
                "values(%s,%s,%s,%s,%s,%s,%s,repeat('b',64),'ref-0000',"
                "repeat('c',64),repeat('e',64),29,'active',clock_timestamp())",
                (org, case, uuid4(), actor, draft["document_id"], draft["version_id"], revised),
            )
            sign(actor)
            corrected = conn.execute(read, (case,)).fetchone()[0]["sources"]
            assert corrected[0] == {
                **rows[0],
                "version_id": str(revised),
                "version_number": 2,
                "sha256": "e" * 64,
                "byte_length": 29,
            }
            assert corrected[1:] == rows[1:]
        # Previously authorized users lose access on a fresh read after grant revocation.
        conn.execute("reset role")
        conn.execute(
            "update caseproof._m1_matter_grants set active=false where case_id=%s and user_id=%s",
            (case, actor),
        )
        sign(actor)
        _masked(conn, read, (case,))
        conn.execute("reset role")
        conn.execute(
            "update caseproof._m1_matter_grants set active=true where case_id=%s and user_id=%s",
            (case, actor),
        )
        sign(actor)
        # The private helper must stay inaccessible to the authenticated role.
        _masked(conn, "select public.caseproof_dev_bundle_manifest_original(%s)", (case,))
        sign(other)
        _masked(conn, read, (case,))
        sign(actor)
        # Compare *every* immutable registered row to current persisted metadata.
        # n-1 can be within the valid range too, but cannot be accepted.
        conn.execute("reset role")
        conn.execute(
            "update caseproof.documents set source_label='changed' where id=%s",
            (original[-1]["document_id"],),
        )
        sign(actor)
        _masked(conn, read, (case,))
        if n == 52 and not prior:
            conn.execute("reset role")
            conn.execute(
                "update caseproof.documents set source_label=%s where id=%s",
                (original[-1]["filename"], original[-1]["document_id"]),
            )
            # Confirm stale/orphaned signed operations cannot fabricate a second copy of one row.
            repeated = [original[0], original[1], original[2], *original[2:-1]]
            conn.execute(
                "update caseproof._dev_journey_operations set response=jsonb_set(response,'{sources}',%s)"
                " where request_id=%s",
                (Jsonb(repeated), request),
            )
            sign(actor)
            _masked(conn, read, (case,))
    conn.execute("reset role")


def main():
    env = _env()
    with psycopg.connect(
        host=env["PGHOST"],
        port=env.get("PGPORT", "5432"),
        dbname=env["PGDATABASE"],
        user=env["PGUSER"],
        password=env.get("PGPASSWORD", ""),
    ) as conn:
        with conn.transaction(force_rollback=True):
            check(conn)
    print("BUNDLE_MANIFEST_3_4_52_AUTHORIZED_ORDER_AND_INTEGRITY_PASSED")


if __name__ == "__main__":
    main()
