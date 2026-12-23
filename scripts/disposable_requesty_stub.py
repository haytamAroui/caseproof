"""CI-only disposable HTTPS stub for router.eu.requesty.ai (zero paid external AI calls).

Runs exclusively on the isolated Docker internal network inside
scripts/packaged_disposable.py with an ephemeral self-signed SAN certificate.
Never logs API keys, Authorization headers, or document contents.
"""
from __future__ import annotations

import json
import os
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_STATE_LOCK = threading.Lock()
_STATE_DIR = Path(os.environ.get("CASEPROOF_STUB_STATE_DIR", "/stub-state"))
_STATE_FILE = _STATE_DIR / "state.json"
_FAIL_NEXT_FILE = _STATE_DIR / "fail_next"

_PASS1_MODE = "luna_pass1_inventory_v1"
_PASS2_MODE = "luna_pass2_omission_sweep_v1"


def _load_state() -> dict[str, Any]:
    if _STATE_FILE.is_file():
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    return {
        "total_calls": 0,
        "luna_pass1_calls": 0,
        "luna_pass2_calls": 0,
        "decision1_calls": 0,
        "error_calls": 0,
        "calls": [],
    }


def _save_state(state: dict[str, Any]) -> None:
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(_STATE_FILE)


def _consume_fail_next() -> bool:
    if not _FAIL_NEXT_FILE.is_file():
        return False
    try:
        remaining = int(_FAIL_NEXT_FILE.read_text(encoding="utf-8").strip() or "0")
    except ValueError:
        remaining = 0
    if remaining <= 0:
        _FAIL_NEXT_FILE.unlink(missing_ok=True)
        return False
    if remaining == 1:
        _FAIL_NEXT_FILE.unlink(missing_ok=True)
    else:
        _FAIL_NEXT_FILE.write_text(str(remaining - 1), encoding="utf-8")
    return True


def _luna_response(body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    messages = body.get("messages") or []
    user_raw = messages[1].get("content", "{}") if len(messages) > 1 else "{}"
    data = json.loads(user_raw)
    mode = data.get("mode", "")
    paragraphs = data.get("paragraphs") or []
    claims: list[dict[str, Any]] = []
    stage = "luna_pass1" if mode == _PASS1_MODE else "luna_pass2"
    if mode == _PASS1_MODE:
        for para in paragraphs:
            text = str(para.get("text", ""))
            ordinal = para.get("ordinal")
            if "Pièce 1" in text:
                claims.append(
                    {
                        "paragraph_ordinal": ordinal,
                        "exact_quote": text,
                        "invoked_reference_raw": "Pièce 1",
                        "claim_kind": "quantified",
                    }
                )
            elif "Pièce 2" in text:
                claims.append(
                    {
                        "paragraph_ordinal": ordinal,
                        "exact_quote": text,
                        "invoked_reference_raw": "Pièce 2",
                        "claim_kind": "quantified",
                    }
                )
            elif "Article 8.5" in text:
                claims.append(
                    {
                        "paragraph_ordinal": ordinal,
                        "exact_quote": text,
                        "invoked_reference_raw": "Article 8.5 du Code civil",
                        "claim_kind": "legal_reasoning",
                    }
                )
    elif mode == _PASS2_MODE:
        for para in paragraphs:
            already = para.get("already_extracted_quotes") or []
            text = str(para.get("text", ""))
            if not already and len(text.strip()) >= 25:
                claims.append(
                    {
                        "paragraph_ordinal": para.get("ordinal"),
                        "exact_quote": text,
                        "invoked_reference_raw": None,
                        "claim_kind": "factual",
                    }
                )
    return stage, {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"claims": claims}, ensure_ascii=False),
                },
            }
        ]
    }


def _decision1_response(body: dict[str, Any]) -> dict[str, Any]:
    state = body.get("state") or {}
    source_options = state.get("source_options") or {}
    anchor_key = next(iter(source_options), "none")
    serialized = json.dumps(state, ensure_ascii=False)
    # Trigger a real Tier-1 FAIL vs Decision-1 disagreement probe on Art. 8.5,
    # and a grounded warning on the exhibit claim.
    finding = "no_issue_suggested" if "Article 8.5" in serialized else "possibly_unsupported"
    if anchor_key == "none":
        finding = "insufficient_context"
    answers = {
        "finding": {"type": "choice", "choice": finding},
        "anchor": {"type": "choice", "choice": anchor_key},
        "direct_evidence": {"type": "choice", "choice": anchor_key},
    }
    # Answer only the rubric actually requested. In v6 a missing category
    # invalidates the response; a clear or an abstention is not an adverse risk.
    if "semantic_risk_category" in body["questions"]:
        category = "other_mismatch" if finding == "possibly_unsupported" else "none_detected"
        answers["semantic_risk_category"] = {"type": "choice", "choice": category}
    return {"answers": answers}


class StubHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _reply(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(min(length, 65_536))
        body = json.loads(raw.decode("utf-8")) if raw else {}
        with _STATE_LOCK:
            state = _load_state()
            state["total_calls"] += 1
            if _consume_fail_next():
                state["error_calls"] += 1
                state["calls"].append({"path": self.path, "status": 503})
                _save_state(state)
                self._reply(503, {"error": "simulated_provider_outage"})
                return
            if self.path == "/v1/chat/completions":
                stage, payload = _luna_response(body)
                state[f"{stage}_calls"] += 1
                state["calls"].append({"path": self.path, "stage": stage, "status": 200})
                _save_state(state)
                self._reply(200, payload)
                return
            if self.path == "/v1/systemone":
                payload = _decision1_response(body)
                state["decision1_calls"] += 1
                state["calls"].append({"path": self.path, "stage": "decision1", "status": 200})
                _save_state(state)
                self._reply(200, payload)
                return
            state["calls"].append({"path": self.path, "status": 404})
            _save_state(state)
            self._reply(404, {"error": "not_found"})


def main() -> None:
    cert = os.environ.get("CASEPROOF_STUB_TLS_CERT", "/tls.crt")
    key = os.environ.get("CASEPROOF_STUB_TLS_KEY", "/tls.key")
    port = int(os.environ.get("CASEPROOF_STUB_PORT", "443"))
    with _STATE_LOCK:
        _save_state(_load_state())
    server = ThreadingHTTPServer(("0.0.0.0", port), StubHandler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=cert, keyfile=key)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
