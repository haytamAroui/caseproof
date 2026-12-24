"""Run using the pinned Chromium in packaged-disposable CI, with synthetic loopback traffic only."""
import json
import os
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.sync_api import sync_playwright

from scripts.packaged_dossier_probe import _selected_disposition

pytestmark = pytest.mark.skipif(
    os.environ.get("CASEPROOF_PACKAGED_BROWSER_REGRESSION") != "1",
    reason="This test runs in the packaged Chromium workflow",
)
CASE, BRIEF, SNAP = "case", "brief", "b" * 64
ITEM = "lclaim-" + "c" * 32
BASE = f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/snapshots/{SNAP}/deep-review"
ADVICE = f"{BASE}/claims/{ITEM}/model-advisory"


@pytest.mark.parametrize(("kind", "verdict", "drift"), [
    ("law", "no_issue_suggested", False),
    ("exhibit", "possibly_unsupported", False),
    ("exhibit", "possibly_unsupported", True),
])
def test_one_actual_selected_post_survives_immediate_document_navigation(kind, verdict, drift):
    seen: Counter[tuple[str, str]] = Counter()
    consent = json.dumps({"queue_item_id": ITEM})
    stale = ADVICE.replace(SNAP, "d" * 64)
    html = f"""<button id="review">Review</button><script>
    review.onclick = async () => {{
      await fetch('{ADVICE}');  // capability/read noise is not a decision
      await fetch('{BASE}/consent', {{method:'POST', headers:{{'Content-Type':'application/json'}},
        body:{json.dumps(consent)}}});
      await fetch('{stale}', {{method:'POST'}});  // other revision: must be ignored
      const result = await fetch('{ADVICE}', {{method:'POST'}});
      await result.json();
      location.replace('/after');
    }};
    </script>"""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def send(self, code, payload, media):
            self.send_response(code)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            seen["GET", self.path] += 1
            if self.path in ("/", "/after"):
                self.send(200, (html if self.path == "/" else "Done").encode(), "text/html")
            else:
                self.send(200, b"{}", "application/json")

        def do_POST(self):
            seen["POST", self.path] += 1
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            envelope = {"schema": "caseproof-selected-claim-advisory-v1",
                        "case_id": CASE, "brief_id": BRIEF, "snapshot_hash": SNAP,
                        "queue_item_id": "wrong" if drift else ITEM,
                        "tier1_override_permitted": False, "source_kind": kind,
                        "advisory": {"state": "advisory_only", "disposition": verdict}}
            if kind == "law":
                envelope["advisory"] = {"state": "advisory_only", "advisory": {"disposition": verdict}}
            self.send(200, json.dumps(envelope).encode(), "application/json")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            with sync_playwright() as runtime:
                browser = runtime.chromium.launch(channel=os.getenv("CASEPROOF_TEST_CHROMIUM_CHANNEL"))
                page = browser.new_page()
                page.goto(origin)
                def review():
                    return _selected_disposition(page, origin=origin, case=CASE, brief=BRIEF,
                                                 snapshot=SNAP, source_kind=kind,
                                                 click=page.get_by_role("button", name="Review").click)
                if drift:
                    with pytest.raises(RuntimeError, match="revision-bound"):
                        review()
                else:
                    assert review() == verdict
                page.wait_for_url(origin + "/after")
                browser.close()
        finally:
            server.shutdown()
    assert seen["POST", ADVICE] == seen["POST", BASE + "/consent"] == 1
    assert seen["GET", ADVICE] == seen["POST", stale] == 1


def test_f1_report_navigation_selects_review_not_export_for_same_snapshot():
    from scripts.workspace_browser_live import open_preserved_report

    prefix = f"/workspace/matters/{CASE}"
    target = f"{prefix}/briefs/{BRIEF}?snapshot={SNAP}"
    export = f"{prefix}/exports?brief={BRIEF}&snapshot={SNAP}"
    other = f"{prefix}/briefs/{BRIEF}?snapshot={'e' * 64}"
    html = f"<a href='{target}'>Open preserved report</a><a href='{export}'>Reviewed exports</a><a href='{other}'>Other report</a>"
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel=os.getenv("CASEPROOF_TEST_CHROMIUM_CHANNEL"))
        try:
            page = browser.new_page()
            origin = "http://127.0.0.1:8765"
            visited = []

            def route(request):
                path = request.request.url.removeprefix(origin)
                visited.append(path)
                request.fulfill(status=200, content_type="text/html", body=(
                    html if path == "/catalog" else "<h1>Review the evidence</h1>" if path == target
                    else "<h1>Incorrect destination</h1>"))

            page.route(origin + "/**", route)
            page.goto(origin + "/catalog")
            assert page.locator(f'a[href$="snapshot={SNAP}"]').count() == 2
            open_preserved_report(page, CASE, SNAP)
            assert page.url == origin + target
            assert visited == ["/catalog", target]
        finally:
            browser.close()
