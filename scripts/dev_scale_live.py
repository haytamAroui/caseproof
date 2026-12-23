"""Protected, synthetic DEV large-dossier probe. Never accepts arbitrary cases, URLs or files."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import expect

from apps.api.dossier_export_release import verify_signed_export_artifact
from apps.api.dossier_journey import canonical
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from apps.api.supabase_config import development_target, resolve_target
from apps.api.supabase_password_signin import PasswordCredentials, SupabasePasswordSignin
from scripts.dev_scale_evidence import UI_FAILURES, diagnostic, public_error
from scripts.dossier_live_acceptance import (
    correction_acceptance,
    json_request,
    start_acceptance_server,
    stop_acceptance_server,
)
from scripts.m05_registry import record
from scripts.packaged_dossier_probe import _record_all_source_rights_in_ui
from scripts.rights_signed_live import request as rights_rpc
from scripts.synthetic_scale_fixture import SIZES, check_scale_report, complete_bindings, make_bundle
from scripts.workspace_browser_live import ORIGIN, WorkspaceBrowserAcceptance
from tests.fixtures.dossier_journey import confirmation


def selected_stage(env):
    stage = env.get("CASEPROOF_DEV_SCALE_STAGE", "full")
    if stage not in {"full", "preserve", "geometry"} or (
        stage != "full" and (env.get("CASEPROOF_DEV_SCALE_SIZE") != "limit"
                             or re.fullmatch("[0-9a-f]{40}", env.get("GITHUB_SHA", "")) is None)
    ):
        raise RuntimeError("DEV_SCALE_STAGE_INVALID")
    return stage


def settings(env):
    selected_stage(env)  # Reject unsupported staged dispatches before any provisioning.
    if (env.get("GITHUB_REPOSITORY") != "haytamAroui/caseproof"
            or env.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_WORKFLOW_REF") != "haytamAroui/caseproof/.github/workflows/dev-scale.yml@refs/heads/main"
            or env.get("CASEPROOF_DEV_SCALE_LANG") not in {"fr", "nl"}
            or env.get("CASEPROOF_DEV_SCALE_SIZE") not in SIZES
            or env.get("ENFORCE_DOCUMENT_RIGHTS") != "true" or env.get("CASEPROOF_REQUESTY_EU_KEY")
            or env.get("CASEPROOF_PHASE3_LIVE") != "YES"
            or len(env.get("CASEPROOF_RECEIPT_HMAC_SECRET", "")) < 32
            or env["CASEPROOF_RECEIPT_HMAC_SECRET"].startswith(("sb_", "eyJ"))
            or env["CASEPROOF_RECEIPT_HMAC_SECRET"] in {env.get("CASEPROOF_DEV_AUTH_ADMIN_KEY"),
                                                        env.get("CASEPROOF_DEV_PUBLISHABLE_KEY")}):
        raise RuntimeError("DEV_SCALE_PROTECTED_SYNTHETIC_CONTEXT_REQUIRED")
    if env.get("CASEPROOF_SUPABASE_PROFILE") != "development" or resolve_target(
        env, require_explicit=True
    ).profile != "development":
        raise RuntimeError("DEV_SCALE_SYNTHETIC_TARGET_REQUIRED")
    return env["CASEPROOF_DEV_SCALE_LANG"], env["CASEPROOF_DEV_SCALE_SIZE"]


class IntakeProgress:
    def __init__(self, total):
        self.total = total
        self.set("SIGN_IN")

    def set(self, phase):
        self.phase, self.count, self.status = phase, 0, 0
        self.final_read_url = None
        self.upload_urls = set()
        self.upload_successes = set()
        self.upload_status_counts = {}
        self.note("BEGIN")

    def begin_preserve(self, case, rows):
        self.set("PRESERVE")
        # Already validated and journalled by _register_unique_manifest. Private
        # identifiers are used only for matching in memory, never as log data.
        self.final_read_url = f"{ORIGIN}/v2/workspace/intake/matters/{case}"
        self.upload_urls = {
            f"{ORIGIN}/v2/workspace/intake/matters/{case}/sources/{row['document_id']}/{row['version_id']}/bytes"
            for row in rows
        }

    def note(self, code):
        print(diagnostic(self.phase, code, self.count, self.total, self.status), flush=True)

    def note_failure(self, exc: BaseException) -> None:
        safe = public_error(str(exc))
        # Python's signed journey HTTP client is separate from Playwright's
        # response observer. Preserve its bounded status/method diagnostics,
        # without retaining the last path segment or the server response body.
        http = re.fullmatch(r"DOSSIER_HTTP_FAILURE:([1-5][0-9]{2}):(GET|POST)", safe)
        if type(exc) is RuntimeError and http:
            self.status = int(http[1])
            code = "HTTP_FAILED"
        else:
            code = ("TIMEOUT" if isinstance(exc, (BrowserTimeout, TimeoutError)) else
                    safe if type(exc) is RuntimeError and safe in UI_FAILURES else
                    "NETWORK" if isinstance(exc, ConnectionError) else
                    "REFUSED" if self.status >= 400 else "UNEXPECTED")
        self.note(code)
        print("DEV_SCALE_ERROR " + safe, flush=True)

    def advance(self):
        self.count += 1
        self.note("PROGRESS")

    def response(self, response):
        if not response.url.startswith(ORIGIN + "/v2/"):
            return
        if self.phase != "PRESERVE":
            if response.status >= 400:
                self.status = response.status
            return
        if (response.request.method == "GET" and response.url == self.final_read_url
                and self.count == self.total):
            # A 200 here may still be a partial or misbound receipt. Only the UI
            # contract and the independent signed read establish stage success.
            print(diagnostic(self.phase, "FINAL_READ", self.count, self.total, response.status), flush=True)
            return
        if response.request.method != "POST" or response.url not in self.upload_urls:
            return
        status = response.status
        self.upload_status_counts[status] = self.upload_status_counts.get(status, 0) + 1
        print(f"DEV_SCALE_UPLOAD_RESPONSES {status} {self.upload_status_counts[status]}", flush=True)
        # This endpoint's expected status is 200. This is HTTP progress only:
        # a response's body and the final signed readback are checked by the UI.
        if status == 200:
            if response.url not in self.upload_successes:
                self.upload_successes.add(response.url)
                self.count += 1
                print(diagnostic(self.phase, "PROGRESS", self.count, self.total, status), flush=True)
        elif not self.status:
            # First failing source HTTP response, for the terminal summary.
            self.status = response.status


def _register_unique_manifest(rows, registered, bundle, org, case, run, key):
    if len(registered) != len(bundle):
        raise RuntimeError("SCALE_RESERVATION_COUNT")
    paths = []
    for row, source in zip(registered, bundle, strict=True):
        if (row["sha256"], row["role"], row["filename"]) != (source.sha256, source.role, source.filename):
            raise RuntimeError("SCALE_RESERVATION_SOURCE_HASH")
        paths.append("/".join([org, case, str(UUID(row["document_id"])), str(UUID(row["version_id"])), source.sha256]))
    if rows:
        # A retry with different immutable IDs is NOT safe. Do not release that
        # response to the browser; it could upload to an unjournalled path.
        if any((new["document_id"], new["version_id"]) != (old["document_id"], old["version_id"])
               for old, new in zip(rows, registered, strict=True)):
            raise RuntimeError("SCALE_RESERVATION_IDENTITIES_CHANGED")
        return
    with ThreadPoolExecutor(max_workers=min(8, len(paths))) as pool:
        list(pool.map(lambda p: record(key, run, "storage_file", p), paths))
    rows[:] = registered


def _await_transfer(page, total, *, reserve):
    # The frontend probes the first source, then uses a bounded worker pool. A batch
    # deadline is not a per-request timeout. Fail immediately on terminal UI
    # errors, without exporting any message text or retrying failed writes.
    result = page.wait_for_function(
        """() => {
            const status = document.getElementById('intake-status')?.textContent ?? '';
            if (status.startsWith('No completed intake receipt')) return 'UI_REJECTED';
            if (status.startsWith('Transfer stopped')) return 'UI_STOPPED';
            if (status.startsWith('Originals are reserved')) return 'RIGHTS_REQUIRED';
            if (status.startsWith('Original preservation acknowledged')) return 'READBACK';
            return false;
        }""", timeout=(180_000 + total * (8_000 if reserve else 25_000)),
    ).json_value()
    if result != ("RIGHTS_REQUIRED" if reserve else "READBACK"):
        raise RuntimeError(result if result in {"UI_REJECTED", "UI_STOPPED", "RIGHTS_REQUIRED"} else "TARGET_CHANGED")


def _browser_intake(browser, bundle, org, run, key, owner, progress):
    page = browser.page
    page.on("response", progress.response)
    page.set_default_timeout(120_000)
    page.goto(ORIGIN + "/workspace/matters/new")
    browser.login(page)
    progress.set("MATTER")
    page.get_by_label("Organization", exact=True).select_option(org)
    page.get_by_label("Matter title").fill("Owned synthetic verification at scale")
    with page.expect_response(lambda r: r.url.endswith("/intake/matters") and r.request.method == "POST") as created:
        page.get_by_role("button", name="Create matter", exact=True).click()
    if not created.value.ok:
        raise RuntimeError("SCALE_CREATE_FAILED")
    case = str(UUID(created.value.json()["case_id"]))
    record(key, run, "matter", case, "CREATED")
    progress.set("OWNER_GRANT")
    code, ok = rights_rpc(key, "/rest/v1/rpc/caseproof_rights_fixture_grant",
                          {"p_run": run, "p_case": case, "p_owner": owner})
    if code != 200 or ok is not True:
        raise RuntimeError("SCALE_OWNER_GRANT_FAILED")

    def file(src):
        return {"name": src.filename, "mimeType": src.media_type, "buffer": src.content}

    progress.set("FILE_SELECT")
    page.locator('input[name="file-0"]').set_input_files(file(bundle[0]))
    page.locator('input[name="file-1"]').set_input_files(file(bundle[1]))
    page.locator('input[name="exhibits"]').set_input_files([file(s) for s in bundle[2:]])
    rows = []

    def own_manifest(route):
        try:
            response = route.fetch(timeout=180_000)
            if not response.ok:
                progress.status = response.status
                route.fulfill(response=response)
                return
            _register_unique_manifest(rows, response.json()["sources"], bundle, org, case, run, key)
        except Exception:
            route.abort()
            raise
        route.fulfill(response=response)

    progress.set("RESERVE")
    page.route("**/intake/matters/*/manifests", own_manifest)
    page.get_by_role("button", name="Preserve or reconcile originals").click()
    _await_transfer(page, len(bundle), reserve=True)
    print("DEV_SCALE_STAGE INTAKE_MANIFEST_REGISTERED", flush=True)
    progress.set("RIGHTS")
    for source in bundle:
        _record_all_source_rights_in_ui(page, (source.filename,))
        progress.advance()
    print("DEV_SCALE_STAGE INTAKE_RIGHTS_RECORDED", flush=True)
    progress.begin_preserve(case, rows)
    page.get_by_role("button", name="Preserve or reconcile originals").click()
    print("DEV_SCALE_STAGE INTAKE_UPLOAD_WAIT", flush=True)
    _await_transfer(page, len(bundle), reserve=False)
    progress.set("READBACK")
    expect(page.get_by_text("All originals passed fresh authorized hash readback.", exact=False)).to_be_visible()
    if len(rows) != len(bundle):
        raise RuntimeError("SCALE_NO_OWNED_MANIFEST")
    return case, rows


def _source_scope(rows):
    fields = ("document_id", "version_id", "filename", "role", "sha256", "byte_length", "media_type")
    try:
        scopes = sorted(tuple(row[field] for field in fields) for row in rows)
        if (len({item[0] for item in scopes}) != len(scopes)
                or len({item[1] for item in scopes}) != len(scopes)):
            raise ValueError("duplicate identity")
        return scopes
    except (TypeError, ValueError, KeyError):
        raise RuntimeError("DEV_SCALE_STAGE_SOURCE_SCOPE_MISMATCH") from None


def verify_preserved_stage(token, publish, case, rows, bundle, progress):
    # Independently open all registered bytes with the actual signed owner, never
    # a service-role Storage read, browser cache or receipt count. A fresh
    # signed manifest pins membership without parsing the entire dossier again.
    # Direct library reads verify all bytes with pre/post metadata fences.
    if len(rows) != len(bundle) or len(rows) != 52:
        raise RuntimeError("DEV_SCALE_STAGE_SOURCE_SCOPE_MISMATCH")
    expected = _source_scope(rows)
    for row, source in zip(rows, bundle, strict=True):
        if any(row.get(k) != v for k, v in source.metadata().items()):
            raise RuntimeError("DEV_SCALE_STAGE_SOURCE_SCOPE_MISMATCH")
    def require_current_manifest():
        current = json_request(token, "GET", f"/dev/live/matters/{case}/manifest")
        if current.get("case_id") != case or _source_scope(current.get("sources")) != expected:
            raise RuntimeError("DEV_SCALE_STAGE_SOURCE_SCOPE_MISMATCH")

    require_current_manifest()
    library = SignedSourceLibrary(SignedOriginalsStorage(publish))
    progress.set("READBACK")
    for_scope = tuple(zip(rows, bundle, strict=True))
    with library.authorized_bundle(bearer=token, case_id=case, sources=rows) as read_row:
        def verify(pair):
            row, source = pair
            data = read_row(row)
            if (len(data) != len(source.content) or hashlib.sha256(data).hexdigest() != source.sha256
                    or data != source.content):
                raise RuntimeError("DEV_SCALE_STAGE_READBACK_MISMATCH")
            scope = (case, row["document_id"], row["version_id"])
            rights = json_request(token, "GET",
                f"/v2/matters/{scope[0]}/sources/{scope[1]}/versions/{scope[2]}/rights")
            if (rights.get("schema") != "caseproof-source-rights-v1"
                    or tuple(rights.get(k) for k in ("case_id", "document_id", "version_id")) != scope
                    or rights.get("effective_block_reason") is not None):
                raise RuntimeError("DEV_SCALE_STAGE_RIGHTS_MISMATCH")
            for projection in (rights.get("recorded"), rights.get("effective")):
                if (not isinstance(projection, dict) or projection.get("policy_status") != "present"
                        or type(projection.get("policy_version")) is not int or projection["policy_version"] != 1
                        or projection.get("process") is not True or projection.get("export") is not True
                        or projection.get("authorization_reference_present") is not True
                        or projection.get("useAcrossMatters") is not False):
                    raise RuntimeError("DEV_SCALE_STAGE_RIGHTS_MISMATCH")
        with ThreadPoolExecutor(max_workers=6) as pool:
            for _ in pool.map(verify, for_scope):
                progress.advance()
    # Do not publish a success marker until the signed post-read comparison
    # and a fresh check of the active bundle membership have both succeeded.
    require_current_manifest()


def verify_geometry_stage(case, rows, report, *, confirmation_id):
    if (report.get("case_id") != case or report.get("brief_id") != rows[0]["version_id"]
            or report.get("confirmation_id") != confirmation_id
            or _source_scope(report.get("sources")) != _source_scope(rows)):
        raise RuntimeError("DEV_SCALE_STAGE_SOURCE_SCOPE_MISMATCH")


def stage_verified(stage, language, commit):
    # No identities or documents are logged. The evidence consumer validates
    # the exact stage, language, commit, count and later independent teardown.
    pages = 1000 if stage == "geometry" else 0
    print(f"DEV_SCALE_STAGE_VERIFIED {stage} {language} limit {commit} 52 {pages}", flush=True)


def browser_final_release(ctx, report, release, original_sha):
    case, brief, snapshot = report["case_id"], report["brief_id"], report["snapshot_hash"]
    browser = WorkspaceBrowserAcceptance(case, snapshot)
    try:
        page = browser.page
        page.goto(ORIGIN + f"/workspace/matters/{case}/exports?brief={brief}&snapshot={snapshot}")
        browser.login(page)
        select = page.get_by_role("button", name="Select release " + release["release_id"][:8])
        select.click(timeout=120_000)
        with page.expect_download(timeout=120_000) as download:
            page.get_by_role("button", name="Verify SHA-256 and download DOCX").click()
        item = download.value
        if item.failure():
            raise RuntimeError("SCALE_DOWNLOAD_FAILED")
        data = Path(item.path()).read_bytes()
        manifest = release["manifest"]
        expected_sources = {(r["version_id"], r["sha256"], r["role"]) for r in report["sources"]}
        frozen_sources = [(r["version_id"], r["sha256"], r["role"]) for r in manifest["sources"]]
        count, _ = SIZES[os.environ["CASEPROOF_DEV_SCALE_SIZE"]]
        if len(frozen_sources) != count + 2 or set(frozen_sources) != expected_sources:
            raise RuntimeError("DEV_SCALE_SIGNED_SOURCE_SCOPE_MISMATCH")
        review = report["human_decisions"]
        from application.litigation.release_completeness import release_completeness, select_release_scope
        from application.litigation.statutory_release import statutory_evidence

        scope = release_completeness(report)
        if (scope["reviewed_findings"] != 1 or scope["unreviewed_findings"] < 1
                or scope["text_coverage_complete"]
                or manifest.get("review_completeness") != select_release_scope(scope, "partial_review", True)):
            raise RuntimeError("DEV_SCALE_PARTIAL_SCOPE_MISMATCH")
        evidence = verify_signed_export_artifact(
            manifest, data, kind="docx", verify_receipt=ctx.verify_receipt,
            expected_case_id=case, expected_brief_id=brief, expected_snapshot_hash=snapshot,
            expected_release_id=release["release_id"], expected_source_sha256=original_sha,
            expected_review_request_ids=[r["request_id"] for r in review],
            expected_statutory_evidence=statutory_evidence(report),
            expected_review_sha256=hashlib.sha256(canonical(review).encode()).hexdigest(),
        )
        expected = ("Pièce" if os.environ["CASEPROOF_DEV_SCALE_LANG"] == "fr" else "Stuk") + " 99"
        if expected not in Document(io.BytesIO(data)).paragraphs[0].text:
            raise RuntimeError("SCALE_CORRECTED_TEXT_ABSENT")
        print("DEV_SCALE_SIGNED " + json.dumps({**evidence, "lang": os.environ["CASEPROOF_DEV_SCALE_LANG"],
              "scale": os.environ["CASEPROOF_DEV_SCALE_SIZE"], "commit": os.environ["GITHUB_SHA"],
              "review_scope": "partial_review", "reviewed_findings": scope["reviewed_findings"],
              "total_findings": scope["total_findings"]}), flush=True)
    finally:
        browser.close()


def main():
    lang, size = settings(os.environ)
    stage = selected_stage(os.environ)
    target = development_target()
    key, publish, run, org = (os.environ[n] for n in ("CASEPROOF_DEV_AUTH_ADMIN_KEY", "CASEPROOF_DEV_PUBLISHABLE_KEY",
                                                       "CASEPROOF_P3_RUN_ID", "CASEPROOF_P3_ORG_ID"))
    fixture, bundle = make_bundle(lang, size)
    credentials = {role: PasswordCredentials(email=os.environ[f"CASEPROOF_P3_{role.upper()}_EMAIL"],
                                             password=os.environ[f"CASEPROOF_P3_{role.upper()}_PASSWORD"])
                   for role in ("owner", "ungranted", "foreign")}
    signin = SupabasePasswordSignin(target.project_ref, publish)
    sessions = {r: signin.sign_in(c) for r, c in credentials.items()}
    owner = sessions["owner"]
    progress = IntakeProgress(len(bundle))
    proc, trace = start_acceptance_server(phase_trace=True)
    try:
        browser = WorkspaceBrowserAcceptance("", "")
        try:
            print("DEV_SCALE_INTAKE_STARTED", flush=True)
            case, rows = _browser_intake(browser, bundle, org, run, key, str(owner.user_id), progress)
        finally:
            browser.close()
        print("DEV_SCALE_INTAKE_COMPLETE", flush=True)
        token = owner.access_token
        if stage != "full":
            verify_preserved_stage(token, publish, case, rows, bundle, progress)
            if stage == "preserve":
                stage_verified(stage, lang, os.environ["GITHUB_SHA"])
                return
        base = f"/v2/matters/{case}/briefs/{rows[0]['version_id']}/dossier"
        progress.set("OCR")
        scan = rows[3]
        json_request(token, "POST", f"/dev/live/matters/{case}/sources/{scan['document_id']}/{scan['version_id']}/ingest?request_id={uuid4()}")
        print("DEV_SCALE_STAGE INTAKE_OCR_INGESTED", flush=True)
        progress.set("CONFIRM_PRE")
        before = json_request(token, "GET", base)
        progress.set("CONFIRM_POST")
        body = confirmation(before["bundle_signature"], str(uuid4()), rows[2]["version_id"], scan["version_id"], fixture=fixture)
        json_request(token, "POST", base + "/confirmation", complete_bindings(body, rows, fixture))
        print("DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED", flush=True)
        progress.set("CONFIRM_VERIFY")
        report = json_request(token, "GET", base)
        check_scale_report(report, rows, size)
        if (report["findings"][1]["ocr_uncertainty"] != "requires_human_confirmation"
                or not report["findings"][1]["ocr_crop"]):
            raise RuntimeError("DEV_SCALE_SCAN_NOT_EXERCISED")
        print("DEV_SCALE_OCR_CHECKED", flush=True)
        if stage == "geometry":
            verify_geometry_stage(case, rows, report, confirmation_id=body["request_id"])
            stage_verified(stage, lang, os.environ["GITHUB_SHA"])
            return
        progress.set("REVIEW_EXPORT")
        correction_acceptance(token, sessions, signin, credentials, case, base, report, bundle, rows, proc,
                              fixture=fixture, scale=size, step=progress.set)
    except Exception as exc:
        progress.note_failure(exc)
        raise RuntimeError("DEV_SCALE_FAILED_SEE_BOUNDED_STAGE") from None
    finally:
        stop_acceptance_server(proc, trace)
