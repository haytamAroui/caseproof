"""Opt-in local browser acceptance for built frontend; no credentials or provider requests.

Build frontend/dist; run: pytest -q tests/mixed_authority_browser.py
Set CASEPROOF_QA_CHROMIUM to a known local Chromium executable if Playwright's own browser is absent.
The synthetic signed store replaces only Supabase/Storage; the three inspection APIs have no mocks.
"""

import json
import os
import re
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import Header
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

from tests.test_mixed_authority_dossier import mixed_workspace


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_real_local_browser_three_legal_collections(tmp_path, monkeypatch, language):
    s, app, original = mixed_workspace(tmp_path, monkeypatch, language)
    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    assert (dist / "index.html").is_file(), "Build the frontend used by this test first."
    base = f"/v2/matters/{s.case}/briefs/{s.brief}/dossier"

    @app.get(base)
    def report(snapshot_hash: str, authorization: str = Header()):
        saved = s.frozen_report(authorization.removeprefix("Bearer "), s.case, s.brief, snapshot_hash)
        s.require_current_processing_scope(authorization.removeprefix("Bearer "), saved)
        return {
            "schema": "caseproof-dossier-v1",
            "case_id": s.case,
            "brief_id": s.brief,
            "snapshot_hash": snapshot_hash,
            "coverage": saved["coverage"],
            "findings": [],
        }

    @app.get(base + "/reviews")
    def empty_ledger(snapshot_hash: str, authorization: str = Header()):
        s.frozen_report(authorization.removeprefix("Bearer "), s.case, s.brief, snapshot_hash)
        return {
            "schema": "caseproof-review-ledger-v1",
            "case_id": s.case,
            "brief_id": s.brief,
            "snapshot_hash": s.snap,
            "decisions": [],
        }

    app.mount("/workspace/assets", StaticFiles(directory=dist / "assets"))

    @app.get("/workspace/{rest:path}")
    def shell(rest: str):
        return FileResponse(dist / "index.html")

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        host = f"http://127.0.0.1:{port}"
        uv = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=uv.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            end = time.monotonic() + 10
            while not uv.started and thread.is_alive() and time.monotonic() < end:
                time.sleep(0.02)
            assert uv.started
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CASEPROOF_QA_CHROMIUM") or None)
                try:
                    page = browser.new_page(accept_downloads=True)
                    escaped = []

                    def local_only(route):
                        if route.request.url.startswith(host + "/"):
                            return route.continue_()
                        escaped.append(route.request.url.split("/")[2])
                        return route.abort()

                    page.route("**/*", local_only)
                    page.add_init_script("window.caseproofSession = {getBearer: async () => 'fixture-token'}")
                    page.goto(
                        f"{host}/workspace/matters/{s.case}/briefs/{s.brief}?snapshot={s.snap}&lang={language}"
                    )
                    page.get_by_role("button", name="Connect session").click()
                    court = page.get_by_role(
                        "region", name=re.compile("Jurisprudence sélectionnée|Geselecteerde rechtspraak")
                    )
                    court.get_by_role("button").first.click()
                    expect(court).to_contain_text(s.packet.entries[0].citation.quotation)
                    with page.expect_download() as downloaded:
                        court.get_by_role(
                            "button", name=re.compile("Exporter cette revue|Deze beoordeling exporteren")
                        ).click()
                    selected = json.loads(downloaded.value.path().read_bytes())
                    assert selected["snapshot"] == s.snap
                    assert selected["rows"][0]["holding"] == "lawyer_review_required"
                    eu = page.get_by_role("region", name=re.compile("Références UE|EU-verwijzingen"))
                    eu.get_by_role("button").click()
                    expect(eu).to_contain_text("32016R0679")
                    vl = page.get_by_role("region", name="Vlaamse Codex")
                    vl.get_by_role(
                        "button",
                        name=re.compile("Voir les références régionales|Regionale verwijzingen bekijken"),
                    ).click()
                    checks = vl.get_by_role(
                        "button", name=re.compile("Vérifier cette référence|Deze verwijzing controleren")
                    )
                    expect(checks).to_have_count(2)
                    checks.nth(0).click()
                    expect(vl).to_contain_text("reviewed-test-2021")
                    checks.nth(1).click()
                    expect(vl).to_contain_text(re.compile("Source NL requise|Een NL-bron is vereist"))
                    assert not escaped and s.serialized == original
                finally:
                    browser.close()
        finally:
            uv.should_exit = True
            thread.join(10)
            assert not thread.is_alive()
