"""Integrated staging readiness pre-flight gate (PR #293).

Validates compose hardening, secret-free staging env template, zero-downtime key
rotation wiring, backup/restore drill evidence, deployment assessments, and
branch protection audit while keeping mandatory human/owner gates explicit.

Never authorizes confidential client data uploads.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from application.security.deployment_assessment import assess
from application.security.staging_readiness import (
    audit_branch_protection_state,
    audit_compose_stack,
    audit_env_template,
    evaluate_backup_restore_evidence,
    evaluate_staging_readiness,
)
from apps.api.supabase_config import DEFAULT_DEV_ORIGINALS_BUCKET, DEFAULT_DEV_PROJECT_REF
from scripts.verify_staging_backup_restore import run_offline_drill

ROOT = Path(__file__).resolve().parents[1]


def _check_rotation_capabilities() -> dict[str, bool]:
    prod_compose = (ROOT / "docker" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    ocr_srv = (ROOT / "apps" / "ocr_worker" / "server.py").read_text(encoding="utf-8")
    packaged_entry = (ROOT / "apps" / "api" / "packaged_entry.py").read_text(encoding="utf-8")
    luna_ledger = (ROOT / "apps" / "api" / "luna_run_ledger.py").read_text(encoding="utf-8")
    write_srv = (ROOT / "apps" / "write_authorizer" / "server.py").read_text(encoding="utf-8")
    return {
        "ocr_worker_previous_tokens": (
            "CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS" in ocr_srv
            and "CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS" in prod_compose
        ),
        "proxy_previous_shared_secrets": (
            "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS" in packaged_entry
            and "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS" in prod_compose
        ),
        "write_auth_previous_hmac_secrets": (
            "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS" in write_srv
            and "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS" in prod_compose
        ),
        "receipt_hmac_previous_secrets": (
            "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS" in packaged_entry
            and "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS" in prod_compose
        ),
        "luna_fernet_key_rotation": "def rotate_encryption_key(" in luna_ledger,
    }


def run_preflight(
    *,
    root: Path = ROOT,
    backup_restore_report: Path | None = None,
    branch_protection_report: Path | None = None,
) -> dict[str, Any]:
    """Execute the full automated staging readiness pre-flight report."""
    prod_yaml = (root / "docker" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    staging_yaml = (root / "docker" / "docker-compose.staging.yml").read_text(encoding="utf-8")
    nginx_tpl = (root / "docker" / "nginx" / "caseproof.conf.template").read_text(encoding="utf-8")
    env_template = (root / "docker" / ".env.staging.example").read_text(encoding="utf-8")
    policy = json.loads(
        (root / "docs" / "security" / "branch_protection_policy.v1.json").read_text(encoding="utf-8")
    )

    compose_audit = audit_compose_stack(prod_yaml, staging_yaml, nginx_tpl)
    env_audit = audit_env_template(
        env_template,
        forbidden_project_refs=(DEFAULT_DEV_PROJECT_REF,),
        forbidden_buckets=(DEFAULT_DEV_ORIGINALS_BUCKET,),
    )
    rotation_capabilities = _check_rotation_capabilities()

    if backup_restore_report is not None:
        raw_restore = json.loads(backup_restore_report.read_text(encoding="utf-8"))
        backup_restore_audit = evaluate_backup_restore_evidence(raw_restore)
    else:
        backup_restore_audit = run_offline_drill()["assessment"]

    if branch_protection_report is not None:
        raw_bp = json.loads(branch_protection_report.read_text(encoding="utf-8"))
        if isinstance(raw_bp, dict) and "passed" in raw_bp and "issues" in raw_bp:
            branch_audit = raw_bp
        else:
            branch_audit = audit_branch_protection_state(
                policy,
                protection_payload=raw_bp.get("protection") if isinstance(raw_bp, dict) else None,
                rulesets_payload=raw_bp.get("rulesets") if isinstance(raw_bp, dict) else None,
                api_error=str(raw_bp.get("api_error")) if isinstance(raw_bp, dict) and raw_bp.get("api_error") else None,
            )
    else:
        branch_audit = audit_branch_protection_state(policy, api_error="live_audit_not_supplied")

    assessment_results: dict[str, dict[str, Any]] = {}
    assessment_dir = root / "docs" / "security" / "deployment-assessments"
    if assessment_dir.is_dir():
        for profile_path in sorted(assessment_dir.glob("*.json")):
            record = json.loads(profile_path.read_text(encoding="utf-8"))
            assessment_results[profile_path.stem] = assess(record)

    summary = evaluate_staging_readiness(
        compose_audit=compose_audit,
        env_audit=env_audit,
        rotation_capabilities=rotation_capabilities,
        backup_restore_audit=backup_restore_audit,
        branch_protection_audit=branch_audit,
        deployment_assessment_results=assessment_results,
    )
    return {
        **summary,
        "details": {
            "compose_audit": compose_audit,
            "env_audit": env_audit,
            "rotation_capabilities": rotation_capabilities,
            "backup_restore_audit": backup_restore_audit,
            "branch_protection_audit": branch_audit,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-restore-report", type=Path)
    parser.add_argument("--branch-protection-audit", type=Path)
    parser.add_argument("--allow-open-human-gates", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    report = run_preflight(
        backup_restore_report=args.backup_restore_report,
        branch_protection_report=args.branch_protection_audit,
    )
    rendered = json.dumps(report, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")

    if not report["automated_technical_ready"]:
        return 1
    if report["open_human_gates"] and not args.allow_open_human_gates:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
