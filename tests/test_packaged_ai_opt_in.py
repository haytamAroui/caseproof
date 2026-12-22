"""Tests for ADR 0046 packaged opt-in AI gating, confidentiality blocks, and corpus map file."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from application.litigation.corpus import CorpusError
from apps.api.log_redaction import redact_log_text
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.packaged_entry import create_packaged_app
from apps.api.signed_live_composition import (
    capped_ai_transport,
    legal_corpus_provider,
    packaged_opt_in_deep_review_ports,
)
from apps.write_authorizer.server import create_write_authorizer_app

PILOT_REF = "abcdefghijklmnopqrst"
PILOT_BUCKET = "caseproof-originals-pilot"
PUB_KEY = "sb_publishable_testing123"
HMAC_SECRET = "h" * 40
WORKER_SECRET = "p" * 40
PROXY_SECRET = "x" * 40
OCR_TOKEN = "o" * 40
WRITE_HMAC = "w" * 40
SERVICE_KEY = "sb_secret_testing_service_key_123456"
REQUESTY_KEY = "rq-test-synthetic-eu-key-123456"


def _base_packaged_env(tmp_path: Path) -> dict[str, str]:
    dist = tmp_path / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><html><body>CaseProof</body></html>", encoding="utf-8")
    return {
        "CASEPROOF_SUPABASE_PROFILE": "pilot",
        "CASEPROOF_SUPABASE_PROJECT_REF": PILOT_REF,
        "CASEPROOF_ORIGINALS_BUCKET": PILOT_BUCKET,
        "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": PUB_KEY,
        "ENFORCE_DOCUMENT_RIGHTS": "true",
        "CASEPROOF_RECEIPT_HMAC_SECRET": HMAC_SECRET,
        "CASEPROOF_PAGE_WORKER_SECRET": WORKER_SECRET,
        "CASEPROOF_PROXY_SHARED_SECRET": PROXY_SECRET,
        "CASEPROOF_OCR_MODE": "isolated-worker",
        "CASEPROOF_OCR_WORKER_URL": "http://ocr-worker:8001",
        "CASEPROOF_OCR_WORKER_TOKEN": OCR_TOKEN,
        "CASEPROOF_WRITE_AUTHORIZER_MODE": "isolated-service",
        "CASEPROOF_WRITE_AUTHORIZER_URL": "http://write-authorizer.internal:8002",
        "CASEPROOF_WRITE_AUTH_HMAC_SECRET": WRITE_HMAC,
        "CASEPROOF_TRUSTED_PROXY_CIDRS": "172.29.10.0/24",
        "CASEPROOF_REQUIRE_HTTPS": "YES",
        "CASEPROOF_LUNA_DEEP_REVIEW": "off",
        "CASEPROOF_WORKSPACE_DIR": str(dist),
    }


def _opt_in_env(tmp_path: Path, *, classification: str = "synthetic_demo") -> dict[str, str]:
    env = _base_packaged_env(tmp_path)
    env.update(
        {
            "CASEPROOF_LUNA_DEEP_REVIEW": "opt-in-pilot-v1",
            "CASEPROOF_AI_DATA_CLASSIFICATION": classification,
            "CASEPROOF_REQUESTY_EU_KEY": REQUESTY_KEY,
            "CASEPROOF_LUNA_LEDGER_FERNET_KEY": Fernet.generate_key().decode("ascii"),
            "CASEPROOF_LUNA_LEDGER_PATH": str(tmp_path / "luna-private" / "ledger.db"),
            "CASEPROOF_AI_MAX_CALLS_TOTAL": "12",
            "CASEPROOF_LUNA_SNAPSHOT_CALL_CAP": "8",
        }
    )
    return env


def test_default_packaged_mode_keeps_ai_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = _base_packaged_env(tmp_path)
    for k in ("CASEPROOF_SUPABASE_PROFILE", "CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"):
        monkeypatch.setenv(k, env[k])
    app = create_packaged_app(env)
    paths = app.openapi()["paths"]
    assert not any("deep-review" in p for p in paths)


@pytest.mark.parametrize("classification", ["", "confidential_client"])
def test_confidential_client_dossiers_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, classification: str
) -> None:
    env = _opt_in_env(tmp_path, classification=classification)
    if classification == "":
        env.pop("CASEPROOF_AI_DATA_CLASSIFICATION", None)
    for k in ("CASEPROOF_SUPABASE_PROFILE", "CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"):
        monkeypatch.setenv(k, env[k])
    with pytest.raises(ValueError, match="Confidential client dossiers are blocked"):
        create_packaged_app(env)


@pytest.mark.parametrize("classification", ["synthetic_demo", "approved_anonymized_pilot"])
def test_opt_in_ai_mounts_deep_review_routes_for_approved_classes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, classification: str
) -> None:
    env = _opt_in_env(tmp_path, classification=classification) | {
        "CASEPROOF_AI_BUDGET_KEY": "",
        "CASEPROOF_AI_MAX_CALLS_TOTAL": "",
        "CASEPROOF_LUNA_SNAPSHOT_CALL_CAP": "",
        "CASEPROOF_LUNA_TIMEOUT_SECONDS": "",
    }
    for k in ("CASEPROOF_SUPABASE_PROFILE", "CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"):
        monkeypatch.setenv(k, env[k])
    app = create_packaged_app(env)
    paths = app.openapi()["paths"]
    assert any("deep-review/consent-policy" in p for p in paths)
    assert any("deep-review/luna-queue" in p for p in paths)
    assert any("deep-review/claims/{queue_item_id}/model-advisory" in p for p in paths)


@pytest.mark.parametrize(
    "override,match",
    [
        ({"CASEPROOF_AI_DATA_CLASSIFICATION": "public"}, "Invalid CASEPROOF_AI_DATA_CLASSIFICATION"),
        ({"CASEPROOF_REQUESTY_EU_KEY": ""}, "CASEPROOF_REQUESTY_EU_KEY"),
        ({"CASEPROOF_REQUESTY_EU_KEY": "sb_secret_wrong_kind_123456"}, "CASEPROOF_REQUESTY_EU_KEY"),
        ({"CASEPROOF_REQUESTY_EU_KEY": HMAC_SECRET}, "must be distinct"),
        ({"CASEPROOF_LUNA_LEDGER_FERNET_KEY": ""}, "CASEPROOF_LUNA_LEDGER_FERNET_KEY"),
        ({"CASEPROOF_LUNA_LEDGER_PATH": "", "CASEPROOF_LUNA_POSTGRES_DSN": ""}, "exactly one"),
        ({"CASEPROOF_LUNA_POSTGRES_DSN": "postgresql://u:p@db/app"}, "exactly one"),
        ({"CASEPROOF_AI_MAX_CALLS_TOTAL": "0"}, "CASEPROOF_AI_MAX_CALLS_TOTAL"),
        ({"CASEPROOF_AI_MAX_CALLS_TOTAL": "201"}, "CASEPROOF_AI_MAX_CALLS_TOTAL"),
        ({"CASEPROOF_LUNA_SNAPSHOT_CALL_CAP": "999"}, "CASEPROOF_LUNA_SNAPSHOT_CALL_CAP"),
        ({"CASEPROOF_AI_BUDGET_KEY": "bad key!"}, "CASEPROOF_AI_BUDGET_KEY"),
    ],
)
def test_opt_in_ai_rejects_invalid_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: dict[str, str], match: str
) -> None:
    env = _opt_in_env(tmp_path) | override
    for k in ("CASEPROOF_SUPABASE_PROFILE", "CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"):
        monkeypatch.setenv(k, env[k])
    with pytest.raises(ValueError, match=match):
        create_packaged_app(env)


def test_opt_in_ai_forbids_development_profile(tmp_path: Path) -> None:
    env = _opt_in_env(tmp_path)
    with pytest.raises(ValueError, match="pilot or disposable-test"):
        packaged_opt_in_deep_review_ports(env, profile="development")


def test_capped_ai_transport_stops_at_limit_without_retries(tmp_path: Path) -> None:
    ledger = ReviewRunLedger(None, Fernet.generate_key())
    calls: list[str] = []

    def fake_post(_key: str, url: str, _payload: dict[str, object]) -> dict[str, object]:
        calls.append(url)
        return {"ok": True}

    send = capped_ai_transport(ledger, fake_post, budget_key="test-cap-v1", max_calls=2)
    assert send("k", "https://router.eu.requesty.ai/v1/chat/completions", {}) == {"ok": True}
    assert send("k", "https://router.eu.requesty.ai/v1/systemone", {}) == {"ok": True}
    with pytest.raises(RuntimeError, match="allowance exhausted"):
        send("k", "https://router.eu.requesty.ai/v1/systemone", {})
    assert len(calls) == 2


def test_legal_corpus_map_file_is_explicit_and_never_default(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    capture = b"Art. 8.5. Regle generale - Hormis les cas."
    (corpus_dir / "capture.txt").write_bytes(capture)
    (corpus_dir / "art.txt").write_bytes(capture)
    (corpus_dir / "corpus-manifest.toml").write_text(
        "\n".join(
            [
                'format = "caseproof-corpus-manifest-v1"',
                "[[publication]]",
                'act = "be-civ"',
                'article = "8.5"',
                'language = "fr"',
                'version = "v1"',
                'source_uri = "urn:synthetic:capture"',
                'acquired_at = "2026-11-23"',
                "consolidated = true",
                'original_file = "capture.txt"',
                'derived_file = "art.txt"',
                f'original_sha256 = "{hashlib.sha256(capture).hexdigest()}"',
                'body_start = "Hormis les cas"',
                'source_artifact_kind = "official_text_capture"',
            ]
        ),
        encoding="utf-8",
    )
    (corpus_dir / "act-aliases.toml").write_text(
        '[act_aliases]\n"C.civ." = "be-civ"\n[chosen_versions]\n"be-civ" = "v1"\n',
        encoding="utf-8",
    )
    map_file = tmp_path / "map.json"
    provider = legal_corpus_provider({"CASEPROOF_LEGAL_CORPUS_MAP_FILE": str(map_file)})
    assert provider("case-unlisted") is None

    map_file.write_text(json.dumps({"case-a": str(corpus_dir)}), encoding="utf-8")
    assert provider("case-unlisted") is None
    assert provider("case-a") is not None

    map_file.write_text("{not-json", encoding="utf-8")
    with pytest.raises(CorpusError):
        provider("case-a")

    with pytest.raises(ValueError, match="choose either"):
        legal_corpus_provider(
            {
                "CASEPROOF_LEGAL_CORPUS_BY_CASE": "{}",
                "CASEPROOF_LEGAL_CORPUS_MAP_FILE": str(map_file),
            }
        )


@pytest.mark.parametrize(
    "var_name,var_value",
    [
        ("CASEPROOF_REQUESTY_EU_KEY", REQUESTY_KEY),
        ("CASEPROOF_LUNA_LEDGER_FERNET_KEY", Fernet.generate_key().decode("ascii")),
        ("CASEPROOF_LUNA_LEDGER_PATH", "/tmp/caseproof-luna/ledger.db"),
        ("CASEPROOF_LUNA_POSTGRES_DSN", "postgresql://u:p@db/app"),
        ("CASEPROOF_AI_DATA_CLASSIFICATION", "synthetic_demo"),
    ],
)
def test_write_authorizer_rejects_ai_configuration(
    monkeypatch: pytest.MonkeyPatch, var_name: str, var_value: str
) -> None:
    env = {
        "CASEPROOF_SUPABASE_PROFILE": "pilot",
        "CASEPROOF_SUPABASE_PROJECT_REF": PILOT_REF,
        "CASEPROOF_ORIGINALS_BUCKET": PILOT_BUCKET,
        "CASEPROOF_SUPABASE_PUBLISHABLE_KEY": PUB_KEY,
        "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY": SERVICE_KEY,
        "CASEPROOF_WRITE_AUTH_HMAC_SECRET": WRITE_HMAC,
        "CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS": "172.29.30.0/24",
        "ENFORCE_DOCUMENT_RIGHTS": "true",
        "CASEPROOF_LUNA_DEEP_REVIEW": "off",
        var_name: var_value,
    }
    for k in ("CASEPROOF_SUPABASE_PROFILE", "CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"):
        monkeypatch.setenv(k, env[k])
    with pytest.raises(ValueError, match=var_name):
        create_write_authorizer_app(env)


def test_log_redaction_scrubs_ai_secrets_and_dsn() -> None:
    sample = (
        f"CASEPROOF_REQUESTY_EU_KEY={REQUESTY_KEY} "
        "CASEPROOF_LUNA_LEDGER_FERNET_KEY=abcDEF123456== "
        "CASEPROOF_LUNA_POSTGRES_DSN=postgresql://user:supersecret@db.internal:5432/app"
    )
    redacted = redact_log_text(sample)
    assert REQUESTY_KEY not in redacted
    assert "abcDEF123456==" not in redacted
    assert "supersecret" not in redacted


def test_legal_reference_decisions_migration_contract() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "supabase"
        / "migrations"
        / "20261222120000_caseproof_legal_reference_decisions.sql"
    )
    assert migration.is_file()
    sql = migration.read_text(encoding="utf-8")
    lower = sql.lower()
    assert "^(ref-[0-9]{4,5}|law-[0-9a-f]{64})$" in sql
    assert "not valid;" in lower
    assert "validate constraint _phase4_reference_decisions_reference_id_check;" in lower
    assert "grant " not in lower
    assert "disable row level security" not in lower
