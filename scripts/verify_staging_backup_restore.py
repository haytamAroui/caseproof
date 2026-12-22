"""Staging backup/restore, erasure-replay, spend-preservation, and key-rotation drill (PR #293).

Supports:
  --verify-offline-drill   Zero-DB reproducible drill verifying ledger restore, spend preservation,
                           erasure replay, Fernet key rotation, and HMAC receipt overlap rotation.
  --disposable-postgres    Full PostgreSQL 17 dump/restore drill in isolated CI only.

Never executes against live caseproof-dev or production Supabase.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from application.security.staging_readiness import (
    SQLITE_RESTORE_TABLES,
    evaluate_backup_restore_evidence,
)
from apps.api.dossier_journey import DossierStore
from apps.api.luna_run_ledger import ReviewRunLedger

_PUBLISHABLE = "sb_publishable_" + "a" * 40
_ADMIN = "sb_secret_" + "b" * 40
_HMAC_V1 = "caseproof-staging-hmac-drill-v1-secret-material-0001"
_HMAC_V2 = "caseproof-staging-hmac-drill-v2-secret-material-0002"
_MANIFEST_PAYLOAD = {
    "schema": "caseproof-reviewed-release-v1",
    "case_id": "11111111-1111-4111-8111-111111111111",
    "release_id": "22222222-2222-4222-8222-222222222222",
    "snapshot_hash": "a" * 64,
}


def run_offline_drill() -> dict[str, Any]:
    """Run a deterministic zero-network backup/restore + key-rotation drill."""
    started = time.monotonic()
    old_fernet = Fernet.generate_key()
    new_fernet = Fernet.generate_key()

    with tempfile.TemporaryDirectory(prefix="caseproof-restore-drill-") as tmp:
        root = Path(tmp)
        source_dir = root / "source"
        restore_dir = root / "restore"
        source_dir.mkdir(mode=0o700)
        restore_dir.mkdir(mode=0o700)
        os.chmod(source_dir, 0o700)
        os.chmod(restore_dir, 0o700)

        source_db = source_dir / "ledger.db"
        backup_db = root / "backup.db"
        restored_db = restore_dir / "ledger.db"

        ledger = ReviewRunLedger(source_db, old_fernet)
        assert ledger.inspect("run-surviving", "owner-1", "v1", start=True)[0] == "leader"
        ledger.finish("run-surviving", {"quote": "synthetic-surviving"})
        assert ledger.inspect("run-erased", "owner-1", "v1", start=True)[0] == "leader"
        ledger.finish("run-erased", {"quote": "synthetic-erased"})
        budget = ledger.budget("staging-synthetic-eu-v1", 12, {})
        assert budget.reserve("attempt") is True
        assert budget.reserve("attempt") is True
        spend_before = int(budget.snapshot()["used"])
        assert spend_before == 2

        store_v1 = DossierStore(_PUBLISHABLE, receipt_secret=_ADMIN, hmac_secret=_HMAC_V1)
        receipt_v1 = store_v1.receipt(_MANIFEST_PAYLOAD)
        manifest_digest = hashlib.sha256(
            json.dumps(_MANIFEST_PAYLOAD, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        # Consistent SQLite backup snapshot before post-backup erasure.
        with sqlite3.connect(source_db) as src_conn, sqlite3.connect(backup_db) as bkp_conn:
            src_conn.execute("CREATE TABLE receipt_probe (payload TEXT NOT NULL, receipt TEXT NOT NULL)")
            src_conn.execute("INSERT INTO receipt_probe VALUES (?,?)", (json.dumps(_MANIFEST_PAYLOAD), receipt_v1))
            src_conn.commit()
            before = {name: src_conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                      for name in SQLITE_RESTORE_TABLES}
            src_conn.backup(bkp_conn)

        # Simulate post-backup erasure in source ledger.
        with sqlite3.connect(source_db) as src_conn:
            src_conn.execute(
                "UPDATE review_run SET status='erased', body=NULL WHERE k=?",
                ("run-erased",),
            )
            src_conn.commit()

        # Restore into isolated target path and observe stale-backup resurrection before replay.
        shutil.copy2(backup_db, restored_db)
        os.chmod(restored_db, 0o600)
        restored_ledger = ReviewRunLedger(restored_db, old_fernet)
        resurrected = restored_ledger.inspect("run-erased", "owner-1", "v1")
        stale_resurrected_before_replay = resurrected == ("done", {"quote": "synthetic-erased"})

        # Replay erasure journal onto restored copy.
        with sqlite3.connect(restored_db) as rst_conn:
            relation_counts = {name: {"before": before[name], "after": rst_conn.execute(
                f"SELECT count(*) FROM {name}").fetchone()[0]} for name in SQLITE_RESTORE_TABLES}
            restored_receipt = rst_conn.execute("SELECT payload, receipt FROM receipt_probe").fetchone()
            rst_conn.execute(
                "UPDATE review_run SET status='erased', body=NULL WHERE k=?",
                ("run-erased",),
            )
            rst_conn.commit()
        after_replay_erased = restored_ledger.inspect("run-erased", "owner-1", "v1")
        stale_removed_after_replay = after_replay_erased[0] == "erased" and after_replay_erased[1] is None
        after_replay_surviving = restored_ledger.inspect("run-surviving", "owner-1", "v1")
        surviving_preserved = after_replay_surviving == ("done", {"quote": "synthetic-surviving"})

        # Rotate Fernet ledger key and prove spend counters remain unchanged and old key fails.
        rotation_counts = restored_ledger.rotate_encryption_key(old_fernet, new_fernet)
        old_key_rejected = False
        try:
            ReviewRunLedger(restored_db, old_fernet)
        except ValueError:
            old_key_rejected = True
        reopened = ReviewRunLedger(restored_db, new_fernet)
        reopened_surviving = reopened.inspect("run-surviving", "owner-1", "v1")
        spend_after = int(reopened.budget("staging-synthetic-eu-v1", 12, {}).snapshot()["used"])
        spend_totals_preserved = (
            spend_after == spend_before
            and rotation_counts["preserved_spend_total"] == spend_before
            and old_key_rejected
            and reopened_surviving == ("done", {"quote": "synthetic-surviving"})
        )

        # Rotate receipt HMAC key with overlap and prove receipt continuity + tamper rejection.
        store_v2 = DossierStore(
            _PUBLISHABLE,
            receipt_secret=_ADMIN,
            hmac_secret=_HMAC_V2,
            previous_hmac_secrets=(_HMAC_V1,),
        )
        manifest_receipt_verified = (
            restored_receipt is not None
            and json.loads(restored_receipt[0]) == _MANIFEST_PAYLOAD
            and store_v2.verify_receipt(json.loads(restored_receipt[0]), restored_receipt[1])
            and not store_v2.verify_receipt({**_MANIFEST_PAYLOAD, "tampered": True}, receipt_v1)
            and len(manifest_digest) == 64
        )

    evidence: dict[str, Any] = {
        "schema": "caseproof-backup-restore-evidence-v1",
        "mode": "offline_drill",
        "relation_counts": relation_counts,
        "spend_totals_preserved": spend_totals_preserved,
        "erasure_replay_verified": (
            stale_resurrected_before_replay and stale_removed_after_replay and surviving_preserved
        ),
        "stale_resurrected_before_replay": stale_resurrected_before_replay,
        "stale_removed_after_replay": stale_removed_after_replay,
        "surviving_preserved": surviving_preserved,
        "manifest_receipt_verified": manifest_receipt_verified,
        "fernet_rotation_reencrypted_runs": rotation_counts["reencrypted_runs"],
        "old_fernet_key_rejected": old_key_rejected,
        "duration_seconds": round(time.monotonic() - started, 3),
        "real_provider_backup_tested": False,
        "limitation": "Offline SQLite and HMAC/Fernet drill only; does not test live Supabase PITR.",
    }
    assessment = evaluate_backup_restore_evidence(evidence)
    return {**evidence, "assessment": assessment}


def run_disposable_postgres_drill() -> dict[str, Any]:
    """Run full PostgreSQL 17 dump/restore acceptance in disposable CI only."""
    if os.environ.get("CASEPROOF_DISPOSABLE_DB") != "YES":
        raise RuntimeError("CASEPROOF_DISPOSABLE_DB=YES required")
    if os.environ.get("CASEPROOF_P6_RESTORE_DISPOSABLE") != "YES":
        raise RuntimeError("CASEPROOF_P6_RESTORE_DISPOSABLE=YES required")
    if os.environ.get("CI") != "true":
        raise RuntimeError("Disposable PostgreSQL restore drill is permitted only in CI")

    from scripts.p6_disposable_restore import main as p6_restore_main

    started = time.monotonic()
    measurements = p6_restore_main()
    evidence: dict[str, Any] = {
        "schema": "caseproof-backup-restore-evidence-v1",
        "mode": "disposable_postgres",
        **measurements,
        "duration_seconds": round(time.monotonic() - started, 3),
        "real_provider_backup_tested": False,
        "limitation": "Disposable PostgreSQL 17 CI drill only; live Supabase backup restore remains open.",
    }
    return {**evidence, "assessment": evaluate_backup_restore_evidence(evidence)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify-offline-drill", action="store_true")
    group.add_argument("--disposable-postgres", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    result = run_offline_drill() if args.verify_offline_drill else run_disposable_postgres_drill()
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["assessment"]["passed"] is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
