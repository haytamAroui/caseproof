"""Disposable PostgreSQL 17 acceptance, isolated from hosted databases."""

import hashlib
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from cryptography.fernet import Fernet

from application.litigation.content_release import ContentRelease
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.requesty_legal_review import DOSSIER_REQUESTY_DESTINATION
from apps.api.review_content_grants import REVIEW_CONSENT_TERMS, ReviewContentGrantStore


def main() -> None:
    if os.getenv("CASEPROOF_DISPOSABLE_DB") != "YES":
        raise RuntimeError("disposable PostgreSQL required")
    dsn_admin = "host=127.0.0.1 hostaddr=127.0.0.1 port=5432 dbname=caseproof_s2_ci user=postgres"
    migration = Path("supabase/migrations/20261220161500_caseproof_luna_private_ledger.sql")
    password = secrets.token_hex(24)
    with psycopg.connect(dsn_admin, autocommit=True) as conn:
        conn.execute(migration.read_text(encoding="utf-8"))
        conn.execute(psycopg.sql.SQL("CREATE ROLE luna_ci LOGIN PASSWORD {}").format(psycopg.sql.Literal(password)))
        conn.execute("GRANT caseproof_luna_runtime TO luna_ci")
        assert conn.execute(
            "SELECT count(*) FROM pg_roles WHERE rolname IN ('authenticated','anon','service_role') "
            "AND has_schema_privilege(oid,'caseproof_luna','USAGE')"
        ).fetchone() == (0,)
    dsn = dsn_admin.replace("user=postgres", "user=luna_ci") + " password=" + password
    with psycopg.connect(dsn, autocommit=True) as conn:
        for statement in (
            "CREATE TABLE caseproof_luna.forbidden(id int)",
            "DELETE FROM caseproof_luna.spend",
            "UPDATE caseproof_luna.ledger_identity SET key_id='replaced'",
            "DELETE FROM caseproof_luna.review_run",
        ):
            try:
                conn.execute(statement)
            except psycopg.errors.InsufficientPrivilege:
                continue
            raise AssertionError("excessive runtime permissions")
        conn.execute("INSERT INTO caseproof_luna.spend VALUES ('probe','attempt',1)")
        try:
            conn.execute("UPDATE caseproof_luna.spend SET n=1 WHERE k='probe'")
        except psycopg.errors.CheckViolation:
            pass
        else:
            raise AssertionError("counter reset allowed")
    key = Fernet.generate_key()

    def host() -> ReviewRunLedger:
        return ReviewRunLedger(encryption_key=key, postgres_dsn=dsn)

    workers = [host() for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:
        states = list(pool.map(lambda w: w.inspect("run", "owner", "v2", start=True)[0], workers))
        assert states.count("leader") == 1
        assert states.count("run_in_progress") == 3
        assert sum(pool.map(lambda w: w.budget("shared", 1, {}).reserve("verification"), workers)) == 1
    workers[0].finish("run", {"quote": "synthetic-only"})
    assert host().inspect("run", "owner", "v2") == ("done", {"quote": "synthetic-only"})
    assert not host().budget("shared", 1, {}).reserve("verification")
    assert host().inspect("run", "other")[0] == "authorization_missing"
    case, brief, snap, token = "test-case", "brief", "a" * 64, "test-only"
    dest = DOSSIER_REQUESTY_DESTINATION
    release = ContentRelease(case, brief, snap, dest, hashlib.sha256(token.encode()).hexdigest(),
                             datetime.now(UTC) + timedelta(seconds=90), None)
    a, b = ReviewContentGrantStore(host()), ReviewContentGrantStore(host())
    a.record_grant(release, REVIEW_CONSENT_TERMS)
    assert b.lookup(token, case, brief, snap, None, dest) is not None
    b.revoke_grant(case, brief, snap, token, None, dest)
    assert a.lookup(token, case, brief, snap, None, dest) is None
    new_key = Fernet.generate_key()
    try:
        host().rotate_encryption_key(key, new_key, postgres_maintenance_dsn=dsn)
    except psycopg.errors.InsufficientPrivilege:
        pass
    else:
        raise AssertionError("runtime role was allowed to rotate ledger_identity")
    rotated = host().rotate_encryption_key(key, new_key, postgres_maintenance_dsn=dsn_admin)
    assert rotated["reencrypted_runs"] >= 1
    assert rotated["preserved_spend_total"] >= 2
    try:
        ReviewRunLedger(encryption_key=key, postgres_dsn=dsn)
    except ValueError:
        pass
    else:
        raise AssertionError("old Fernet key still accepted after rotation")
    rotated_host = ReviewRunLedger(encryption_key=new_key, postgres_dsn=dsn)
    assert rotated_host.inspect("run", "owner", "v2") == ("done", {"quote": "synthetic-only"})
    assert not rotated_host.budget("shared", 1, {}).reserve("verification")
    print("LUNA_POSTGRES_CONCURRENCY_REPLAY_REVOCATION_PASSED")
    print("LUNA_POSTGRES_FERNET_ROTATION_AND_SPEND_PRESERVATION_PASSED")


if __name__ == "__main__":
    main()
