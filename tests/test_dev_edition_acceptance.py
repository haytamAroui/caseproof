"""Offline preflight for hosted synthetic edition acceptance; these are not hosted run receipts."""

from __future__ import annotations

import json
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from apps.api.dossier_edition_choice import EditionChoice, selected_projection
from apps.api.supabase_config import DEFAULT_DEV_ORIGINALS_BUCKET, DEFAULT_DEV_PROJECT_REF
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from scripts.dev_edition_acceptance import MODE, WORKFLOW, prepare, select_and_sign, settings
from scripts.dev_edition_evidence import marker


def _env():
    return dict(GITHUB_REPOSITORY="haytamAroui/caseproof", GITHUB_REF="refs/heads/main",
                GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_WORKFLOW_REF=WORKFLOW, GITHUB_SHA="a"*40,
                CASEPROOF_PHASE3_LIVE="YES", ENFORCE_DOCUMENT_RIGHTS="true", CASEPROOF_LUNA_DEEP_REVIEW="off",
                CASEPROOF_RECEIPT_HMAC_SECRET="s"*40, CASEPROOF_SUPABASE_PROFILE="development",
                CASEPROOF_DEV_PUBLISHABLE_KEY="fake-publishable", CASEPROOF_DEV_AUTH_ADMIN_KEY="fake-admin",
                CASEPROOF_SUPABASE_PROJECT_REF=DEFAULT_DEV_PROJECT_REF,
                CASEPROOF_ORIGINALS_BUCKET=DEFAULT_DEV_ORIGINALS_BUCKET, CASEPROOF_DEV_EDITION_LANG="fr")


@pytest.mark.parametrize("name,value", [
    ("GITHUB_REF", "refs/heads/feature"), ("GITHUB_REPOSITORY", "other/caseproof"),
    ("GITHUB_WORKFLOW_REF", "other"), ("GITHUB_EVENT_NAME", "push"), (MODE, "en"),
    ("CASEPROOF_SUPABASE_PROFILE", "pilot"), ("CASEPROOF_SUPABASE_PROJECT_REF", "other"),
    ("CASEPROOF_SUPABASE_PROJECT_REF", "a" * 20), ("CASEPROOF_ORIGINALS_BUCKET", "another-valid-bucket"),
    ("CASEPROOF_REQUESTY_EU_KEY", "synthetic"), ("ENFORCE_DOCUMENT_RIGHTS", "false"),
    ("CASEPROOF_REVIEWED_LAW_MATTER_PINS", "external"), ("CASEPROOF_DEV_SCALE_LANG", "fr"),
    ("CASEPROOF_LUNA_DEEP_REVIEW", "on"), ("CASEPROOF_RECEIPT_HMAC_SECRET", "short"),
    ("CASEPROOF_DEV_PUBLISHABLE_KEY", ""), ("CASEPROOF_DEV_AUTH_ADMIN_KEY", ""),
    ("CASEPROOF_DEV_PUBLISHABLE_KEY", "fake-admin"),
])
def test_preflight_refuses_unrelated_targets_and_modes(name, value):
    env = _env()
    assert settings(env) == "fr"
    with pytest.raises(RuntimeError, match="PROTECTED_SYNTHETIC_CONTEXT"):
        settings({**env, name: value})


@pytest.mark.parametrize("name", ["CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"])
def test_missing_explicit_dev_target_is_not_filled_by_process_defaults(name):
    dispatch = _env()
    del dispatch[name]
    with pytest.raises(RuntimeError, match="PROTECTED_SYNTHETIC_CONTEXT"):
        settings(dispatch)


def test_a_pilot_process_cannot_start_even_with_dev_dispatch(monkeypatch):
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "pilot")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROJECT_REF", "b"*20)
    monkeypatch.setenv("CASEPROOF_ORIGINALS_BUCKET", "other-pilot-bucket")
    with pytest.raises(RuntimeError, match="PROTECTED_SYNTHETIC_CONTEXT"):
        settings(_env())


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_operator_fixture_produces_a_real_old_text_selection(tmp_path, lang, monkeypatch):
    from application.litigation.release_completeness import release_completeness
    from scripts import dossier_live_acceptance as live

    case = str(uuid4())
    pins, cfg, old, bundle = prepare(tmp_path, lang, case)
    assert set(json.loads(pins["CASEPROOF_REVIEWED_LAW_MATTER_PINS"])) == {case}
    assert cfg.synthetic_test_dataset and len(bundle) == 4
    raw = bundle[0].content
    regions = {r.part: r.text for r in extract_docx_text_regions(raw, count_paragraphs=True).regions}
    checked = build_dossier_legal_check(regions, cfg)
    assert checked["dataset_scope"] == "synthetic_fixture_not_authority"
    assert len(checked["rows"]) == 1
    offered = checked["rows"][0]
    assert offered["reason"] == "edition_choice_required"
    parent = {"legal_check": checked, "findings": reviewable_legal_findings(checked, regions)}
    child, finding = selected_projection(parent, raw, cfg, EditionChoice(
        request_id=uuid4(), reference_id=offered["reference_id"], catalog_sha256=cfg.edition_catalog.sha256,
        edition_id="book-8-only-2020",
    ))
    assert child["status"] == "PASS" and child["source_sha256"] == old.derived_sha256
    assert "human_review_required" == child["edition_resolution"]["applicability"]
    reviewed = dict(parent, snapshot_hash="a"*64, findings=[finding], coverage={}, human_decisions=[{
        "request_id": str(uuid4()), "reviewer_id": str(uuid4()), "reference_id": finding["reference_id"],
        "decision": "CONFIRMED_QUALIFIED", "rationale": "test", "timestamp": "2026-01-01T10:00:00Z",
    }])
    assert release_completeness(reviewed)["can_release_complete"]
    commands = []
    def observe(token, method, path, body):
        assert method == "POST" and path.endswith("/releases")
        commands.append(body)
        raise LookupError("command captured before any I/O")
    monkeypatch.setattr(live, "json_request", observe)
    with pytest.raises(LookupError):
        live.verify_protected_signed_release("test", {}, "/dossier", reviewed, complete_single_finding=True)
    assert commands[-1]["release_type"] == "complete_review" and not commands[-1]["partial_acknowledged"]
    pending = dict(reviewed, findings=[finding, {"reference_id": "unreviewed"}])
    with pytest.raises(RuntimeError, match="SINGLE_FINDING_SCOPE_MISMATCH"):
        live.verify_protected_signed_release("test", {}, "/dossier", pending, complete_single_finding=True)
    assert len(commands) == 1
    with pytest.raises(LookupError):
        live.verify_protected_signed_release("test", {}, "/dossier", pending)
    assert commands[-1]["release_type"] == "partial_review" and commands[-1]["partial_acknowledged"]


def test_evidence_filter_is_closed_over_known_hashes_and_identifiers():
    row = dict(commit="a"*40, language="fr", parent="a"*64, child="b"*64, original_docx_sha256="b"*64,
               signed_docx_sha256="c"*64, publication_sha256="d"*64, reference="private text",
               request=str(uuid4()), release=str(uuid4()), zero_paid_ai_calls=True)
    def pack(r):
        return "DEV_EDITION_SIGNED_RESULT " + json.dumps(r)
    accepted = marker(pack(row))
    assert accepted and "private text" not in accepted
    assert marker("Bearer mysecret") is None
    assert marker("DEV_EDITION_PHASE CHILD_REVIEW_RECORDED") == "DEV_EDITION_PHASE CHILD_REVIEW_RECORDED"
    assert marker("DEV_EDITION_PHASE secret") is None
    assert marker(pack({**row, "private_key": "do not log"})) is None
    assert marker(pack({**row, "request": "secret"})) is None
    assert marker(pack({**row, "parent": row["child"]})) is None
    assert marker(pack({**row, "zero_paid_ai_calls": False})) is None
    assert marker("ZERO_RESIDUAL_VERIFIED") == "ZERO_RESIDUAL_VERIFIED"


@pytest.mark.parametrize("failure", [
    "EDITION_REVIEWER_SCOPE", "UNAUTHORIZED_PARENT_CHANGE", "CHOICE_RECEIPT", "IDEMPOTENT_REPLAY",
    "HISTORICAL_BINDING", "PARENT_NOT_PRESERVED", "PUBLICATION_READBACK",
])
def test_synthetic_driver_stops_before_review_on_corrupt_or_unscoped_readback(monkeypatch, failure):
    from scripts import dossier_live_acceptance as live

    parent, child, src, receipt = [c * 64 for c in "abcd"]
    ref = "law-" + "0" * 64
    case, brief, owner = [str(uuid4()) for _ in range(3)]
    sessions = {"owner": SimpleNamespace(user_id=owner), **{
        r: SimpleNamespace(access_token=r) for r in ("ungranted", "foreign")}}
    old = SimpleNamespace(derived_sha256=src, key="synthetic-key")
    cfg = SimpleNamespace(edition_catalog=SimpleNamespace(sha256=src), reviewed_provisions=SimpleNamespace(
        by_record={old.key: SimpleNamespace(publication_digests=[receipt])}))
    report = {"case_id": case, "brief_id": brief, "snapshot_hash": parent,
              "legal_check": {"rows": [{"reason": "edition_choice_required", "reference_id": ref}]}}
    pdf = b"%PDF-fake bytes for this driver failure test only"
    choices = []

    def json_call(token, method, path, body=None):
        assert token == "owner"
        if method == "POST":
            # Nothing else (especially review or signing) should be written after a mismatch.
            assert path.endswith("/legal-edition-choices")
            choices.append(body)
            actor = str(uuid4()) if failure == "CHOICE_RECEIPT" else owner
            return {**body, "snapshot_hash": "e"*64 if failure == "IDEMPOTENT_REPLAY" and len(choices) > 1 else child,
                    "actor_id": actor, "parent_snapshot_hash": parent}
        if path.endswith("?snapshot_hash=" + parent):
            return {} if failure == "UNAUTHORIZED_PARENT_CHANGE" else report
        if path.endswith("?snapshot_hash=" + child):
            return {"snapshot_hash": child, "legal_check": {"rows": [{"status": "PASS", "reference_id": ref,
                    "source_sha256": parent if failure == "HISTORICAL_BINDING" else src,
                    "edition_resolution": {"applicability": "human_review_required"},
                    "reviewed_provenance": {"publication_digests": [receipt]}}]}}
        if "/history/" in path:
            return {"mode": "historical_read_only", "report": {} if failure == "PARENT_NOT_PRESERVED" else report}
        assert path.endswith("/metadata")
        return {"original_sha256": sha256(pdf).hexdigest(), "reference_id": ref, "receipt_sha256": receipt,
                "snapshot_hash": child, "byte_length": len(pdf), "physical_page": 1, "printed_page": "T-1"}

    def raw(token, method, path, body=None):
        if method == "POST":
            assert token in ("ungranted", "foreign") and path.endswith("/legal-edition-choices")
            return (200 if failure == "EDITION_REVIEWER_SCOPE" else 404), b""
        assert token == "owner" and path.endswith("/original")
        return 200, pdf + b"mismatch"

    monkeypatch.setattr(live, "json_request", json_call)
    monkeypatch.setattr(live, "request", raw)
    with pytest.raises(RuntimeError, match="DEV_EDITION_" + failure):
        select_and_sign("owner", sessions, "/dossier", report, cfg, old, src)
