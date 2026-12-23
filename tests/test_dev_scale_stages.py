"""Offline tests for isolated, protected stages; no Supabase/Requesty or client data."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from scripts import dev_scale_live as live
from scripts.dev_scale_evidence import emit
from tests.fixtures.factory import SyntheticSource

COMMIT = "e" * 40


def protected_env(stage="full", lang="fr"):
    return {
        "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REPOSITORY": "haytamAroui/caseproof",
        "GITHUB_WORKFLOW_REF": "haytamAroui/caseproof/.github/workflows/dev-scale.yml@refs/heads/main",
        "GITHUB_SHA": COMMIT, "CASEPROOF_DEV_SCALE_LANG": lang, "CASEPROOF_DEV_SCALE_STAGE": stage,
        "CASEPROOF_DEV_SCALE_SIZE": "limit", "CASEPROOF_SUPABASE_PROFILE": "development",
        "CASEPROOF_SUPABASE_PROJECT_REF": "ldwmocpxwskvhoojndrd",
        "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-dev", "ENFORCE_DOCUMENT_RIGHTS": "true",
        "CASEPROOF_PHASE3_LIVE": "YES", "CASEPROOF_RECEIPT_HMAC_SECRET": "offline-test-only"*3,
        "CASEPROOF_DEV_AUTH_ADMIN_KEY": "synthetic-admin-not-a-key", "CASEPROOF_DEV_PUBLISHABLE_KEY": "sb_publishable_fake",
    }


@pytest.mark.parametrize("stage", ["full", "preserve", "geometry"])
def test_dispatch_stage_guard_and_default(stage):
    good = protected_env(stage)
    assert live.settings(good) == ("fr", "limit")
    assert live.selected_stage(good) == stage
    without_stage = {k: v for k, v in good.items() if k != "CASEPROOF_DEV_SCALE_STAGE"}
    assert live.selected_stage(without_stage) == "full"
    with pytest.raises(RuntimeError, match="DEV_SCALE_STAGE_INVALID"):
        live.settings(good | {"CASEPROOF_DEV_SCALE_STAGE": "arbitrary"})
    if stage != "full":
        for override in [{"CASEPROOF_DEV_SCALE_SIZE": "representative"}, {"GITHUB_SHA": "SECRET"}]:
            with pytest.raises(RuntimeError, match="DEV_SCALE_STAGE_INVALID"):
                live.settings(good | override)


@pytest.mark.parametrize("stage,pages", [("preserve", 0), ("geometry", 1000)])
@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_evidence_requires_exact_stage_language_counts_and_cleanup(stage, pages, lang, capsys):
    opts = dict(stage=stage, lang=lang, scale="limit", commit=COMMIT)
    marker = f"DEV_SCALE_STAGE_VERIFIED {stage} {lang} limit {COMMIT} 52 {pages}"
    storage, zero = "M05_STORAGE_EMPTY_VERIFIED", "ZERO_RESIDUAL_VERIFIED"
    milestones = ["DEV_SCALE_INTAKE_COMPLETE", "DEV_SCALE_STEP READBACK PROGRESS 52/52 0"]
    if stage == "geometry":
        milestones += ["DEV_SCALE_STAGE INTAKE_OCR_INGESTED", "DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED",
                       "DEV_SCALE_OCR_CHECKED"]
    assert emit([*milestones, marker, storage, zero], **opts) == 0
    assert capsys.readouterr().out.splitlines() == [*milestones, marker, storage, zero]
    assert emit([marker, storage, zero], **opts) == 1
    assert emit([*milestones[1:], marker, storage, zero], **opts) == 1
    assert emit([*reversed(milestones), marker, storage, zero], **opts) == 1
    for bad in ([storage, zero], [marker, zero], [marker, storage], [zero, storage, marker],
                [marker, marker, storage, zero], [marker.replace(" 52 ", " 49 "), storage, zero],
                [marker, "DEV_SCALE_ERROR UNEXPECTED", storage, zero],
                [marker, "DOSSIER_COMPLETE_SIGNED_JOURNEY_AND_TEARDOWN_PASSED", storage, zero],
                [marker, "DOSSIER_CORRECTED_FINAL_SIGNED_DOCX_RELEASE_AND_HASH_VERIFIED", storage, zero],
                [marker.replace(f" {lang} ", " bad "), storage, zero],
                [marker.replace(f" {pages}", " 999"), storage, zero],
                [marker.replace(COMMIT, "SECRET"), storage, zero]):
        assert emit([*milestones, *bad], **opts) == 1
        assert "SECRET" not in capsys.readouterr().out
    if stage == "preserve":
        assert emit([*milestones, "DEV_SCALE_OCR_CHECKED", marker, storage, zero], **opts) == 1
    assert emit([marker, storage, zero]) == 1  # Full cannot pass a partial-stage marker.


@pytest.fixture
def synthetic():
    case = str(uuid4())
    bundle = [SyntheticSource("draft.docx", "draft", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"draft"),
              SyntheticSource("inventory.txt", "inventory", "text/plain", b"inventory")]
    bundle += [SyntheticSource(f"f-{i}.pdf", "exhibit", "application/pdf", str(i).encode()) for i in range(50)]
    rows = [dict(src.metadata(), document_id=str(uuid4()), version_id=str(uuid4())) for src in bundle]
    return case, bundle, rows


@pytest.mark.parametrize("fault", [None, "short", "duplicate", "context-incomplete", "context-changed", "context-changed-after",
                                   "wrong-bytes", "rights-revoked", "wrong-policy", "wrong-rights-scope", "post-fence"])
def test_preserve_stage_independently_reads_all_signed_bytes_and_rights(monkeypatch, synthetic, fault, capsys):
    case, bundle, rows = synthetic
    current = [r | {"readback": "verified"} for r in rows]
    if fault == "short":
        rows.pop()
        bundle.pop()
        current.pop()
    elif fault == "duplicate":
        rows[-1]["version_id"] = rows[0]["version_id"]
    elif fault == "context-changed":
        current[-1]["sha256"] = "0"*64
    calls = Counter()
    by_vid = {r["version_id"]: src.content for r, src in zip(rows, bundle, strict=True)}
    wrong = rows[-1]["version_id"]
    policy = dict(policy_status="present", policy_version=1, process=True, export=True,
                  authorization_reference_present=True, useAcrossMatters=False)

    def json_call(token, method, path):
        assert token == "synthetic-owner-jwt" and method == "GET"
        if path == f"/dev/live/matters/{case}/manifest":
            calls["manifest"] += 1
            if fault == "context-changed-after" and calls["manifest"] == 2:
                return {"case_id": case, "sources": [*current[:-1], current[-1] | {"sha256": "0"*64}]}
            return {"case_id": case, "sources": current[:-1] if fault == "context-incomplete" else current}
        _, _, _, actual_case, _, document, _, vid, _ = path.split("/")
        assert actual_case == case and vid in by_vid
        calls[("rights", vid)] += 1
        effective = policy.copy()
        if vid == wrong:
            if fault == "rights-revoked":
                effective["process"] = False
            if fault == "wrong-policy":
                effective["policy_version"] = 2
            if fault == "wrong-rights-scope":
                document = str(uuid4())
        return dict(schema="caseproof-source-rights-v1", case_id=case, document_id=document,
                    version_id=vid, recorded=policy, effective=effective, effective_block_reason=None)

    class Library:
        def __init__(self, storage):
            assert storage.publishable_key == "sb_publishable_fake"

        @contextmanager
        def authorized_bundle(self, *, bearer, case_id, sources):
            assert bearer == "synthetic-owner-jwt" and case_id == case and sources == rows
            calls["pre"] += 1

            def read(row):
                vid = row["version_id"]
                calls[("bytes", vid)] += 1
                return b"tampered" if fault == "wrong-bytes" and vid == wrong else by_vid[vid]

            yield read
            calls["post"] += 1
            if fault == "post-fence":
                raise RuntimeError("scope changed")

    monkeypatch.setattr(live, "json_request", json_call)
    monkeypatch.setattr(live, "SignedSourceLibrary", Library)
    progress = live.IntakeProgress(52)
    if fault:
        with pytest.raises(RuntimeError):
            live.verify_preserved_stage("synthetic-owner-jwt", "sb_publishable_fake", case, rows, bundle, progress)
        assert "DEV_SCALE_STAGE_VERIFIED" not in capsys.readouterr().out
        return
    live.verify_preserved_stage("synthetic-owner-jwt", "sb_publishable_fake", case, rows, bundle, progress)
    assert calls["pre"] == calls["post"] == 1 and calls["manifest"] == 2
    assert all(calls[("bytes", r["version_id"])] == calls[("rights", r["version_id"])] == 1 for r in rows)
    assert progress.count == 52


@pytest.mark.parametrize("stage,fault", [("preserve", None), ("preserve", "preserve"), ("geometry", None),
                                         ("geometry", "coverage"), ("geometry", "confirmation"), ("full", None)])
def test_stage_driver_stops_only_at_requested_verified_gate(monkeypatch, synthetic, stage, fault, capsys):
    case, bundle, rows = synthetic
    for k, v in protected_env(stage).items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CASEPROOF_REQUESTY_EU_KEY", raising=False)
    monkeypatch.setenv("CASEPROOF_P3_RUN_ID", str(uuid4()))
    monkeypatch.setenv("CASEPROOF_P3_ORG_ID", str(uuid4()))
    for role in ("OWNER", "UNGRANTED", "FOREIGN"):
        monkeypatch.setenv(f"CASEPROOF_P3_{role}_EMAIL", "test@example.invalid")
        monkeypatch.setenv(f"CASEPROOF_P3_{role}_PASSWORD", "synthetic")
    fixture = object()
    monkeypatch.setattr(live, "make_bundle", lambda *_: (fixture, bundle))
    monkeypatch.setattr(live, "SupabasePasswordSignin", lambda *_: SimpleNamespace(
        sign_in=lambda _: SimpleNamespace(user_id=str(uuid4()), access_token="synthetic-owner-jwt")))
    browser = Mock()
    monkeypatch.setattr(live, "WorkspaceBrowserAcceptance", lambda *_: browser)
    monkeypatch.setattr(live, "_browser_intake", lambda *_: (case, rows))
    monkeypatch.setattr(live, "start_acceptance_server", lambda **_: ("proc", "trace"))
    stop = Mock()
    monkeypatch.setattr(live, "stop_acceptance_server", stop)
    preserved = Mock(side_effect=RuntimeError("test failure") if fault == "preserve" else None)
    monkeypatch.setattr(live, "verify_preserved_stage", preserved)
    request_id = str(uuid4())
    monkeypatch.setattr(live, "confirmation", lambda *_, **kw: {"request_id": request_id})
    monkeypatch.setattr(live, "complete_bindings", lambda body, *_: body)
    report = {
        "case_id": case, "brief_id": rows[0]["version_id"],
        "confirmation_id": request_id if fault != "confirmation" else str(uuid4()),
        "sources": [r | {"page_count": 20} if r["role"] == "exhibit" else r for r in rows],
        "findings": [{"technical_check": "checked", "version_id": r["version_id"], "pdf_page": 20,
                      "ocr_uncertainty": "requires_human_confirmation", "ocr_crop": {"present": True}} for r in rows[2:]],
        "coverage": {"fully_checked": False, "processing_progress": {
            "coverage_complete": False, "total_dossier_pages": 999 if fault == "coverage" else 1000}},
        "bundle_signature": "synthetic",
    }
    transport = Mock(return_value=report)
    monkeypatch.setattr(live, "json_request", transport)
    correction = Mock()
    monkeypatch.setattr(live, "correction_acceptance", correction)
    if fault:
        with pytest.raises(RuntimeError, match="DEV_SCALE_FAILED"):
            live.main()
    else:
        live.main()
    browser.close.assert_called_once()
    stop.assert_called_once_with("proc", "trace")
    assert preserved.call_count == int(stage != "full")
    assert transport.call_count == (0 if stage == "preserve" else 4)
    assert correction.call_count == int(stage == "full")
    output = capsys.readouterr().out
    assert ("DEV_SCALE_STAGE_VERIFIED" in output) == (stage != "full" and not fault)


@pytest.mark.parametrize("failed,clean", [(False, True), (True, True), (False, False)])
def test_wrapper_always_tears_down_and_never_claims_full_export(monkeypatch, tmp_path, capsys, failed, clean):
    from scripts import dossier_live as wrapper

    for k, v in protected_env("preserve").items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CASEPROOF_REQUESTY_EU_KEY", raising=False)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    run = str(uuid4())
    monkeypatch.setattr(wrapper, "new_run_id", lambda: run)
    monkeypatch.setattr(wrapper, "receiver", lambda: None)
    monkeypatch.setattr(wrapper, "record", Mock())
    monkeypatch.setattr(wrapper, "forget", Mock())
    monkeypatch.setattr(wrapper, "GoTrueDevAdmin", lambda key: SimpleNamespace(create_confirmed=lambda **_: str(uuid4())))
    monkeypatch.setattr(wrapper, "admin_rpc", lambda *args: {"org_id": str(uuid4())})

    def simulated_stage():
        if failed:
            raise RuntimeError("synthetic failure")
        print("DEV_SCALE_INTAKE_COMPLETE")
        print("DEV_SCALE_STEP READBACK PROGRESS 52/52 0")
        print(f"DEV_SCALE_STAGE_VERIFIED preserve fr limit {COMMIT} 52 0")

    monkeypatch.setattr(live, "main", simulated_stage)
    def teardown(test_run, key):
        assert test_run == run and key == "synthetic-admin-not-a-key"
        print("M05_STORAGE_EMPTY_VERIFIED")

    remove = Mock(side_effect=teardown)
    monkeypatch.setattr(wrapper, "teardown", remove)
    monkeypatch.setattr(wrapper, "call", lambda key, action, test_run: clean)
    if clean:
        assert wrapper.main() == int(failed)
    else:
        with pytest.raises(RuntimeError, match="zero-residual"):
            wrapper.main()
    remove.assert_called_once()
    output = capsys.readouterr().out
    assert "DOSSIER_COMPLETE_SIGNED_JOURNEY_AND_TEARDOWN_PASSED" not in output
    assert ("ZERO_RESIDUAL_VERIFIED" in output) == clean
    assert emit(output.splitlines(), stage="preserve", lang="fr", scale="limit", commit=COMMIT) == int(failed or not clean)
