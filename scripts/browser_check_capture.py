"""Capture the browser's real /checks response without a second verification or durable payload logging."""
from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page


def capture_checks(page: Page, *, origin: str, case: str, click: Callable[[], None]) -> tuple[str, str, dict[str, Any]]:
    base = f"{origin}/v2/matters/{case}/briefs/"
    target = re.compile(re.escape(base) + r"[0-9a-f-]{36}/dossier/checks\Z")
    observed: list[tuple[str, str, dict[str, Any]] | None] = []
    cdp = page.context.new_cdp_session(page)

    def intercept(event: dict[str, Any]) -> None:
        req, rid = event["request"], {"requestId": event["requestId"]}
        try:
            if req["method"] != "POST" or not target.fullmatch(req["url"]):
                return
            body = None
            if event.get("responseStatusCode") == 200:
                data = cdp.send("Fetch.getResponseBody", rid)
                raw = base64.b64decode(data["body"]) if data["base64Encoded"] else data["body"]
                body = json.loads(raw)
            observed.append(("POST", req["url"], body) if isinstance(body, dict) else None)
        except (ValueError, KeyError, TypeError, PlaywrightError):
            observed.append(None)
        finally:
            cdp.send("Fetch.continueRequest", rid)

    try:
        cdp.on("Fetch.requestPaused", intercept)
        cdp.send("Fetch.enable", {"patterns": [{"urlPattern": base + "*/dossier/checks", "requestStage": "Response"}]})
        with page.expect_response(lambda r: r.request.method == "POST" and bool(target.fullmatch(r.url)), timeout=90_000):
            click()
        if len(observed) != 1 or observed[0] is None:
            raise ValueError("missing or ambiguous browser POST report")
        return observed[0]
    finally:
        cdp.detach()
