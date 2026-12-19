"""Private, same-host SQLite run journal. Never reclaim a dispatched run automatically."""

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
    """One local file shared by every worker, not a distributed/replicated database.

    Only scoped digests and spending counters are plain. Quotes are encrypted
    with a separately provisioned key, cleared on journal access after expiry.
    Tombstones survive expiry and errors: lost acknowledgement never buys another run.
    In-memory mode is only for explicitly injected disposable advisors/tests.
    """

    def __init__(self, path: Path | None = None, encryption_key: bytes | None = None) -> None:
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
            if path is None
            else None
        )
        with self._txn() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS ledger_identity(slot INTEGER PRIMARY KEY, key_id TEXT NOT NULL)"
            )
            key_id = hashlib.sha256(key).hexdigest()
            db.execute("INSERT OR IGNORE INTO ledger_identity VALUES(1,?)", (key_id,))
            if db.execute("SELECT key_id FROM ledger_identity WHERE slot=1").fetchone() != (key_id,):
                raise ValueError("private journal key does not match; explicit recovery required")
            db.execute(
                "CREATE TABLE IF NOT EXISTS review_run(k TEXT PRIMARY KEY, policy TEXT NOT NULL,"
                " owner TEXT NOT NULL, started INTEGER NOT NULL, status TEXT NOT NULL, body BLOB)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS spend(k TEXT, stage TEXT, n INTEGER NOT NULL, PRIMARY KEY(k,stage))"
            )

    @contextmanager
    def _txn(self) -> Iterator[sqlite3.Connection]:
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


class _LedgerBudget(AtomicCallBudget):
    """Atomic across independent processes on the same ledger volume; reservations never refunded."""

    def __init__(self, ledger: ReviewRunLedger, key: str, limit: int, stages: Mapping[str, int]) -> None:
        super().__init__(limit, stage_limits=stages)
        self.ledger, self.key, self.limit, self.stages = ledger, key, limit, dict(stages)

    def _counts(self, db: sqlite3.Connection) -> dict[str, int]:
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
                "INSERT INTO spend VALUES(?,?,1) ON CONFLICT(k,stage) DO UPDATE SET n=n+1",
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
