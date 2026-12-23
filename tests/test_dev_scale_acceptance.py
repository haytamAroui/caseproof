"""Fixture ground truth checked against genuine parsers; no network or developer credentials."""

import io
import json
from uuid import uuid4

import pytest
from pypdf import PdfReader

from domains.disputes.dossier_verification import build_findings
from domains.disputes.exhibit_identity import InventoryStatus
from infrastructure.parsers.docx_reference_discovery import discover_docx_references
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from scripts.dev_scale_live import settings
from scripts.synthetic_scale_fixture import SIZES, check_scale_report, complete_bindings, make_bundle
from tests.fixtures.dossier_journey import EXPECTED_IDENTITIES, confirmation


@pytest.mark.parametrize("language", ["fr", "nl"])
@pytest.mark.parametrize("scale", ["representative", "limit"])
def test_real_synthetic_inputs_and_last_page_source_identity(language, scale):
    fixture, bundle = make_bundle(language, scale)
    count, pages = SIZES[scale]
    assert len(bundle) == count + 2
    assert len({s.sha256 for s in bundle}) == len(bundle)
    rows = []
    for src in bundle:
        row = dict(src.metadata(), filename=src.filename, version_id=str(uuid4()), document_id=str(uuid4()))
        if src.role == "exhibit":
            reader = PdfReader(io.BytesIO(src.content))
            row["page_count"] = len(reader.pages)
            n = int(src.filename.removesuffix(".pdf").split("-")[-1])
            assert f"{language.upper()} - {n}/{pages}" in reader.pages[-1].extract_text()
            if n == 2:
                assert not reader.pages[0].extract_text().strip() and len(reader.pages[0].images) == 1
        rows.append(row)
    body = complete_bindings(confirmation("a"*64, str(uuid4()), rows[2]["version_id"], rows[3]["version_id"],
                                          fixture=fixture), rows, fixture)
    found = build_findings(discover_docx_references(bundle[0].content),
                           {r.part: r.text for r in extract_docx_text_regions(bundle[0].content).regions},
                           rows, {"request_id": body["request_id"], "payload": body},
                           inventory_status=InventoryStatus.CONFIRMED_COMPLETE)
    assert [r["identity"] for r in found["findings"][:8]] == EXPECTED_IDENTITIES
    # Production computes processing_progress after deterministic matching; our stub is only
    # supplying the denominator calculated from the independently parsed PDF pages, not an OCR result.
    found["sources"] = rows
    found["coverage"]["processing_progress"] = {"total_dossier_pages": sum(row.get("page_count", 0) for row in rows),
                                               "coverage_complete": False}
    check_scale_report(found, rows, scale)
    lost = found["findings"].pop()
    assert lost["pdf_page"] == pages
    with pytest.raises(RuntimeError, match="SCOPE_MISMATCH"):
        check_scale_report(found, rows, scale)


@pytest.mark.parametrize(("name", "value"), [
    ("GITHUB_REF", "refs/heads/feature"), ("GITHUB_EVENT_NAME", "push"),
    ("GITHUB_REPOSITORY", "untrusted/fork"), ("GITHUB_WORKFLOW_REF", "wrong"),
    ("CASEPROOF_DEV_SCALE_LANG", "other"), ("CASEPROOF_REQUESTY_EU_KEY", "not-for-this-run"),
    ("ENFORCE_DOCUMENT_RIGHTS", "false"), ("CASEPROOF_RECEIPT_HMAC_SECRET", ""),
    ("CASEPROOF_SUPABASE_PROFILE", "pilot"), ("CASEPROOF_SUPABASE_PROJECT_REF", "invalid"),
    ("CASEPROOF_ORIGINALS_BUCKET", "other"),
])
def test_preflight_refuses_nonprotected_or_paid_context(name, value):
    good = {"GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REPOSITORY": "haytamAroui/caseproof",
            "GITHUB_WORKFLOW_REF": "haytamAroui/caseproof/.github/workflows/dev-scale.yml@refs/heads/main",
            "CASEPROOF_DEV_SCALE_LANG": "fr", "CASEPROOF_DEV_SCALE_SIZE": "limit",
            "CASEPROOF_SUPABASE_PROFILE": "development", "CASEPROOF_SUPABASE_PROJECT_REF": "ldwmocpxwskvhoojndrd",
            "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-dev", "ENFORCE_DOCUMENT_RIGHTS": "true", "CASEPROOF_PHASE3_LIVE": "YES",
            "CASEPROOF_RECEIPT_HMAC_SECRET": "offline-test-only"*3}
    assert settings(good) == ("fr", "limit")
    with pytest.raises((ValueError, RuntimeError)):
        settings({**good, name: value})


def test_evidence_stream_never_echoes_arbitrary_output_and_requires_cleanup(capsys):
    from scripts.dev_scale_evidence import emit

    row = dict(verified=True, artifact_kind="docx", artifact_sha256="b"*64, manifest_sha256="c"*64,
               snapshot_hash="d"*64, commit="1"*40, lang="fr", scale="limit", byte_length=6000,
               review_scope="partial_review", reviewed_findings=1, total_findings=58,
               case_id=str(uuid4()), brief_id=str(uuid4()), release_id=str(uuid4()), unexpected="SENSITIVE")
    raw = ["Error: SENSITIVE", "DEV_SCALE_SIGNED " + json.dumps(row)]
    assert emit(raw) == 1
    assert emit([*raw, "ZERO_RESIDUAL_VERIFIED"]) == 0
    assert emit(["DEV_SCALE_SIGNED " + json.dumps(row | {"snapshot_hash": "SENSITIVE"})]) == 1
    captured = capsys.readouterr().out
    assert "SENSITIVE" not in captured and row["release_id"] in captured

def test_scale_manifest_replay_registers_exact_owned_paths_once_at_limit(monkeypatch):
    from scripts import dev_scale_live as live
    from tests.fixtures.factory import SyntheticSource

    writes = []
    monkeypatch.setattr(live, "record", lambda *a: writes.append(a))
    bundle = [SyntheticSource(f"file-{i}.pdf", "exhibit", "application/pdf", str(i).encode()) for i in range(52)]
    registered = [dict(src.metadata(), filename=src.filename, document_id=str(uuid4()), version_id=str(uuid4()))
                  for src in bundle]
    known = []
    for _ in range(2):
        live._register_unique_manifest(known, registered, bundle, "org", "case", "run", "key")
    assert len(set(writes)) == len(writes) == len(bundle)
    assert known == registered
    for field, value in (("document_id", str(uuid4())), ("version_id", str(uuid4())),
                         ("filename", "other.pdf"), ("sha256", "0" * 64)):
        changed = [*registered[:-1], registered[-1] | {field: value}]
        with pytest.raises(RuntimeError, match="SCALE_RESERVATION"):
            live._register_unique_manifest(known, changed, bundle, "org", "case", "run", "key")
    assert len(writes) == 52


def test_scale_diagnostics_literal_allowlist_and_cleanup(capsys):
    from scripts.dev_scale_evidence import emit

    lines = ["FAILED confidential context",
             "DEV_SCALE_STEP RIGHTS PROGRESS 51/52 0",
             "DEV_SCALE_STEP PRESERVE TIMEOUT 53/52 0",
             "DEV_SCALE_STEP PRESERVE TIMEOUT 52/52 404 private",
             "DEV_SCALE_STEP TOP_SECRET REFUSED 0/52 404",
             "DEV_SCALE_STEP PRESERVE TOP_SECRET 0/52 404",
             "DEV_SCALE_STEP PRESERVE TIMEOUT 52/52 999",
             "DEV_SCALE_STEP PRESERVE REFUSED 2/52 403",
             "ZERO_RESIDUAL_VERIFIED"]
    assert emit(lines) == 1
    assert capsys.readouterr().out.splitlines() == [lines[1], lines[-2], lines[-1]]


def test_batch_timeout_scales_but_ui_failure_is_immediately_terminal():
    from unittest.mock import Mock

    from scripts.dev_scale_live import _await_transfer

    page = Mock()
    page.wait_for_function.return_value.json_value.return_value = "UI_REJECTED"
    with pytest.raises(RuntimeError, match="^UI_REJECTED$"):
        _await_transfer(page, 52, reserve=False)
    assert 240_000 < page.wait_for_function.call_args.kwargs["timeout"] <= 1_500_000
    page.wait_for_function.return_value.json_value.return_value = "RIGHTS_REQUIRED"
    _await_transfer(page, 52, reserve=True)
    with pytest.raises(RuntimeError, match="^RIGHTS_REQUIRED$"):
        _await_transfer(page, 52, reserve=False)
    page.wait_for_function.return_value.json_value.return_value = "READBACK"
    _await_transfer(page, 12, reserve=False)
    assert page.wait_for_function.call_args.kwargs["timeout"] < 1_000_000
    page.wait_for_function.return_value.json_value.return_value = "private driver output"
    with pytest.raises(RuntimeError, match="^TARGET_CHANGED$"):
        _await_transfer(page, 52, reserve=False)


def test_progress_only_counts_genuine_local_source_upload_responses(capsys):
    from types import SimpleNamespace

    from scripts.dev_scale_evidence import emit, public_error
    from scripts.dev_scale_live import ORIGIN, IntakeProgress

    state = IntakeProgress(52)
    case = str(uuid4())
    rows = [dict(document_id=str(uuid4()), version_id=str(uuid4())) for _ in range(3)]
    state.begin_preserve(case, rows)
    urls = [f"{ORIGIN}/v2/workspace/intake/matters/{case}/sources/{r['document_id']}/{r['version_id']}/bytes"
            for r in rows]

    def response(url, code, method="POST"):
        state.response(SimpleNamespace(url=url, status=code, request=SimpleNamespace(method=method)))

    response(urls[0].replace(ORIGIN, "https://external.invalid"), 200)
    response(ORIGIN + "/v2/test-preflight", 503)
    response(urls[0].replace(case, str(uuid4())), 503)
    response(urls[0], 503, "GET")
    assert state.count == state.status == 0 and not state.upload_status_counts
    response(urls[0], 200)
    response(urls[1], 503)
    response(ORIGIN + "/v2/test-preflight", 500)
    response(urls[2], 200)
    response(urls[0], 200)  # count a repeated response, not a second preserved source
    state.note("UI_REJECTED")
    assert state.count == 2 and state.status == 503
    assert state.upload_status_counts == {200: 3, 503: 1}
    lines = capsys.readouterr().out.splitlines()
    assert emit([*lines, "DEV_SCALE_ERROR " + public_error("UI_REJECTED"),
                 "DEV_SCALE_UPLOAD_RESPONSES 503 1 private",
                 "DEV_SCALE_UPLOAD_RESPONSES 503 0"]) == 1  # diagnostics never pass acceptance
    lines = capsys.readouterr().out.splitlines()
    assert lines[-7:] == [
        "DEV_SCALE_STEP PRESERVE PROGRESS 1/52 200",
        "DEV_SCALE_UPLOAD_RESPONSES 503 1",
        "DEV_SCALE_UPLOAD_RESPONSES 200 2",
        "DEV_SCALE_STEP PRESERVE PROGRESS 2/52 200",
        "DEV_SCALE_UPLOAD_RESPONSES 200 3",
        "DEV_SCALE_STEP PRESERVE UI_REJECTED 2/52 503",
        "DEV_SCALE_ERROR UI_REJECTED",
    ]
    assert not any(case in line or "private" in line for line in lines)


def test_evidence_stream_allows_bounded_stage_and_error_tokens_only(capsys):
    from scripts.dev_scale_evidence import emit

    row = dict(verified=True, artifact_kind="docx", artifact_sha256="b"*64, manifest_sha256="c"*64,
               snapshot_hash="d"*64, commit="1"*40, lang="fr", scale="limit", byte_length=6000,
               review_scope="partial_review", reviewed_findings=1, total_findings=58,
               case_id=str(uuid4()), brief_id=str(uuid4()), release_id=str(uuid4()))
    lines = [
        "DEV_SCALE_STAGE INTAKE_MANIFEST_REGISTERED",
        "DEV_SCALE_STAGE INTAKE_RIGHTS_RECORDED",
        "DEV_SCALE_ERROR SCALE_MANIFEST_FAILED",
        "DEV_SCALE_ERROR lowercase_or_secret_token",
        "DEV_SCALE_ERROR SCALE_PRIVATE_CANARY",
        "DEV_SCALE_STAGE BAD VALUE WITH SPACES",
        "DEV_SCALE_SIGNED " + json.dumps(row),
    ]
    assert emit(lines) == 1
    assert emit([*lines, "ZERO_RESIDUAL_VERIFIED"]) == 0
    captured = capsys.readouterr().out
    assert "DEV_SCALE_STAGE INTAKE_MANIFEST_REGISTERED" in captured
    assert "DEV_SCALE_STAGE INTAKE_RIGHTS_RECORDED" in captured
    assert "DEV_SCALE_ERROR SCALE_MANIFEST_FAILED" in captured
    assert "lowercase_or_secret_token" not in captured
    assert "BAD VALUE WITH SPACES" not in captured
    assert "PRIVATE_CANARY" not in captured


def test_scale_stage_and_backend_timing_markers_are_bounded_and_allowlisted(capsys):
    from scripts.dev_scale_evidence import emit

    safe = [
        f"DEV_SCALE_STEP {stage} BEGIN 0/52 0"
        for stage in ("CONFIRM_PRE", "CONFIRM_POST", "CONFIRM_VERIFY")
    ] + ["DEV_SCALE_LOAD MAPPED_GEOMETRY 641", "DEV_SCALE_LOAD SNAPSHOT 10000"]
    bad = [
        "DEV_SCALE_LOAD MAPPED_GEOMETRY 641 private source",
        "DEV_SCALE_LOAD CONTEXT 600001",
        "DEV_SCALE_LOAD REAL_CASE_ID 0",
        "DEV_SCALE_LOAD START 0001",
        "stack traceback",
    ]
    assert emit([*bad, *safe]) == 1
    assert capsys.readouterr().out.splitlines() == safe


def test_plain_python_public_relay_accepts_only_exact_redacted_preservation_markers():
    import subprocess
    import sys

    safe = ["DEV_SCALE_PRESERVE ATTEMPT UNAVAILABLE 600000", "DEV_SCALE_PRESERVE RECONCILE OK 0"]
    rejected = ["DEV_SCALE_PRESERVE UNKNOWN OK 3", "DEV_SCALE_PRESERVE RECONCILE PRIVATE 12",
                "DEV_SCALE_PRESERVE PREWRITE_RIGHTS DENIED 003", "DEV_SCALE_PRESERVE POST OK 600001",
                "DEV_SCALE_PRESERVE POST OK 2 /private-id"]
    # dev-scale.yml pipes into plain Python, not uv run. The relay may not import FastAPI.
    result = subprocess.run([sys.executable, "-S", "-m", "scripts.dev_scale_evidence"], text=True,
                            input="\n".join([*safe, *rejected]), capture_output=True, check=False)
    assert result.returncode == 1  # no signed result/cleanup, even with safe diagnostics
    assert not result.stderr
    assert result.stdout.splitlines() == safe

def test_only_the_expected_final_get_is_a_nonsticky_http_diagnostic(capsys):
    from types import SimpleNamespace

    from scripts.dev_scale_live import ORIGIN, IntakeProgress
    state = IntakeProgress(12)
    case = str(uuid4())
    rows = [dict(document_id=str(uuid4()), version_id=str(uuid4())) for _ in range(12)]
    state.begin_preserve(case, rows)
    url = f"{ORIGIN}/v2/workspace/intake/matters/{case}"
    method = SimpleNamespace(method="GET")
    state.response(SimpleNamespace(url=url, status=200, request=method))  # initial query is not final
    state.count = 12
    state.response(SimpleNamespace(url=url + "/extra", status=200, request=method))
    state.response(SimpleNamespace(url=url, status=503, request=method))
    state.response(SimpleNamespace(url=url, status=200, request=method))
    captured = [s for s in capsys.readouterr().out.splitlines() if "FINAL_READ" in s]
    assert captured == ["DEV_SCALE_STEP PRESERVE FINAL_READ 12/12 503", "DEV_SCALE_STEP PRESERVE FINAL_READ 12/12 200"]
    assert state.count == 12 and state.status == 0 and not state.upload_status_counts
