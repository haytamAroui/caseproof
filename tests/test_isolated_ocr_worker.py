"""Tests for isolated OCR worker service, egress guard, and RemotePDFOCR client."""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from application.capacity_envelope import MAX_BASE64_CHARS
from apps.ocr_worker.server import (
    MAX_REQUEST_BODY_BYTES,
    TOKEN_HEADER,
    assert_no_default_route,
    create_ocr_worker_app,
)
from infrastructure.parsers.pdf_ocr import OCRPage, OCRUnavailable, OCRWord
from infrastructure.parsers.pdf_source_crop import CropBox, crop_scanned_pdf, render_pdf_page
from infrastructure.parsers.remote_ocr_client import RemotePDFOCR, validate_ocr_worker_url
from packages.evidence_kernel.domain.source_versions import SourceVersion

WORKER_TOKEN = "w" * 40


def _minimal_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _minimal_png(width: int = 10, height: int = 10) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def _sample_ocr_page(doc_id: str, ver_id: str, sha: str, page_number: int) -> OCRPage:
    return OCRPage(
        source_document_id=doc_id,
        source_version_id=ver_id,
        original_sha256=sha,
        page_number=page_number,
        image_sha256="a" * 64,
        image_width_px=100,
        image_height_px=120,
        image_dpi=150,
        content="Article 1234",
        words=(
            OCRWord("Article", 10, 10, 30, 12, "95.0"),
            OCRWord("1234", 45, 10, 25, 12, "92.5"),
        ),
    )


def test_assert_no_default_route_ipv4_and_ipv6(tmp_path: Path) -> None:
    clean_v4 = tmp_path / "route_clean"
    clean_v4.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "eth0\t00141D1D\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n",
        encoding="utf-8",
    )
    clean_v6 = tmp_path / "route6_clean"
    clean_v6.write_text(
        "fe800000000000000000000000000000 40 00000000000000000000000000000000 00 00000000000000000000000000000000 00000100 00000001 00000000 00000001 eth0\n",
        encoding="utf-8",
    )
    assert_no_default_route(ipv4_route_path=clean_v4, ipv6_route_path=clean_v6)

    bad_v4 = tmp_path / "route_bad"
    bad_v4.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t010011AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="ocr_egress_isolation_not_enforced"):
        assert_no_default_route(ipv4_route_path=bad_v4, ipv6_route_path=clean_v6)

    bad_v6 = tmp_path / "route6_bad"
    bad_v6.write_text(
        "00000000000000000000000000000000 00 00000000000000000000000000000000 00 fe800000000000000000000000000001 00000400 00000001 00000000 00000003 eth0\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="ocr_egress_isolation_not_enforced"):
        assert_no_default_route(ipv4_route_path=clean_v4, ipv6_route_path=bad_v6)

    missing_v4 = tmp_path / "absent"
    with pytest.raises(RuntimeError, match="ocr_egress_isolation_unverifiable"):
        assert_no_default_route(ipv4_route_path=missing_v4)


def test_assert_no_default_route_fails_closed_off_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apps.ocr_worker.server.sys.platform", "win32")
    with pytest.raises(RuntimeError, match="ocr_egress_isolation_unverifiable"):
        assert_no_default_route()


def test_worker_startup_refuses_weak_token_or_unenforced_egress() -> None:
    with pytest.raises(ValueError, match="CASEPROOF_OCR_WORKER_TOKEN"):
        create_ocr_worker_app(token="short", egress_check=lambda: None)
    with pytest.raises(ValueError, match="CASEPROOF_OCR_WORKER_TOKEN"):
        create_ocr_worker_app(token="sb_secret_" + "a" * 32, egress_check=lambda: None)

    def fail_egress() -> None:
        raise RuntimeError("ocr_egress_isolation_not_enforced")

    with pytest.raises(RuntimeError, match="ocr_egress_isolation_not_enforced"):
        create_ocr_worker_app(token=WORKER_TOKEN, egress_check=fail_egress)


def test_worker_endpoints_auth_bounds_hash_and_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    egress_ok = True

    def check_egress() -> None:
        if not egress_ok:
            raise RuntimeError("ocr_egress_isolation_not_enforced")

    monkeypatch.setattr("apps.ocr_worker.server.shutil.which", lambda name: f"/usr/bin/{name}")
    pdf = _minimal_pdf()
    sha = hashlib.sha256(pdf).hexdigest()
    png = _minimal_png(12, 16)

    app = create_ocr_worker_app(
        token=WORKER_TOKEN,
        egress_check=check_egress,
        recognize_fn=lambda _raw, **kw: _sample_ocr_page(
            kw["document_id"], kw["version_id"], kw["original_sha256"], kw["page_number"]
        ),
        rasterize_fn=lambda _raw, _page: (png, 12, 16),
    )
    client = TestClient(app)

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "egress": "denied_no_default_route"}
    assert health.headers["cache-control"] == "no-store"
    assert health.headers["x-content-type-options"] == "nosniff"

    payload = {
        "document_id": "doc-1",
        "version_id": "ver-1",
        "original_sha256": sha,
        "page_number": 1,
        "languages": ["fr", "nl"],
        "pdf_base64": base64.b64encode(pdf).decode("ascii"),
    }
    assert client.post("/v1/ocr/recognize", json=payload).status_code == 403
    assert client.post("/v1/ocr/recognize", json=payload, headers={TOKEN_HEADER: "wrong"}).status_code == 403

    bad_sha = dict(payload, original_sha256="0" * 64)
    resp_bad = client.post("/v1/ocr/recognize", json=bad_sha, headers={TOKEN_HEADER: WORKER_TOKEN})
    assert resp_bad.status_code == 422
    assert resp_bad.json() == {"error": "ocr_sha256_mismatch"}

    ok = client.post("/v1/ocr/recognize", json=payload, headers={TOKEN_HEADER: WORKER_TOKEN})
    assert ok.status_code == 200
    assert ok.json()["source_document_id"] == "doc-1"
    assert len(ok.json()["words"]) == 2

    rast_payload = {"original_sha256": sha, "page_number": 1, "pdf_base64": payload["pdf_base64"]}
    rast = client.post("/v1/ocr/rasterize", json=rast_payload, headers={TOKEN_HEADER: WORKER_TOKEN})
    assert rast.status_code == 200
    assert rast.content == png
    assert rast.headers["x-caseproof-image-width"] == "12"
    assert rast.headers["x-caseproof-image-height"] == "16"
    assert rast.headers["x-caseproof-image-sha256"] == hashlib.sha256(png).hexdigest()

    # Stream size limit check
    assert MAX_REQUEST_BODY_BYTES == MAX_BASE64_CHARS + 16_384
    with monkeypatch.context() as mp:
        mp.setattr("apps.ocr_worker.server.MAX_REQUEST_BODY_BYTES", 1024)
        oversized = client.post(
            "/v1/ocr/rasterize",
            content=b"x" * 1025,
            headers={TOKEN_HEADER: WORKER_TOKEN, "content-type": "application/json"},
        )
    assert oversized.status_code == 413
    assert oversized.json() == {"error": "ocr_payload_too_large"}

    # Runtime egress degradation fails closed
    egress_ok = False
    assert client.get("/healthz").status_code == 503
    assert client.post("/v1/ocr/recognize", json=payload, headers={TOKEN_HEADER: WORKER_TOKEN}).status_code == 503


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "ftp://ocr-worker:8001",
        "http://user:pass@ocr-worker:8001",
        "http://ocr-worker:8001/v1",
        "http://ocr-worker:8001?x=1",
        "http://93.184.215.14:8001",
        "http://8.8.8.8:8001",
        "https://api.openai.com",
        "https://example.com:8443",
        "http://0.0.0.0:8001",
    ],
)
def test_remote_ocr_url_rejects_public_or_malformed_targets(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_ocr_worker_url(bad_url)


@pytest.mark.parametrize(
    "good_url,expected",
    [
        ("http://ocr-worker:8001", ("http", "ocr-worker", 8001)),
        ("http://127.0.0.1:8001", ("http", "127.0.0.1", 8001)),
        ("http://172.29.20.10:8001", ("http", "172.29.20.10", 8001)),
        ("https://ocr.caseproof.internal", ("https", "ocr.caseproof.internal", 443)),
        ("http://ocr-worker.local:9000/", ("http", "ocr-worker.local", 9000)),
    ],
)
def test_remote_ocr_url_accepts_internal_targets(good_url: str, expected: tuple[str, str, int]) -> None:
    assert validate_ocr_worker_url(good_url) == expected


def test_remote_pdf_ocr_validates_bindings_and_never_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = _minimal_pdf()
    sha = hashlib.sha256(pdf).hexdigest()
    source = SourceVersion("doc-1", "ver-1", sha, pdf, datetime.now(UTC), "application/pdf")
    png = _minimal_png(10, 10)
    responses: list[tuple[int, dict[str, str], bytes]] = []

    class FakeResp:
        def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.status = status
            self._headers = headers
            self._body = body

        def getheaders(self) -> list[tuple[str, str]]:
            return list(self._headers.items())

        def read(self, _n: int = -1) -> bytes:
            return self._body

    class FakeConn:
        def __init__(self, _host: str, _port: int, timeout: float = 35.0) -> None:
            del timeout

        def request(self, _method: str, _path: str, body: bytes | None = None, headers: object = None) -> None:
            del body, headers

        def getresponse(self) -> FakeResp:
            st, hd, bd = responses.pop(0)
            return FakeResp(st, hd, bd)

        def close(self) -> None:
            pass

    monkeypatch.setattr(http.client, "HTTPConnection", FakeConn)
    client = RemotePDFOCR("http://ocr-worker:8001", WORKER_TOKEN)

    valid_json = {
        "source_document_id": "doc-1",
        "source_version_id": "ver-1",
        "original_sha256": sha,
        "page_number": 1,
        "image_sha256": "b" * 64,
        "image_width_px": 100,
        "image_height_px": 120,
        "image_dpi": 150,
        "content": "Article 1234",
        "words": [{"text": "Article", "left": 10, "top": 10, "width": 30, "height": 12, "confidence": "90.0"}],
        "status": "draft_requires_human_review",
        "engine": "poppler+tesseract-tsv-v1",
        "coordinate_basis": "raster_pixels_top_left_150dpi",
    }
    responses.append((200, {"Content-Type": "application/json"}, json.dumps(valid_json).encode()))
    page = client.recognize(source, page_number=1, languages=("fr",))
    assert page.content == "Article 1234"
    assert page.words == (OCRWord("Article", 10, 10, 30, 12, "90.0"),)

    # Tampered original_sha256 must fail closed
    tampered = dict(valid_json, original_sha256="f" * 64)
    responses.append((200, {"Content-Type": "application/json"}, json.dumps(tampered).encode()))
    with pytest.raises(OCRUnavailable, match="ocr_worker_binding_mismatch"):
        client.recognize(source, page_number=1, languages=("fr",))

    # HTTP error fails closed without invoking local binaries
    responses.append((503, {"Content-Type": "application/json"}, b'{"error":"down"}'))
    with pytest.raises(OCRUnavailable, match="ocr_worker_rejected_or_failed"):
        client.recognize(source, page_number=1, languages=("fr",))

    # Valid rasterize roundtrip
    responses.append((
        200,
        {
            "Content-Type": "image/png",
            "X-CaseProof-Image-Width": "10",
            "X-CaseProof-Image-Height": "10",
            "X-CaseProof-Image-SHA256": hashlib.sha256(png).hexdigest(),
        },
        png,
    ))
    assert client.rasterize_page(pdf, page_number=1) == (png, 10, 10)

    # Bad PNG digest fails closed
    responses.append((
        200,
        {
            "Content-Type": "image/png",
            "X-CaseProof-Image-Width": "10",
            "X-CaseProof-Image-Height": "10",
            "X-CaseProof-Image-SHA256": "0" * 64,
        },
        png,
    ))
    with pytest.raises(OCRUnavailable, match="ocr_worker_image_digest_mismatch"):
        client.rasterize_page(pdf, page_number=1)


def test_crop_and_render_use_optional_remote_rasterizer_hook() -> None:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color=(255, 255, 255)).save(buf, format="PNG")
    real_png = buf.getvalue()
    calls: list[int] = []

    def fake_rasterizer(_data: bytes, page_number: int) -> tuple[bytes, int, int]:
        calls.append(page_number)
        return real_png, 20, 20

    cropped = crop_scanned_pdf(
        b"%PDF-1.4 fake", page_number=2, box=CropBox(0, 0, 10, 10), rasterizer=fake_rasterizer
    )
    rendered = render_pdf_page(b"%PDF-1.4 fake", page_number=3, rasterizer=fake_rasterizer)
    assert cropped[:8] == b"\x89PNG\r\n\x1a\n"
    assert rendered[:8] == b"\x89PNG\r\n\x1a\n"
    assert calls == [2, 3]
