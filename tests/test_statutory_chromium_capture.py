"""Opt-in real Chromium + loopback HTTP. Proves the probe observes the original POST once (not DEV)."""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from scripts.browser_check_capture import capture_checks
from scripts.browser_review_metrics import independent_reports


@pytest.mark.skipif("CASEPROOF_TEST_CHROMIUM_PATH" not in os.environ, reason="opt-in local browser executable")
def test_real_chromium_captures_original_post_then_separate_frozen_get():
    from playwright.sync_api import sync_playwright

    case, brief, snapshot = "local-matter", "cccccccc-1111-2222-3333-444444444444", "1"*64
    path = f"/v2/matters/{case}/briefs/{brief}/dossier"
    mutations = []
    report = {"case_id": case, "brief_id": brief, "snapshot_hash": snapshot, "findings": [],
              "legal_check": {"corpus_pack_sha256": "0"*64, "rows": []}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def respond(self, ctype, data):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/":
                self.respond("text/html", f"""<button id="v">verify</button><script>
                    v.onclick=async()=>{{await fetch('{path}/checks', {{method:'POST'}}); location.hash='review';}}
                    </script>""".encode())
            elif self.path == path + "?snapshot_hash=" + snapshot:
                self.respond("application/json", json.dumps(report).encode())
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path != path + "/checks":
                self.send_error(404)
                return
            mutations.append("post")
            self.respond("application/json", json.dumps(report).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ["CASEPROOF_TEST_CHROMIUM_PATH"], headless=True,
                                         args=["--disable-background-networking"])
            try:
                page = browser.new_page()
                page.goto(origin)
                post = capture_checks(page, origin=origin, case=case, click=page.locator("#v").click)
                response = page.context.request.get(origin + path + "?snapshot_hash=" + snapshot)
                assert response.ok
                assert independent_reports([post, ("GET", response.url, response.json())],
                                           case, brief, snapshot) == report
                assert mutations == ["post"]
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        th.join(timeout=5)
