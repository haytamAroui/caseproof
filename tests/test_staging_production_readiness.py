"""Tests for PR #293 staging readiness, key-overlap rotation, backup/restore, and branch audit."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from application.security.staging_readiness import (
    MANDATORY_HUMAN_GATES,
    REQUIRED_RESTORE_RELATIONS,
    audit_branch_protection_state,
    audit_compose_stack,
    audit_env_template,
    build_owner_ruleset_payload,
    evaluate_backup_restore_evidence,
    evaluate_staging_readiness,
)
from apps.api.log_redaction import redact_log_text
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.packaged_entry import create_packaged_app
from apps.api.signed_live_composition import packaged_opt_in_deep_review_ports
from apps.api.supabase_config import (
    DEFAULT_DEV_ORIGINALS_BUCKET,
    DEFAULT_DEV_PROJECT_REF,
    development_target,
    resolve_target,
)
from apps.ocr_worker.server import TOKEN_HEADER, create_ocr_worker_app
from scripts import audit_branch_protection, staging_readiness_preflight, verify_staging_backup_restore

ROOT = Path(__file__).resolve().parents[1]
STAGING_REF = "stgtestprojectref123"
STAGING_BUCKET = "caseproof-originals-staging"
PUB_KEY = "sb_publishable_stagingtest123"
HMAC_V1 = "caseproof-test-receipt-hmac-v1-secret-0001"
HMAC_V2 = "caseproof-test-receipt-hmac-v2-secret-0002"
WORKER_SECRET = "caseproof-test-page-worker-secret-0001"
PROXY_V1 = "caseproof-test-proxy-shared-v1-secret-0001"
PROXY_V2 = "caseproof-test-proxy-shared-v2-secret-0002"
OCR_V1 = "caseproof-test-ocr-worker-v1-token-0001"
OCR_V2 = "caseproof-test-ocr-worker-v2-token-0002"
WRITE_HMAC = "caseproof-test-write-auth-hmac-secret-0001"
REQUESTY_KEY = "rq-staging-synthetic-key-123456"
CASE_A = "11111111-1111-4111-8111-111111111111"


def _staging_env(tmp_path: Path) -> dict[str, str]:
    dist = tmp_path / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><html><body>CaseProof</body></html>", encoding="utf-8")
    return {
        "CASEPROOF_SUPABASE_PROFILE": "staging",
        "CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF": "YES",
        "CASEPROOF_SUPABASE_PROJECT_REF": STAGING_REF,
        "CASEPROOF_ORIGINALS_BUCKET": STAGING_BUCKET,
        "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": PUB_KEY,
        "ENFORCE_DOCUMENT_RIGHTS": "true",
        "CASEPROOF_RECEIPT_HMAC_SECRET": HMAC_V2,
        "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS": HMAC_V1,
        "CASEPROOF_PAGE_WORKER_SECRET": WORKER_SECRET,
        "CASEPROOF_PROXY_SHARED_SECRET": PROXY_V2,
        "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS": PROXY_V1,
        "CASEPROOF_TRUSTED_PROXY_CIDRS": "172.29.10.0/24",
        "CASEPROOF_REQUIRE_HTTPS": "YES",
        "CASEPROOF_OCR_MODE": "isolated-worker",
        "CASEPROOF_OCR_WORKER_URL": "http://ocr-worker:8001",
        "CASEPROOF_OCR_WORKER_TOKEN": OCR_V2,
        "CASEPROOF_WRITE_AUTHORIZER_MODE": "isolated-service",
        "CASEPROOF_WRITE_AUTHORIZER_URL": "http://write-authorizer.internal:8002",
        "CASEPROOF_WRITE_AUTH_HMAC_SECRET": WRITE_HMAC,
        "CASEPROOF_LUNA_DEEP_REVIEW": "off",
        "CASEPROOF_WORKSPACE_DIR": str(dist),
    }


def test_staging_profile_requires_explicit_non_dev_target(monkeypatch: pytest.MonkeyPatch) -> None:
    target = resolve_target(
        {
            "CASEPROOF_SUPABASE_PROFILE": "staging",
            "CASEPROOF_SUPABASE_PROJECT_REF": STAGING_REF,
            "CASEPROOF_ORIGINALS_BUCKET": STAGING_BUCKET,
        }
    )
    assert target.profile == "staging"
    assert target.project_ref == STAGING_REF

    with pytest.raises(ValueError, match="Development settings"):
        resolve_target(
            {
                "CASEPROOF_SUPABASE_PROFILE": "staging",
                "CASEPROOF_SUPABASE_PROJECT_REF": DEFAULT_DEV_PROJECT_REF,
                "CASEPROOF_ORIGINALS_BUCKET": STAGING_BUCKET,
            }
        )
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "staging")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROJECT_REF", STAGING_REF)
    monkeypatch.setenv("CASEPROOF_ORIGINALS_BUCKET", STAGING_BUCKET)
    with pytest.raises(ValueError, match="Development-only"):
        development_target()


def test_staging_opt_in_ai_enforces_synthetic_only_and_postgres_ledger(tmp_path: Path) -> None:
    base = {
        "CASEPROOF_LUNA_DEEP_REVIEW": "opt-in-pilot-v1",
        "CASEPROOF_AI_DATA_CLASSIFICATION": "synthetic_demo",
        "CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE": json.dumps({CASE_A: "synthetic_demo"}),
        "CASEPROOF_REQUESTY_EU_KEY": REQUESTY_KEY,
        "CASEPROOF_LUNA_LEDGER_FERNET_KEY": Fernet.generate_key().decode("ascii"),
        "CASEPROOF_LUNA_LEDGER_PATH": str(tmp_path / "ledger.db"),
    }
    with pytest.raises(ValueError, match="shared PostgreSQL ledger"):
        packaged_opt_in_deep_review_ports(base, profile="staging")

    with pytest.raises(ValueError, match="restricted to synthetic_demo"):
        packaged_opt_in_deep_review_ports(
            base | {"CASEPROOF_AI_DATA_CLASSIFICATION": "approved_anonymized_pilot"},
            profile="staging",
        )

    with pytest.raises(ValueError, match="Confidential client dossiers are blocked"):
        packaged_opt_in_deep_review_ports(
            base | {"CASEPROOF_AI_DATA_CLASSIFICATION": "confidential_client"},
            profile="staging",
        )


def test_proxy_secret_overlap_rotation_and_retired_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _staging_env(tmp_path)
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "staging")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROJECT_REF", STAGING_REF)
    monkeypatch.setenv("CASEPROOF_ORIGINALS_BUCKET", STAGING_BUCKET)
    app = create_packaged_app(env)
    client = TestClient(app, client=("172.29.10.5", 50000), base_url="http://caseproof.internal")

    for secret in (PROXY_V2, PROXY_V1):
        resp = client.get(
            "/workspace",
            headers={"x-caseproof-proxy-secret": secret, "x-forwarded-proto": "https"},
        )
        assert resp.status_code == 200

    retired = client.get(
        "/workspace",
        headers={
            "x-caseproof-proxy-secret": "caseproof-test-proxy-retired-secret-0000",
            "x-forwarded-proto": "https",
        },
    )
    assert retired.status_code == 403
    assert retired.json() == {"error": "proxy_auth_required"}

    with pytest.raises(ValueError, match="CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS"):
        create_packaged_app(env | {"CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS": "short"})
    with pytest.raises(ValueError, match="must be distinct"):
        create_packaged_app(env | {"CASEPROOF_WRITE_AUTH_HMAC_SECRET": PROXY_V1})


def test_ocr_worker_token_overlap_rotation_and_validation() -> None:
    app = create_ocr_worker_app(
        token=OCR_V2,
        previous_tokens=(OCR_V1,),
        egress_check=lambda: None,
    )
    client = TestClient(app)

    # Empty JSON body triggers 422 after auth succeeds; unauthorized returns 403.
    for valid_tok in (OCR_V2, OCR_V1):
        assert client.post("/v1/ocr/recognize", json={}, headers={TOKEN_HEADER: valid_tok}).status_code == 422
    assert client.post("/v1/ocr/recognize", json={}, headers={TOKEN_HEADER: "retired" * 6}).status_code == 403

    with pytest.raises(ValueError, match="CASEPROOF_OCR_WORKER_TOKEN"):
        create_ocr_worker_app(token=OCR_V2, previous_tokens=("sb_secret_invalid",), egress_check=lambda: None)


def test_luna_fernet_rotation_preserves_spend_and_rolls_back_on_error(tmp_path: Path) -> None:
    old_key = Fernet.generate_key()
    new_key = Fernet.generate_key()
    wrong_key = Fernet.generate_key()
    db_dir = tmp_path / "private"
    db_dir.mkdir(mode=0o700)
    db_path = db_dir / "ledger.db"

    ledger = ReviewRunLedger(db_path, old_key)
    assert ledger.inspect("run-1", "owner-1", "v1", start=True)[0] == "leader"
    ledger.finish("run-1", {"quote": "synthetic-quote"})
    budget = ledger.budget("staging-cap", 5, {})
    assert budget.reserve("attempt") is True
    assert budget.reserve("attempt") is True

    with pytest.raises(ValueError, match="differ from old_key"):
        ledger.rotate_encryption_key(old_key, old_key)
    with pytest.raises(ValueError, match="does not match ledger_identity"):
        ledger.rotate_encryption_key(wrong_key, new_key)
    with pytest.raises(ValueError, match="only valid for PostgreSQL"):
        ledger.rotate_encryption_key(old_key, new_key, postgres_maintenance_dsn="postgresql://u:p@127.0.0.1/db")

    counts = ledger.rotate_encryption_key(old_key, new_key)
    assert counts == {
        "reencrypted_runs": 1,
        "preserved_spend_rows": 1,
        "preserved_spend_total": 2,
    }
    with pytest.raises(ValueError, match="private journal key does not match"):
        ReviewRunLedger(db_path, old_key)

    reopened = ReviewRunLedger(db_path, new_key)
    assert reopened.inspect("run-1", "owner-1", "v1") == ("done", {"quote": "synthetic-quote"})
    assert reopened.budget("staging-cap", 5, {}).snapshot()["used"] == 2

    # Corrupt a run envelope and confirm atomic rollback leaves key_id and valid rows untouched.
    corrupt_key = Fernet.generate_key()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO review_run VALUES (?,?,?,?,?,?)",
            ("corrupt", "v1", "owner-1", 1, "done", Fernet(new_key).encrypt(b'{"binding":"bad","result":{}}')),
        )
        conn.commit()
    with pytest.raises(ValueError, match="does not match run"):
        reopened.rotate_encryption_key(new_key, corrupt_key)
    still_valid = ReviewRunLedger(db_path, new_key)
    assert still_valid.inspect("run-1", "owner-1", "v1") == ("done", {"quote": "synthetic-quote"})


def test_log_redaction_covers_rotation_secrets() -> None:
    sample = (
        "CASEPROOF_RECEIPT_HMAC_SECRET=rec_sec_111 "
        "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS=rec_prev_222 "
        "CASEPROOF_PROXY_SHARED_SECRET=prx_sec_333 "
        "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS=prx_prev_444 "
        "CASEPROOF_OCR_WORKER_TOKEN=ocr_tok_555 "
        "CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS=ocr_prev_666 "
        "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS=wa_prev_777 "
        "CASEPROOF_PAGE_WORKER_SECRET=pw_sec_888"
    )
    scrubbed = redact_log_text(sample)
    for secret in (
        "rec_sec_111",
        "rec_prev_222",
        "prx_sec_333",
        "prx_prev_444",
        "ocr_tok_555",
        "ocr_prev_666",
        "wa_prev_777",
        "pw_sec_888",
    ):
        assert secret not in scrubbed


@pytest.mark.parametrize("name", [
    "CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS", "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS",
    "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS", "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS",
])
@pytest.mark.parametrize("fmt", [
    "{name}=alpha-prev,beta-prev,gamma-prev",
    "{name}=alpha-prev, beta-prev, gamma-prev",
    '"{name}": ["alpha-prev", "beta-prev", "gamma-prev"]',
    "{name}='alpha-prev,beta-prev,gamma-prev'",
])
def test_every_rotation_list_member_is_redacted(name: str, fmt: str) -> None:
    result = redact_log_text("operation=rotate " + fmt.format(name=name))
    assert "operation=rotate" in result and "[redacted]" in result
    assert all(value not in result for value in ("alpha-prev", "beta-prev", "gamma-prev"))


def test_compose_stack_audit_passes_repo_and_catches_hardening_regressions() -> None:
    prod_yaml = (ROOT / "docker" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    staging_yaml = (ROOT / "docker" / "docker-compose.staging.yml").read_text(encoding="utf-8")
    nginx_tpl = (ROOT / "docker" / "nginx" / "caseproof.conf.template").read_text(encoding="utf-8")

    ok = audit_compose_stack(prod_yaml, staging_yaml, nginx_tpl)
    assert ok["passed"] is True, ok["issues"]

    assert not audit_compose_stack(
        prod_yaml.replace(
            "CASEPROOF_OCR_MODE: isolated-worker",
            "CASEPROOF_OCR_MODE: isolated-worker\n      SUPABASE_SERVICE_ROLE_KEY: leaked",
        ),
        staging_yaml,
        nginx_tpl,
    )["passed"]
    assert not audit_compose_stack(
        prod_yaml.replace("- ocr-internal", "- ocr-internal\n      - supabase-egress", 1),
        staging_yaml,
        nginx_tpl,
    )["passed"]
    assert not audit_compose_stack(
        prod_yaml + "\n# /var/run/docker.sock\n",
        staging_yaml,
        nginx_tpl,
    )["passed"]
    assert not audit_compose_stack(
        prod_yaml.replace("read_only: true", "read_only: false", 1),
        staging_yaml,
        nginx_tpl,
    )["passed"]
    assert not audit_compose_stack(
        prod_yaml,
        staging_yaml.replace("CASEPROOF_AI_DATA_CLASSIFICATION: synthetic_demo", "CASEPROOF_AI_DATA_CLASSIFICATION: confidential_client"),
        nginx_tpl,
    )["passed"]
    assert not audit_compose_stack(
        prod_yaml,
        staging_yaml.replace('CASEPROOF_LUNA_LEDGER_PATH: ""', 'CASEPROOF_LUNA_LEDGER_PATH: /tmp/ledger.db'),
        nginx_tpl,
    )["passed"]
    assert not audit_compose_stack(
        prod_yaml,
        staging_yaml,
        nginx_tpl.replace("client_max_body_size 52m;", "client_max_body_size 18m;"),
    )["passed"]


def test_env_template_audit_passes_repo_and_rejects_secret_leaks() -> None:
    env_tpl = (ROOT / "docker" / ".env.staging.example").read_text(encoding="utf-8")
    ok = audit_env_template(
        env_tpl,
        forbidden_project_refs=(DEFAULT_DEV_PROJECT_REF,),
        forbidden_buckets=(DEFAULT_DEV_ORIGINALS_BUCKET,),
    )
    assert ok["passed"] is True, ok["issues"]

    for bad_line in (
        "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY=sb_secret_realkeymaterial99",
        "CASEPROOF_REQUESTY_EU_KEY=rq-realproviderkey123456",
        f"CASEPROOF_SUPABASE_PROJECT_REF={DEFAULT_DEV_PROJECT_REF}",
        "CASEPROOF_LUNA_POSTGRES_DSN=postgresql://user:superrealpassword@db.example:5432/postgres?sslmode=verify-full",
        "CASEPROOF_LUNA_DEEP_REVIEW=opt-in-pilot-v1",
        "CASEPROOF_AI_DATA_CLASSIFICATION=approved_anonymized_pilot",
    ):
        key = bad_line.split("=", 1)[0]
        mutated = "\n".join(
            bad_line if line.startswith(key + "=") else line for line in env_tpl.splitlines()
        )
        assert not audit_env_template(
            mutated,
            forbidden_project_refs=(DEFAULT_DEV_PROJECT_REF,),
            forbidden_buckets=(DEFAULT_DEV_ORIGINALS_BUCKET,),
        )["passed"], f"Expected failure for {bad_line}"


def test_backup_restore_offline_drill_and_negative_checks() -> None:
    report = verify_staging_backup_restore.run_offline_drill()
    assert report["assessment"]["passed"] is True
    assert report["assessment"]["real_provider_backup_tested"] is False
    assert set(report["relation_counts"]) == {"spend", "review_run", "ledger_identity"}
    assert report["relation_counts"]["review_run"] == {"before": 2, "after": 2}
    assert report["old_fernet_key_rejected"] is True
    assert report["manifest_receipt_verified"] is True

    valid_pg: dict[str, Any] = {
        "mode": "disposable_postgres",
        "relation_counts": {rel: {"before": 2, "after": 2} for rel in REQUIRED_RESTORE_RELATIONS},
        "spend_totals_preserved": True,
        "erasure_replay_verified": True,
        "stale_resurrected_before_replay": True,
        "stale_removed_after_replay": True,
        "surviving_preserved": True,
        "manifest_receipt_verified": True,
        "forced_rls_verified": True,
        "private_grants_clean": True,
        "luna_schema_isolated": True,
    }
    assert evaluate_backup_restore_evidence(valid_pg)["passed"] is True
    assert evaluate_backup_restore_evidence(valid_pg)["real_provider_backup_tested"] is False
    assert not evaluate_backup_restore_evidence(valid_pg | {"spend_totals_preserved": False})["passed"]
    assert not evaluate_backup_restore_evidence(valid_pg | {"forced_rls_verified": False})["passed"]
    assert not evaluate_backup_restore_evidence(valid_pg | {"erasure_replay_verified": False})["passed"]
    assert not evaluate_backup_restore_evidence(valid_pg | {"manifest_receipt_verified": False})["passed"]

    staging_with_id = evaluate_backup_restore_evidence(
        valid_pg | {"mode": "staging_supabase", "provider_backup_id": "bkp-20261223-01"}
    )
    assert staging_with_id["passed"] is True
    assert staging_with_id["real_provider_backup_tested"] is True


def test_restored_receipt_comes_from_backup_and_matches_original() -> None:
    from apps.api.dossier_journey import DossierStore
    from scripts.p6_disposable_restore import _check_restored_receipt

    store = DossierStore("sb_publishable_" + "a" * 40, hmac_secret=HMAC_V1)
    original = {"release_id": "original", "snapshot_hash": "1" * 64}
    other = {"release_id": "different", "snapshot_hash": "2" * 64}
    assert _check_restored_receipt(store, original, (original, store.receipt(original)))
    assert not _check_restored_receipt(store, original, None)
    assert not _check_restored_receipt(store, original, (other, store.receipt(other)))
    assert not _check_restored_receipt(store, original, (original, store.receipt(other)))


def test_disposable_wrapper_cannot_manufacture_missing_measurements(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import p6_disposable_restore

    for key in ("CASEPROOF_DISPOSABLE_DB", "CASEPROOF_P6_RESTORE_DISPOSABLE"):
        monkeypatch.setenv(key, "YES")
    monkeypatch.setenv("CI", "true")
    counts = {"caseproof_luna.spend": {"before": 3, "after": 3}}
    monkeypatch.setattr(p6_disposable_restore, "main", lambda: {"relation_counts": counts})
    report = verify_staging_backup_restore.run_disposable_postgres_drill()
    assert report["relation_counts"] == counts
    assert "manifest_receipt_continuity_failed" in report["assessment"]["issues"]
    assert report["assessment"]["passed"] is False


@pytest.mark.parametrize("includes,excludes,passed", [
    (["~DEFAULT_BRANCH"], ["refs/heads/main"], False),
    (["~DEFAULT_BRANCH"], [], True),
    (["~ALL"], ["~DEFAULT_BRANCH"], False),
    (["refs/heads/main"], ["refs/heads/m*"], False),
    (["refs/heads/main"], ["refs/heads/**/main"], False),
    (["refs/heads/main"], ["~ALL"], False),
    (["~ALL"], ["refs/heads/feature/*"], True),
    (["refs/heads/main"], None, False),
])
def test_ruleset_exclusions_take_precedence(includes: list[str], excludes: list[str] | None, passed: bool) -> None:
    policy = json.loads((ROOT / "docs/security/branch_protection_policy.v1.json").read_text())
    payload = build_owner_ruleset_payload(policy)
    payload["conditions"]["ref_name"] = {"include": includes, "exclude": excludes}
    assert audit_branch_protection_state(policy, rulesets_payload=[payload], default_branch="main")["passed"] is passed


def test_branch_protection_policy_audit_and_ruleset_payload(tmp_path: Path) -> None:
    policy_path = ROOT / "docs" / "security" / "branch_protection_policy.v1.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    payload = build_owner_ruleset_payload(policy)
    assert audit_branch_protection_state(policy, rulesets_payload=[payload])["passed"] is True

    # Fail closed on API error or missing payload.
    assert not audit_branch_protection_state(policy, api_error="403 Forbidden")["passed"]
    assert not audit_branch_protection_state(policy)["passed"]

    # Ruleset with bypass actors must fail.
    with_bypass = payload | {"bypass_actors": [{"actor_id": 1, "actor_type": "RepositoryRole"}]}
    assert not audit_branch_protection_state(policy, rulesets_payload=[with_bypass])["passed"]

    # Classic protection passes when strict and complete; fails when force-push allowed or check missing.
    classic_ok = {
        "required_status_checks": {
            "strict": True,
            "contexts": list(policy["required_status_checks"]),
        },
        "required_pull_request_reviews": {
            "required_approving_review_count": 1,
            "dismiss_stale_reviews": True,
        },
        "enforce_admins": {"enabled": True},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
        "required_conversation_resolution": {"enabled": True},
    }
    assert audit_branch_protection_state(policy, protection_payload=classic_ok)["passed"] is True
    assert not audit_branch_protection_state(
        policy, protection_payload=classic_ok | {"allow_force_pushes": {"enabled": True}}
    )["passed"]
    assert not audit_branch_protection_state(
        policy,
        protection_payload=classic_ok
        | {"required_status_checks": {"strict": True, "contexts": ["architecture"]}},
    )["passed"]

    out_file = tmp_path / "ruleset.json"
    assert audit_branch_protection.main(["--emit-ruleset-payload", "--output", str(out_file)]) == 0
    assert json.loads(out_file.read_text(encoding="utf-8"))["target"] == "branch"


def test_staging_readiness_preflight_keeps_human_gates_fail_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Default mode must fail closed because mandatory human/owner gates remain open.
    exit_default = staging_readiness_preflight.main([])
    report_default = json.loads(capsys.readouterr().out)
    assert exit_default == 1
    assert report_default["automated_technical_ready"] is True
    assert report_default["production_client_data_authorized"] is False
    assert report_default["sec_01_16_fully_approved"] is False
    assert set(report_default["open_human_gates"]) == set(MANDATORY_HUMAN_GATES)

    # With --allow-open-human-gates, exit 0 reflects technical readiness ONLY.
    out = tmp_path / "readiness.json"
    exit_tech = staging_readiness_preflight.main(["--allow-open-human-gates", "--output", str(out)])
    report_tech = json.loads(capsys.readouterr().out)
    assert exit_tech == 0
    assert report_tech["production_client_data_authorized"] is False
    assert report_tech["sec_01_16_fully_approved"] is False
    assert out.is_file()

    # Even if every external gate is attested, automated evaluation NEVER authorizes client data.
    even_attested = evaluate_staging_readiness(
        compose_audit={"passed": True},
        env_audit={"passed": True},
        rotation_capabilities={"a": True},
        backup_restore_audit={"passed": True, "real_provider_backup_tested": True},
        branch_protection_audit={"passed": True},
        deployment_assessment_results={},
        human_gate_attestations={g: True for g in MANDATORY_HUMAN_GATES},
    )
    assert even_attested["open_human_gates"] == []
    assert even_attested["production_client_data_authorized"] is False
    assert even_attested["sec_01_16_fully_approved"] is False
    assert even_attested["automated_preflight_cannot_authorize_client_data"] is True
