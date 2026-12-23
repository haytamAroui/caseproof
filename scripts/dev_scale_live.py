"""Protected, synthetic DEV large-dossier probe. Never accepts arbitrary cases, URLs or files."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document

from apps.api.dossier_export_release import verify_signed_export_artifact
from apps.api.dossier_journey import canonical
from apps.api.supabase_config import development_target, resolve_target
from apps.api.supabase_password_signin import PasswordCredentials, SupabasePasswordSignin
from scripts.dossier_live_acceptance import correction_acceptance, json_request
from scripts.m05_registry import record
from scripts.packaged_dossier_probe import _record_all_source_rights_in_ui
from scripts.rights_signed_live import request as rights_rpc
from scripts.synthetic_scale_fixture import SIZES, check_scale_report, complete_bindings, make_bundle
from scripts.verify_dev_live_review_roundtrip import _server_start, _server_stop
from scripts.workspace_browser_live import ORIGIN, WorkspaceBrowserAcceptance
from tests.fixtures.dossier_journey import confirmation


def settings(env):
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


def _intake_status_error(status_text: str) -> str | None:
    if "Record processing and export rights" in status_text:
        return "SCALE_UPLOAD_RIGHTS_STILL_REQUIRED"
    if "failed fail-closed intake validation" in status_text:
        return "SCALE_UPLOAD_VALIDATION_FAILED"
    if "No completed intake receipt" in status_text:
        return "SCALE_UPLOAD_INCOMPLETE"
    if "Transfer stopped" in status_text:
        return "SCALE_UPLOAD_ABORTED"
    return None


def _wait_for_intake_banner(page, banner, total_sources: int, timeout_seconds: float = 360.0) -> None:
    start = time.monotonic()
    deadline = start + timeout_seconds
    last_milestone = 0
    saw_busy = False
    verified = 0
    while True:
        if banner.is_visible():
            return
        bar = page.locator("progress.intake-progress-bar")
        if bar.count() > 0:
            raw_value = bar.first.get_attribute("value")
            if raw_value is not None and raw_value.isdigit():
                verified = min(max(int(raw_value), 0), total_sources)
                milestone = total_sources if verified == total_sources else (verified // 10) * 10
                if milestone > last_milestone and (milestone >= 10 or milestone == total_sources):
                    last_milestone = milestone
                    print(f"DEV_SCALE_STAGE INTAKE_UPLOAD_PROGRESS_{milestone}_OF_{total_sources}", flush=True)
        submit = page.locator('#intake-upload-form button[type="submit"]')
        submit_count = submit.count()
        submit_disabled = submit_count > 0 and submit.first.is_disabled()
        if submit_disabled:
            saw_busy = True
        elapsed = time.monotonic() - start
        if (saw_busy or elapsed >= 3.0) and not submit_disabled:
            status_loc = page.locator("#intake-status")
            if status_loc.count() > 0:
                status_text = status_loc.first.inner_text()
                error_code = _intake_status_error(status_text)
                if error_code is not None and not banner.is_visible():
                    raise RuntimeError(error_code)
        if time.monotonic() >= deadline:
            raise RuntimeError(f"SCALE_UPLOAD_TIMEOUT_AT_{verified}_OF_{total_sources}")
        page.wait_for_timeout(1000)


def _browser_intake(browser, bundle, org, run, key, owner):
    page = browser.page
    page.set_default_timeout(120_000)
    page.goto(ORIGIN + "/workspace/matters/new")
    browser.login(page)
    page.get_by_label("Organization", exact=True).select_option(org)
    page.get_by_label("Matter title").fill("Owned synthetic verification at scale")
    with page.expect_response(lambda r: r.url.endswith("/intake/matters") and r.request.method == "POST") as created:
        page.get_by_role("button", name="Create matter", exact=True).click()
    if not created.value.ok:
        raise RuntimeError("SCALE_CREATE_FAILED")
    case = str(UUID(created.value.json()["case_id"]))
    record(key, run, "matter", case, "CREATED")
    code, ok = rights_rpc(key, "/rest/v1/rpc/caseproof_rights_fixture_grant",
                          {"p_run": run, "p_case": case, "p_owner": owner})
    if code != 200 or ok is not True:
        raise RuntimeError("SCALE_OWNER_GRANT_FAILED")

    def file(src):
        return {"name": src.filename, "mimeType": src.media_type, "buffer": src.content}

    page.locator('input[name="file-0"]').set_input_files(file(bundle[0]))
    page.locator('input[name="file-1"]').set_input_files(file(bundle[1]))
    page.locator('input[name="exhibits"]').set_input_files([file(s) for s in bundle[2:]])
    rows = []

    def own_manifest(route):
        response = route.fetch(timeout=180_000)
        try:
            if not response.ok:
                raise RuntimeError("SCALE_MANIFEST_FAILED")
            registered = response.json()["sources"]
            if len(registered) != len(bundle):
                raise RuntimeError("SCALE_RESERVATION_COUNT")
            for row, source in zip(registered, bundle, strict=True):
                if row["sha256"] != source.sha256 or row["role"] != source.role:
                    raise RuntimeError("SCALE_RESERVATION_SOURCE_HASH")
            identity_key = [(r["document_id"], r["version_id"], r["sha256"]) for r in registered]
            if not rows or [(r["document_id"], r["version_id"], r["sha256"]) for r in rows] != identity_key:
                paths = [
                    "/".join([org, case, str(UUID(row["document_id"])), str(UUID(row["version_id"])), source.sha256])
                    for row, source in zip(registered, bundle, strict=True)
                ]
                with ThreadPoolExecutor(max_workers=min(8, len(paths))) as pool:
                    list(pool.map(lambda p: record(key, run, "storage_file", p), paths))
                rows[:] = registered
        except Exception:
            route.abort()
            raise
        route.fulfill(response=response)

    page.route("**/intake/matters/*/manifests", own_manifest)
    page.get_by_role("button", name="Preserve or reconcile originals").click()
    page.locator("button.source-rights-toggle").first.wait_for()
    print("DEV_SCALE_STAGE INTAKE_MANIFEST_REGISTERED", flush=True)
    _record_all_source_rights_in_ui(page, tuple(s.filename for s in bundle))
    print("DEV_SCALE_STAGE INTAKE_RIGHTS_RECORDED", flush=True)
    banner = page.get_by_text("All originals passed fresh authorized hash readback.", exact=False)
    if not banner.is_visible():
        page.get_by_role("button", name="Preserve or reconcile originals").click()
    print("DEV_SCALE_STAGE INTAKE_UPLOAD_WAIT", flush=True)
    _wait_for_intake_banner(page, banner, len(bundle))
    if len(rows) != len(bundle):
        raise RuntimeError("SCALE_NO_OWNED_MANIFEST")
    return case, rows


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
        evidence = verify_signed_export_artifact(
            manifest, data, kind="docx", verify_receipt=ctx.verify_receipt,
            expected_case_id=case, expected_brief_id=brief, expected_snapshot_hash=snapshot,
            expected_release_id=release["release_id"], expected_source_sha256=original_sha,
            expected_review_request_ids=[r["request_id"] for r in review],
            expected_review_sha256=hashlib.sha256(canonical(review).encode()).hexdigest(),
        )
        expected = ("Pièce" if os.environ["CASEPROOF_DEV_SCALE_LANG"] == "fr" else "Stuk") + " 99"
        if expected not in Document(io.BytesIO(data)).paragraphs[0].text:
            raise RuntimeError("SCALE_CORRECTED_TEXT_ABSENT")
        print("DEV_SCALE_SIGNED " + json.dumps({**evidence, "lang": os.environ["CASEPROOF_DEV_SCALE_LANG"],
              "scale": os.environ["CASEPROOF_DEV_SCALE_SIZE"], "commit": os.environ["GITHUB_SHA"]}), flush=True)
    finally:
        browser.close()


def main():
    lang, size = settings(os.environ)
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
    proc = _server_start()
    try:
        browser = WorkspaceBrowserAcceptance("", "")
        try:
            print("DEV_SCALE_INTAKE_STARTED", flush=True)
            case, rows = _browser_intake(browser, bundle, org, run, key, str(owner.user_id))
        finally:
            browser.close()
        print("DEV_SCALE_INTAKE_COMPLETE", flush=True)
        token = owner.access_token
        base = f"/v2/matters/{case}/briefs/{rows[0]['version_id']}/dossier"
        scan = rows[3]
        json_request(token, "POST", f"/dev/live/matters/{case}/sources/{scan['document_id']}/{scan['version_id']}/ingest?request_id={uuid4()}")
        print("DEV_SCALE_STAGE INTAKE_OCR_INGESTED", flush=True)
        before = json_request(token, "GET", base)
        body = confirmation(before["bundle_signature"], str(uuid4()), rows[2]["version_id"], scan["version_id"], fixture=fixture)
        json_request(token, "POST", base + "/confirmation", complete_bindings(body, rows, fixture))
        print("DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED", flush=True)
        report = json_request(token, "GET", base)
        check_scale_report(report, rows, size)
        if (report["findings"][1]["ocr_uncertainty"] != "requires_human_confirmation"
                or not report["findings"][1]["ocr_crop"]):
            raise RuntimeError("DEV_SCALE_SCAN_NOT_EXERCISED")
        print("DEV_SCALE_OCR_CHECKED", flush=True)
        correction_acceptance(token, sessions, signin, credentials, case, base, report, bundle, rows, proc,
                              fixture=fixture, scale=size)
    except Exception as exc:
        raw_msg = str(exc).upper()
        if (
            raw_msg.startswith(("DEV_SCALE_", "SCALE_", "DOSSIER_", "CORRECTION_", "PROTECTED_"))
            and re.fullmatch(r"[A-Z0-9_:-]{1,80}", raw_msg)
        ):
            token_msg = raw_msg
        else:
            token_msg = re.sub(r"[^A-Z0-9_]", "_", type(exc).__name__.upper())[:80] or "ERROR"
        print("DEV_SCALE_ERROR " + token_msg, flush=True)
        raise
    finally:
        _server_stop(proc)
