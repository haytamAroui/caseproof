"""Private SQLite or PostgreSQL run journal. Never reclaim a dispatched run automatically."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any

from cryptography.fernet import Fernet

from application.litigation.luna_multipass_orchestrator import AtomicCallBudget

_RETENTION = 24 * 3600
_UNKNOWN_AFTER = 5 * 60


def digest_key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class ReviewRunLedger:
    """Same-host SQLite by default, or an explicitly configured private PostgreSQL schema.

    Only scoped digests and spending counters are plain. Quotes are encrypted
    with a separately provisioned key, cleared on journal access after expiry.
    Tombstones survive expiry and errors: lost acknowledgement never buys another run.
    In-memory mode is only for explicitly injected disposable advisors/tests.
    """

    def __init__(
        self, path: Path | None = None, encryption_key: bytes | None = None, *, postgres_dsn: str | None = None,
    ) -> None:
        self._postgres = postgres_dsn
        if postgres_dsn is not None and (not postgres_dsn.strip() or path is not None or not encryption_key):
            raise ValueError("one ledger backend and independent encryption key required")
        if path is not None:
            if not encryption_key or not path.is_absolute():
                raise ValueError("private absolute ledger path and independent encryption key required")
            parent = path.parent
            if (
                not parent.is_dir()
                or parent != parent.resolve()
                or path.is_symlink()
                or (
                    os.name == "posix"
                    and (parent.stat().st_mode & 0o077 or parent.stat().st_uid != os.getuid())
                )
            ):
                raise ValueError("private owned ledger directory required")
            fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            os.close(fd)
            if not path.is_file() or (
                os.name == "posix" and (path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid())
            ):
                raise ValueError("private owned ledger file required")
        key = encryption_key if encryption_key is not None else Fernet.generate_key()
        self.cipher = Fernet(key)
        self._lock = RLock()
        self._path = path
        self._memory = (
            sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
            if path is None and postgres_dsn is None
            else None
        )
        with self._txn() as db:
            if self._postgres is None:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS ledger_identity(slot INTEGER PRIMARY KEY, key_id TEXT NOT NULL)"
                )
            key_id = hashlib.sha256(key).hexdigest()
            db.execute("INSERT INTO ledger_identity VALUES(1,?) ON CONFLICT(slot) DO NOTHING", (key_id,))
            if db.execute("SELECT key_id FROM ledger_identity WHERE slot=1").fetchone() != (key_id,):
                raise ValueError("private journal key does not match; explicit recovery required")
            if self._postgres is None:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS review_run(k TEXT PRIMARY KEY, policy TEXT NOT NULL,"
                    " owner TEXT NOT NULL, started BIGINT NOT NULL, status TEXT NOT NULL, body BYTEA)"
                )
            if self._postgres is None:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS spend(k TEXT, stage TEXT, n INTEGER NOT NULL, PRIMARY KEY(k,stage))"
                )

    @property
    def managed_schema(self) -> bool:
        return self._postgres is not None

    @contextmanager
    def _txn(self) -> Iterator[Any]:
        if self._postgres is not None:
            with _postgres_transaction(self._postgres) as session:
                yield session
            return
        with self._lock:
            db = (
                self._memory
                if self._memory is not None
                else sqlite3.connect(str(self._path), timeout=5, isolation_level=None)
            )
            try:
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                if db is not self._memory:
                    db.close()

    def inspect(
        self, key: str, owner: str, policy: str | None = None, *, start: bool = False
    ) -> tuple[str, dict[str, Any] | None]:
        now = int(time.time())
        with self._txn() as db:
            db.execute(
                "UPDATE review_run SET body=NULL,status='result_expired' WHERE body IS NOT NULL AND started<=?",
                (now - _RETENTION,),
            )
            row = db.execute(
                "SELECT policy,owner,started,status,body FROM review_run WHERE k=?", (key,)
            ).fetchone()
            if row is None:
                if start and policy:
                    db.execute(
                        "INSERT INTO review_run VALUES(?,?,?,?,?,NULL)", (key, policy, owner, now, "running")
                    )
                    return "leader", None
                return "missing", None
            if row[1] != owner:
                return "authorization_missing", None
            if policy is not None and row[0] != policy:
                return "settings_conflict", None
            if row[3] == "running":
                return ("outcome_unknown" if now - row[2] >= _UNKNOWN_AFTER else "run_in_progress"), None
            if row[3] != "done" or row[4] is None:
                return str(row[3]), None
            envelope = json.loads(self.cipher.decrypt(bytes(row[4])))
            if (
                not isinstance(envelope, dict)
                or envelope.get("binding") != digest_key(key, owner, row[0])
                or not isinstance(envelope.get("result"), dict)
            ):
                raise ValueError("private queue result does not match run")
            return "done", envelope["result"]

    def finish(self, key: str, result: Mapping[str, Any] | None) -> None:
        with self._txn() as db:
            row = db.execute(
                "SELECT policy,owner FROM review_run WHERE k=? AND status='running'", (key,)
            ).fetchone()
            if row is None:
                return
            raw = None
            if result is not None:
                envelope = {"binding": digest_key(key, row[1], row[0]), "result": result}
                raw = self.cipher.encrypt(json.dumps(envelope, separators=(",", ":")).encode())
            db.execute(
                "UPDATE review_run SET status=?,body=? WHERE k=? AND status='running'",
                ("done" if raw is not None else "outcome_unknown", raw, key),
            )

    def budget(self, key: str, limit: int, stages: Mapping[str, int]) -> AtomicCallBudget:
        return _LedgerBudget(self, key, limit, stages)

    def rotate_encryption_key(
        self,
        old_key: bytes,
        new_key: bytes,
        *,
        postgres_maintenance_dsn: str | None = None,
    ) -> dict[str, int]:
        """Re-encrypt stored run envelopes under new_key while preserving spend counters."""
        if not isinstance(old_key, bytes) or not isinstance(new_key, bytes):
            raise ValueError("old_key and new_key must be Fernet key bytes")
        if old_key == new_key:
            raise ValueError("new_key must differ from old_key")
        old_cipher = Fernet(old_key)
        new_cipher = Fernet(new_key)
        old_key_id = hashlib.sha256(old_key).hexdigest()
        new_key_id = hashlib.sha256(new_key).hexdigest()

        if self._postgres is None:
            if postgres_maintenance_dsn is not None:
                raise ValueError("postgres_maintenance_dsn is only valid for PostgreSQL ledgers")
            with self._txn() as db:
                counts = _rotate_ledger_in_session(
                    db, old_cipher, new_cipher, old_key_id, new_key_id
                )
        else:
            if postgres_maintenance_dsn is None or not postgres_maintenance_dsn.strip():
                raise ValueError(
                    "explicit maintenance PostgreSQL DSN required for ledger key rotation"
                )
            with _postgres_maintenance_transaction(postgres_maintenance_dsn) as db:
                counts = _rotate_ledger_in_session(
                    db, old_cipher, new_cipher, old_key_id, new_key_id
                )
        self.cipher = new_cipher
        return counts


class _LedgerBudget(AtomicCallBudget):
    """Atomic across independent processes on the same ledger volume; reservations never refunded."""

    def __init__(self, ledger: ReviewRunLedger, key: str, limit: int, stages: Mapping[str, int]) -> None:
        super().__init__(limit, stage_limits=stages)
        self.ledger, self.key, self.limit, self.stages = ledger, key, limit, dict(stages)

    def _counts(self, db: Any) -> dict[str, int]:
        return dict(db.execute("SELECT stage,n FROM spend WHERE k=?", (self.key,)))

    def reserve(self, stage: str) -> bool:
        if stage == "!denied":
            return False
        with self.ledger._txn() as db:
            counts = self._counts(db)
            counts.pop("!denied", None)
            ok = sum(counts.values()) < self.limit and counts.get(stage, 0) < self.stages.get(
                stage, self.limit
            )
            db.execute(
                "INSERT INTO spend VALUES(?,?,1) ON CONFLICT(k,stage) DO UPDATE SET n=spend.n+1",
                (self.key, stage if ok else "!denied"),
            )
            return ok

    def snapshot(self) -> dict[str, Any]:
        with self.ledger._txn() as db:
            counts = self._counts(db)
        denied = counts.pop("!denied", 0)
        used = sum(counts.values())
        return {
            "limit": self.limit,
            "used": used,
            "remaining": max(self.limit - used, 0),
            "by_stage": counts,
            "denied": denied,
        }


class _PostgresSession:
    """Only receives internal ledger statements. Values always remain bound parameters."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def execute(self, statement: str, values: tuple[Any, ...] = ()) -> Any:
        return self.connection.execute(statement.replace("?", "%s"), values)


@contextmanager
def _postgres_transaction(dsn: str) -> Iterator[_PostgresSession]:
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    settings = conninfo_to_dict(dsn)
    loopback = {"127.0.0.1", "::1"}
    local = settings.get("host") in loopback and settings.get("hostaddr", settings.get("host")) in loopback
    with psycopg.connect(dsn, connect_timeout=5, sslmode="prefer" if local else "verify-full") as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SET LOCAL statement_timeout = '10s'")
        conn.execute("SET LOCAL search_path = pg_catalog, caseproof_luna, pg_temp")
        # Serialize only short journal operations across hosts. Provider I/O is outside this scope.
        conn.execute("SELECT pg_advisory_xact_lock(164792035, 267)")
        private = conn.execute(
            "SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) "
            "AND pg_has_role(current_user, 'caseproof_luna_runtime', 'USAGE') "
            "AND NOT has_schema_privilege(current_user, n.oid, 'CREATE') AND NOT EXISTS ("
            "SELECT FROM aclexplode(coalesce(nspacl, acldefault('n', nspowner))) a "
            "WHERE a.grantee NOT IN (nspowner, 'caseproof_luna_runtime'::regrole::oid)) "
            "FROM pg_namespace n, pg_roles WHERE nspname='caseproof_luna' AND rolname=current_user"
        ).fetchone()
        if private != (True,):
            raise ValueError("private migrated Luna runtime role required")
        yield _PostgresSession(conn)


@contextmanager
def _postgres_maintenance_transaction(dsn: str) -> Iterator[_PostgresSession]:
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    settings = conninfo_to_dict(dsn)
    loopback = {"127.0.0.1", "::1"}
    local = settings.get("host") in loopback and settings.get("hostaddr", settings.get("host")) in loopback
    with psycopg.connect(dsn, connect_timeout=5, sslmode="prefer" if local else "verify-full") as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SET LOCAL statement_timeout = '10s'")
        conn.execute("SET LOCAL search_path = pg_catalog, caseproof_luna, pg_temp")
        conn.execute("SELECT pg_advisory_xact_lock(164792035, 267)")
        yield _PostgresSession(conn)


def _rotate_ledger_in_session(
    db: Any,
    old_cipher: Fernet,
    new_cipher: Fernet,
    old_key_id: str,
    new_key_id: str,
) -> dict[str, int]:
    row = db.execute("SELECT key_id FROM ledger_identity WHERE slot=1").fetchone()
    if row != (old_key_id,):
        raise ValueError("old ledger key does not match ledger_identity")
    spend_before = {
        (item[0], item[1]): int(item[2])
        for item in db.execute("SELECT k, stage, n FROM spend").fetchall()
    }
    runs = db.execute("SELECT k, policy, owner, body FROM review_run WHERE body IS NOT NULL").fetchall()
    for run_key, policy, owner, body in runs:
        envelope = json.loads(old_cipher.decrypt(bytes(body)))
        if (
            not isinstance(envelope, dict)
            or envelope.get("binding") != digest_key(run_key, owner, policy)
            or not isinstance(envelope.get("result"), dict)
        ):
            raise ValueError("private queue result does not match run during key rotation")
        reencrypted = new_cipher.encrypt(json.dumps(envelope, separators=(",", ":")).encode())
        db.execute("UPDATE review_run SET body=? WHERE k=?", (reencrypted, run_key))
    db.execute("UPDATE ledger_identity SET key_id=? WHERE slot=1", (new_key_id,))
    spend_after = {
        (item[0], item[1]): int(item[2])
        for item in db.execute("SELECT k, stage, n FROM spend").fetchall()
    }
    if spend_after != spend_before:
        raise RuntimeError("spend ledger changed during key rotation")
    return {
        "reencrypted_runs": len(runs),
        "preserved_spend_rows": len(spend_before),
        "preserved_spend_total": sum(spend_before.values()),
    }
