"""Bound the visual worker response to the requested document and page."""
import base64
import hashlib
import json

import pytest

from infrastructure.parsers.pdf_ocr import OCRUnavailable
from infrastructure.parsers.remote_ocr_client import RemotePDFOCR


@pytest.mark.parametrize("change", ["none", "page", "source", "crop", "context", "representation"])
def test_visual_worker_binding(monkeypatch, change):
    pdf = b"%PDF-1.7 synthetic"
    digest = hashlib.sha256(pdf).hexdigest()
    crop = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    binding = {"page_number": 1, "original_sha256": digest, "representation_id": "a" * 64}
    region = {**binding, "crop_base64": base64.b64encode(crop).decode(),
              "crop_sha256": hashlib.sha256(crop).hexdigest()}
    report = {**binding, "schema": "caseproof.visual-page.v2", "regions": [region],
              "processed_words": 1, "complete": True, "page_context": dict(region)}
    if change == "page":
        report["page_number"] = 2
    elif change == "source":
        region["original_sha256"] = "0" * 64
    elif change == "crop":
        region["crop_sha256"] = "0" * 64
    elif change == "context":
        report["page_context"]["page_number"] = 2
    elif change == "representation":
        region["representation_id"] = "b" * 64

    def post(self, path, payload, limit):
        assert path == "/v1/ocr/visual"
        assert payload["original_sha256"] == digest
        return 200, {"content-type": "application/json"}, json.dumps(report).encode()

    monkeypatch.setattr(RemotePDFOCR, "_post", post)
    client = RemotePDFOCR("http://ocr-worker:8001", "x" * 48)
    if change == "none":
        assert client.inspect(pdf, original_sha256=digest, page_number=1) == report
    else:
        with pytest.raises(OCRUnavailable):
            client.inspect(pdf, original_sha256=digest, page_number=1)
