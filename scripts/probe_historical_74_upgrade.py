"""Upgrade the immutable 74-record historical base through the latest explicit candidate.

The historical snapshot and base stay untouched. Each reviewed migration listed
in PENDING is applied in order without resetting the disposable database.

Local Supabase CLI only: no live access, no writes to historical migrations,
and no claim of schema parity with the currently running shared dev project.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.audit_migration_inventory import ROOT, SNAPSHOT
from scripts.disposable_replay_candidate import replay_plan
from scripts.fresh_supabase_cli_profile import validate_environment
from scripts.probe_supabase_cli_local import (
    CLI_VERSION,
    error_category,
    execute,
    isolate_local_service_ports,
    output_tail,
)
from scripts.verify_migration_lineage import LINEAGE, verify_lineage

PR204 = ROOT / "supabase/migrations/20261106210000_caseproof_release_acknowledgement_fence.sql"
HARDENING = ROOT / "supabase/migrations/20261113000000_caseproof_platform_hardening.sql"
CONDITIONS = ROOT / "supabase/migrations/20261124030604_caseproof_signed_matter_conditions.sql"
OMISSION = ROOT / "supabase/migrations/20261124030659_caseproof_signed_review_omission_disposition.sql"
RIGHTS_RECORDED = ROOT / "supabase/migrations/20261220032500_caseproof_rights_recorded_projection.sql"
LUNA_LEDGER = ROOT / "supabase/migrations/20261220161500_caseproof_luna_private_ledger.sql"
LEGAL_DECISIONS = ROOT / "supabase/migrations/20261222120000_caseproof_legal_reference_decisions.sql"
MULTI_EXHIBIT = ROOT / "supabase/migrations/20261223100000_caseproof_multi_exhibit_intake_capacity.sql"
SCALABLE_OCR = ROOT / "supabase/migrations/20261223110000_caseproof_scalable_ocr_cache_and_jobs.sql"
MANIFEST_CAPACITY = ROOT / "supabase/migrations/20261223120000_caseproof_bundle_manifest_reader_capacity.sql"
EDITION_CHOICES = ROOT / "supabase/migrations/20261223140000_caseproof_reviewed_edition_choices.sql"
GEOMETRY_BATCH = ROOT / "supabase/migrations/20261223150000_caseproof_signed_ocr_geometry_batch.sql"
RIGHTS_BUNDLE = ROOT / "supabase/migrations/20261223160000_caseproof_signed_rights_bundle_snapshot.sql"
MATTER_TITLE_REPORT_ORDER = ROOT / "supabase/migrations/20261224120000_caseproof_matter_title_and_report_order.sql"
STALE_RECOVERY = ROOT / "supabase/migrations/20261224213000_caseproof_m05_stale_recovery.sql"
PENDING = (PR204, HARDENING, CONDITIONS, OMISSION, RIGHTS_RECORDED, LUNA_LEDGER, LEGAL_DECISIONS, MULTI_EXHIBIT, SCALABLE_OCR, MANIFEST_CAPACITY, EDITION_CHOICES, GEOMETRY_BATCH, RIGHTS_BUNDLE, MATTER_TITLE_REPORT_ORDER, STALE_RECOVERY)
BASE_COUNT = 74
HISTORY_COUNT = 78
APPLY = re.compile(r"Applying migration ([0-9]{14}_[A-Za-z0-9_-]+\.sql)")


def historical_sources() -> list[tuple[str, Path, str]]:
    # Never label a partial pending replay as the current upgrade candidate.
    # The complete canonical manifest and reviewed append bytes must agree.
    if replay_plan()[-len(PENDING):] != list(PENDING):
        raise ValueError("Historical pending suffix does not cover the current reviewed candidate")
    report = verify_lineage()
    if report["all_applied_sql_receipts_locatable"] is not True:
        raise ValueError("Migration lineage verification failed")
    ledger = json.loads(LINEAGE.read_text(encoding="utf-8"))
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    documented = {
        item["version"]: item for item in (
            ledger["remote_only"] + ledger["matching_version_receipts"]
        )
    }
    if len(documented) != HISTORY_COUNT or len(snapshot["applied"]) != HISTORY_COUNT:
        raise ValueError(f"Expected immutable {HISTORY_COUNT}-record history")
    pending_versions = {pending.name.split("_", 1)[0] for pending in PENDING}
    manifest: list[tuple[str, Path, str]] = []
    for item in snapshot["applied"]:
        version, name = item["version"], item["name"]
        if version in pending_versions:
            continue
        receipt = documented[version]
        if receipt["name"] != name:
            raise ValueError("Historical migration names no longer match")
        if receipt["source_state"] == "EXACT_SOURCE":
            path = receipt.get("source_path") or receipt["candidate_path"]
        else:
            path = receipt["applied_receipt_path"]
        absolute = (ROOT / path).resolve()
        if not absolute.is_relative_to(ROOT.resolve()) or not absolute.is_file():
            raise ValueError("Missing or unsafe applied SQL source path")
        sql = absolute.read_bytes()
        sha = hashlib.sha256(sql).hexdigest()
        if sha != receipt["recorded_sha256"]:
            raise ValueError("Historical SQL source fingerprint mismatch")
        if len(sql.decode("utf-8")) != receipt["recorded_chars"]:
            raise ValueError("Historical SQL character count mismatch")
        filename = f"{version}_{name}.sql"
        manifest.append((filename, absolute, sha))
    names = [name for name, _, _ in manifest]
    if len(set(names)) != BASE_COUNT or names != sorted(names):
        raise ValueError("Deployed history does not have unique sorted versions")
    for pending in PENDING:
        if pending.name in names:
            raise ValueError(
                f"Pending migration unexpectedly part of applied history: {pending.name}"
            )
    return manifest


def copy_historical_sql(folder: Path, manifest: list[tuple[str, Path, str]]) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    fingerprint = hashlib.sha256()
    for filename, original, digest in manifest:
        dest = folder / filename
        if dest.exists():
            raise ValueError("Duplicate historical destination")
        shutil.copyfile(original, dest)
        if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Historical applied SQL changed while copying")
        fingerprint.update(filename.encode("utf-8") + b"\0" + bytes.fromhex(digest))
    return fingerprint.hexdigest()


def probe_historical_upgrade() -> dict[str, object]:
    env = dict(os.environ)
    validate_environment(env)
    version = subprocess.run(
        ["supabase", "--version"], env=env, capture_output=True,
        text=True, timeout=30, check=False,
    )
    if version.returncode or CLI_VERSION not in version.stdout:
        raise RuntimeError("Pinned Supabase CLI version unavailable")
    files = historical_sources()
    result: dict[str, object] = {
        "scope": "isolated_local_reconstruction_of_recorded_dev_history",
        "cli_version": CLI_VERSION,
        "historical_statements": len(files),
        "historical_sql_receipts_verified": True,
        "real_dev_schema_parity_verified": False,
        "signed_live_release_verified": False,
        "release_deployment_authorized": False,
        "remote_database_modified": False,
    }
    with tempfile.TemporaryDirectory(prefix="caseproof-historical-cli-") as tmp:
        root = Path(tmp).resolve()
        init = execute(["supabase", "init", "--yes"], root, env, 120)
        if init.returncode:
            return result | {
                "status": "HISTORICAL_PROFILE_INIT_FAILED",
                "error_category": error_category(init.stdout + init.stderr),
            }
        try:
            isolate_local_service_ports(root / "supabase" / "config.toml")
            started = execute(["supabase", "start"], root, env, 720)
            if started.returncode:
                return result | {
                    "status": "HISTORICAL_LOCAL_STACK_FAILED",
                    "error_category": error_category(started.stdout + started.stderr),
                    "cli_output_tail": output_tail(started.stdout + "\n" + started.stderr),
                }
            folder = root / "supabase/migrations"
            receipt = copy_historical_sql(folder, files)
            reset = execute(
                ["supabase", "db", "reset", "--local", "--no-seed"],
                root, env, 720,
            )
            output = reset.stdout + "\n" + reset.stderr
            attempted = APPLY.findall(output)
            if reset.returncode:
                return result | {
                    "status": "HISTORICAL_74_FULL_CLI_REPLAY_BLOCKED",
                    "observed_apply_count": len(attempted),
                    "first_failed_version": attempted[-1] if attempted else None,
                    "error_category": error_category(output),
                    "cli_output_tail": output_tail(output),
                    "historical_profile_sha256": receipt,
                }
            if len(attempted) != BASE_COUNT or set(attempted) != {x[0] for x in files}:
                return result | {
                    "status": "HISTORICAL_APPLY_COUNT_UNPROVEN",
                    "observed_apply_count": len(attempted),
                }
            for pending in PENDING:
                shutil.copyfile(pending, folder / pending.name)
                if (folder / pending.name).read_bytes() != pending.read_bytes():
                    raise RuntimeError(f"Pending SQL bytes changed: {pending.name}")
            # Apply exactly the next pending migrations in order without resetting.
            upgrade = execute(["supabase", "migration", "up", "--local"], root, env, 360)
            out = upgrade.stdout + "\n" + upgrade.stderr
            applied = APPLY.findall(out)
            pending_names = [pending.name for pending in PENDING]
            if upgrade.returncode or applied != pending_names:
                return result | {
                    "status": "PENDING_HISTORICAL_LOCAL_UPGRADE_BLOCKED",
                    "observed_pending_apply": applied,
                    "expected_pending_apply": pending_names,
                    "error_category": error_category(out),
                    "cli_output_tail": output_tail(out),
                    "historical_profile_sha256": receipt,
                }
            return result | {
                "status": "HISTORICAL_74_TO_CURRENT_LOCAL_UPGRADE_PASSED",
                "historical_applied_count": BASE_COUNT,
                "pending_applied_count": len(PENDING),
                "latest_pending_migration": PENDING[-1].name,
                "repo_migration_count": len(list((ROOT / "supabase/migrations").glob("*.sql"))),
                "historical_profile_sha256": receipt,
                "historical_replay_verified": True,
                "local_upgrade_path_verified": True,
            }
        finally:
            execute(["supabase", "stop", "--no-backup"], root, env, 180)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = probe_historical_upgrade()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "HISTORICAL_74_TO_CURRENT_LOCAL_UPGRADE_PASSED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
