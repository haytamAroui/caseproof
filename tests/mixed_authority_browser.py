"""Opt-in local browser acceptance for built frontend; no credentials or provider requests.

Build frontend/dist; run: pytest -q tests/mixed_authority_browser.py
Set CASEPROOF_QA_CHROMIUM to a known local Chromium executable if Playwright's own browser is absent.
The synthetic signed store replaces Supabase/Storage; all four collection checks use application code.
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
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

from tests.test_mixed_authority_dossier import mixed_workspace
from tests.test_statutory_review_bindings import QUOTES


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_real_local_browser_four_legal_collections(tmp_path, monkeypatch, language):
    s, app, original = mixed_workspace(tmp_path, monkeypatch, language)
    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    assert (dist / "index.html").is_file(), "Build the frontend used by this test first."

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
                        f"{host}/workspace/matters/{s.case}/briefs/{s.brief}?snapshot={s.snap}&lang={language}&view=legal"
                    )
                    page.get_by_role("button", name="Connect session").click()
                    # Check a federal finding from the real POST/read-back report in the same page;
                    # a mention in the Word or one of the three complementary panels is not enough.
                    law = page.locator("section[aria-labelledby=dossier-legal-heading]")
                    federal = law.locator("details").filter(has=page.locator("summary", has_text=QUOTES[language][0])).first
                    federal.locator(":scope > summary").click()
                    expect(federal.locator("mark")).to_have_text(QUOTES[language][1])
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
                    expect(checks).to_have_count(3)
                    checks.nth(0).click()
                    expect(vl).to_contain_text("reviewed-test-2021")
                    checks.nth(1).click()
                    expect(vl).to_contain_text(re.compile("Source NL requise|Een NL-bron is vereist"))
                    checks.nth(2).click()
                    expect(vl.locator('[aria-live="polite"]')).to_contain_text(
                        re.compile("Seul l’article entier|Alleen het volledige artikel")
                    )
                    expect(vl.locator('[aria-live="polite"] button')).to_have_count(0)
                    assert not escaped and s.serialized == original
                finally:
                    browser.close()
        finally:
            uv.should_exit = True
            thread.join(10)
            assert not thread.is_alive()
