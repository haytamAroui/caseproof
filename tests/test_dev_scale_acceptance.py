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
               case_id=str(uuid4()), brief_id=str(uuid4()), release_id=str(uuid4()), unexpected="SENSITIVE")
    raw = ["Error: SENSITIVE", "DEV_SCALE_SIGNED " + json.dumps(row)]
    assert emit(raw) == 1
    assert emit([*raw, "ZERO_RESIDUAL_VERIFIED"]) == 0
    assert emit(["DEV_SCALE_SIGNED " + json.dumps(row | {"snapshot_hash": "SENSITIVE"})]) == 1
    captured = capsys.readouterr().out
    assert "SENSITIVE" not in captured and row["release_id"] in captured


def test_evidence_stream_allows_bounded_stage_and_error_tokens_only(capsys):
    from scripts.dev_scale_evidence import emit

    row = dict(verified=True, artifact_kind="docx", artifact_sha256="b"*64, manifest_sha256="c"*64,
               snapshot_hash="d"*64, commit="1"*40, lang="fr", scale="limit", byte_length=6000,
               case_id=str(uuid4()), brief_id=str(uuid4()), release_id=str(uuid4()))
    lines = [
        "DEV_SCALE_STAGE INTAKE_MANIFEST_REGISTERED",
        "DEV_SCALE_STAGE INTAKE_RIGHTS_RECORDED",
        "DEV_SCALE_ERROR SCALE_MANIFEST_FAILED",
        "DEV_SCALE_ERROR lowercase_or_secret_token",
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


def test_wait_for_intake_banner_emits_bounded_progress_and_fails_fast(capsys, monkeypatch):
    import scripts.dev_scale_live as dev_scale_live
    from scripts.dev_scale_evidence import emit

    class FakeLocator:
        def __init__(self, *, visible=False, count=0, value=None, disabled=False, text=""):
            self._visible = visible
            self._count = count
            self._value = value
            self._disabled = disabled
            self._text = text

        @property
        def first(self):
            return self

        def is_visible(self):
            return self._visible

        def is_disabled(self):
            return self._disabled

        def count(self):
            return self._count

        def get_attribute(self, _name):
            return self._value

        def inner_text(self):
            return self._text

    class FakePage:
        def __init__(self, *, progress_values, disabled_states, status_text="", banner_visible_at=None):
            self.tick = 0
            self.progress_values = progress_values
            self.disabled_states = disabled_states
            self.status_text = status_text
            self.banner_visible_at = banner_visible_at
            self.banner = FakeLocator(visible=False)

        def locator(self, selector):
            if selector == "progress.intake-progress-bar":
                val = self.progress_values[min(self.tick, len(self.progress_values) - 1)]
                return FakeLocator(count=1, value=str(val))
            if selector == '#intake-upload-form button[type="submit"]':
                dis = self.disabled_states[min(self.tick, len(self.disabled_states) - 1)]
                return FakeLocator(count=1, disabled=dis)
            if selector == "#intake-status":
                return FakeLocator(count=1, text=self.status_text)
            return FakeLocator(count=0)

        def wait_for_timeout(self, _ms):
            self.tick += 1
            if self.banner_visible_at is not None and self.tick >= self.banner_visible_at:
                self.banner._visible = True

    clock = {"now": 0.0}
    monkeypatch.setattr(dev_scale_live.time, "monotonic", lambda: clock["now"])

    # Progress crosses 10, 20, 52 then succeeds.
    page_ok = FakePage(progress_values=[12, 24, 52], disabled_states=[True, True, False], banner_visible_at=3)
    dev_scale_live._wait_for_intake_banner(page_ok, page_ok.banner, 52, timeout_seconds=10.0)
    ok_lines = capsys.readouterr().out.splitlines()
    assert "DEV_SCALE_STAGE INTAKE_UPLOAD_PROGRESS_10_OF_52" in ok_lines
    assert "DEV_SCALE_STAGE INTAKE_UPLOAD_PROGRESS_20_OF_52" in ok_lines
    assert "DEV_SCALE_STAGE INTAKE_UPLOAD_PROGRESS_52_OF_52" in ok_lines

    # Rights error fails fast with sanitized token only after busy/grace period.
    page_rights = FakePage(
        progress_values=[0, 0],
        disabled_states=[True, False],
        status_text="Originals are reserved. Record processing and export rights for each source. SECRET_DOM_VALUE",
    )
    with pytest.raises(RuntimeError, match="^SCALE_UPLOAD_RIGHTS_STILL_REQUIRED$"):
        dev_scale_live._wait_for_intake_banner(page_rights, page_rights.banner, 52, timeout_seconds=10.0)

    # Timeout reports verified progress count cleanly.
    page_timeout = FakePage(progress_values=[12], disabled_states=[True])
    orig_wait = page_timeout.wait_for_timeout

    def advancing_wait(ms):
        clock["now"] += 1.0
        orig_wait(ms)

    page_timeout.wait_for_timeout = advancing_wait
    clock["now"] = 0.0
    with pytest.raises(RuntimeError, match="^SCALE_UPLOAD_TIMEOUT_AT_12_OF_52$"):
        dev_scale_live._wait_for_intake_banner(page_timeout, page_timeout.banner, 52, timeout_seconds=2.5)

    # Confirm all emitted tokens pass dev_scale_evidence.emit allowlist.
    sample = [
        *ok_lines,
        "DEV_SCALE_STAGE INTAKE_OCR_INGESTED",
        "DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED",
        "DEV_SCALE_ERROR SCALE_UPLOAD_RIGHTS_STILL_REQUIRED",
        "DEV_SCALE_ERROR SCALE_UPLOAD_TIMEOUT_AT_12_OF_52",
        "ZERO_RESIDUAL_VERIFIED",
    ]
    emit(sample)
    streamed = capsys.readouterr().out
    for token in sample[:-1]:
        assert token in streamed
    assert "SECRET_DOM_VALUE" not in streamed
