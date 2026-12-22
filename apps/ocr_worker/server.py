"""Isolated HTTP OCR worker running inside an OS-egress-denied container (SEC-06).

Exposes bounded /v1/ocr/recognize and /v1/ocr/rasterize endpoints authenticated
by a dedicated shared token. Refuses to start or execute OCR if any active IPv4
or IPv6 default route exists in the container network namespace.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pypdf import PdfReader

from application.capacity_envelope import MAX_BASE64_CHARS, MAX_PDF_PAGES
from apps.api.log_redaction import install_log_redaction
from infrastructure.parsers.pdf_ocr import (
    LANGUAGES,
    OCR_LIMIT,
    RASTER_DPI,
    OCRPage,
    OCRUnavailable,
    _worker_limits,
    parse_tsv,
)

MAX_REQUEST_BODY_BYTES = MAX_BASE64_CHARS + 16_384
MAX_RASTER_BYTES = 12 * 1024 * 1024
TOKEN_HEADER = "x-caseproof-ocr-token"


class RecognizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_id: str = Field(min_length=1, max_length=128)
    version_id: str = Field(min_length=1, max_length=128)
    original_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_number: int = Field(ge=1, le=MAX_PDF_PAGES)
    languages: list[str] = Field(min_length=1, max_length=3)
    pdf_base64: str = Field(min_length=4, max_length=MAX_REQUEST_BODY_BYTES)
    slice_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("languages")
    @classmethod
    def validate_languages(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values) or any(lang not in LANGUAGES for lang in values):
            raise ValueError("unsupported_ocr_languages")
        return values


class RasterizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    original_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_number: int = Field(ge=1, le=MAX_PDF_PAGES)
    pdf_base64: str = Field(min_length=4, max_length=MAX_REQUEST_BODY_BYTES)
    slice_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def _validate_worker_token(token: str) -> str:
    if (
        not isinstance(token, str)
        or not 32 <= len(token) <= 256
        or any(ch.isspace() for ch in token)
        or token.startswith(("sb_", "eyJ"))
    ):
        raise ValueError("dedicated CASEPROOF_OCR_WORKER_TOKEN (>=32 chars) required")
    return token


def assert_no_default_route(
    *,
    ipv4_route_path: Path | None = None,
    ipv6_route_path: Path | None = None,
) -> None:
    """Fail closed unless /proc/net/{route,ipv6_route} prove zero active default routes."""
    if ipv4_route_path is None:
        if sys.platform != "linux":
            raise RuntimeError("ocr_egress_isolation_unverifiable")
        ipv4_path = Path("/proc/net/route")
        ipv6_path: Path | None = Path("/proc/net/ipv6_route")
    else:
        ipv4_path = ipv4_route_path
        ipv6_path = ipv6_route_path

    try:
        ipv4_lines = ipv4_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise RuntimeError("ocr_egress_isolation_unverifiable") from None
    if not ipv4_lines:
        raise RuntimeError("ocr_egress_isolation_unverifiable")
    for line in ipv4_lines[1:]:
        parts = line.split()
        if not parts:
            continue
        if len(parts) < 8:
            raise RuntimeError("ocr_egress_isolation_unverifiable")
        destination, flags_hex, mask = parts[1], parts[3], parts[7]
        try:
            active = (int(flags_hex, 16) & 0x1) != 0
        except ValueError:
            raise RuntimeError("ocr_egress_isolation_unverifiable") from None
        if active and destination == "00000000" and mask == "00000000":
            raise RuntimeError("ocr_egress_isolation_not_enforced")

    if ipv6_path is not None and ipv6_path.exists():
        try:
            ipv6_lines = ipv6_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            raise RuntimeError("ocr_egress_isolation_unverifiable") from None
        for line in ipv6_lines:
            parts = line.split()
            if not parts:
                continue
            if len(parts) < 9:
                raise RuntimeError("ocr_egress_isolation_unverifiable")
            destination, prefix_len, flags_hex = parts[0], parts[1], parts[8]
            try:
                active = (int(flags_hex, 16) & 0x1) != 0
            except ValueError:
                raise RuntimeError("ocr_egress_isolation_unverifiable") from None
            if active and destination == "0" * 32 and prefix_len == "00":
                raise RuntimeError("ocr_egress_isolation_not_enforced")


def _run_worker_binary(command: list[str], *, timeout: int) -> None:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            check=False,
            preexec_fn=_worker_limits if sys.platform == "linux" else None,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise OCRUnavailable("ocr_binary_unavailable_or_timeout") from None
    if completed.returncode != 0:
        raise OCRUnavailable("ocr_external_process_failed_or_sandbox_denied")


def _decode_and_verify_pdf(
    pdf_base64: str,
    expected_sha256: str,
    page_number: int,
    *,
    slice_sha256: str | None = None,
) -> tuple[bytes, int]:
    try:
        raw = base64.b64decode(pdf_base64, validate=True)
    except (ValueError, binascii.Error):
        raise OCRUnavailable("ocr_invalid_pdf_base64") from None
    if not 0 < len(raw) <= OCR_LIMIT:
        raise OCRUnavailable("ocr_input_budget")
    if not raw.startswith(b"%PDF-"):
        raise OCRUnavailable("ocr_pdf_only")
    actual_sha = hashlib.sha256(raw).hexdigest()
    if slice_sha256 is not None:
        if actual_sha != slice_sha256:
            raise OCRUnavailable("ocr_slice_sha256_mismatch")
        try:
            reader = PdfReader(io.BytesIO(raw), strict=True)
            if reader.is_encrypted or len(reader.pages) != 1:
                raise OCRUnavailable("ocr_slice_must_be_single_page")
        except OCRUnavailable:
            raise
        except (ValueError, OSError):
            raise OCRUnavailable("ocr_pdf_unreadable") from None
        return raw, 1
    if actual_sha != expected_sha256:
        raise OCRUnavailable("ocr_sha256_mismatch")
    try:
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PDF_PAGES:
            raise OCRUnavailable("ocr_pdf_unsupported")
        if page_number > len(reader.pages):
            raise OCRUnavailable("ocr_missing_page")
    except OCRUnavailable:
        raise
    except (ValueError, OSError):
        raise OCRUnavailable("ocr_pdf_unreadable") from None
    return raw, page_number


def _rasterize_local(raw: bytes, page_number: int, root: Path) -> tuple[bytes, int, int, Path]:
    rasterizer = shutil.which("pdftoppm")
    if rasterizer is None:
        raise OCRUnavailable("ocr_binaries_not_installed")
    raw_pdf = root / "original.pdf"
    raw_pdf.write_bytes(raw)
    prefix = root / "page"
    _run_worker_binary(
        [
            rasterizer, "-f", str(page_number), "-l", str(page_number),
            "-singlefile", "-r", str(RASTER_DPI), "-png", str(raw_pdf), str(prefix),
        ],
        timeout=12,
    )
    png_path = root / "page.png"
    try:
        png = png_path.read_bytes()
    except OSError:
        raise OCRUnavailable("ocr_raster_missing") from None
    if not 24 <= len(png) <= MAX_RASTER_BYTES:
        raise OCRUnavailable("ocr_raster_budget")
    if png[:8] != bytes((137, 80, 78, 71, 13, 10, 26, 10)) or png[12:16] != b"IHDR":
        raise OCRUnavailable("ocr_png_invalid")
    width, height = struct.unpack(">II", png[16:24])
    if not (0 < width <= 5000 and 0 < height <= 6500):
        raise OCRUnavailable("ocr_image_dimensions")
    return png, width, height, png_path


def _recognize_local(
    raw: bytes,
    *,
    document_id: str,
    version_id: str,
    original_sha256: str,
    page_number: int,
    languages: tuple[str, ...],
    raster_page_number: int | None = None,
) -> OCRPage:
    recognizer = shutil.which("tesseract")
    if recognizer is None:
        raise OCRUnavailable("ocr_binaries_not_installed")
    effective_page = raster_page_number if raster_page_number is not None else page_number
    with tempfile.TemporaryDirectory(prefix="caseproof-ocr-worker-") as workspace:
        root = Path(workspace)
        png, width, height, png_path = _rasterize_local(raw, effective_page, root)
        output = root / "page"
        _run_worker_binary(
            [
                recognizer, str(png_path), str(output),
                "-l", "+".join(LANGUAGES[lang] for lang in languages), "tsv",
            ],
            timeout=20,
        )
        try:
            tsv = (root / "page.tsv").read_bytes()
        except OSError:
            raise OCRUnavailable("ocr_tsv_missing") from None
    words = parse_tsv(tsv, width=width, height=height)
    if not words:
        raise OCRUnavailable("ocr_no_recognizable_text")
    contents = " ".join(word.text for word in words)
    if len(contents) > 300_000:
        raise OCRUnavailable("ocr_text_budget")
    return OCRPage(
        source_document_id=document_id,
        source_version_id=version_id,
        original_sha256=original_sha256,
        page_number=page_number,
        image_sha256=hashlib.sha256(png).hexdigest(),
        image_width_px=width,
        image_height_px=height,
        image_dpi=RASTER_DPI,
        content=contents,
        words=words,
    )


async def _read_bounded_body(request: Request) -> bytes | None:
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_REQUEST_BODY_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def create_ocr_worker_app(
    *,
    token: str,
    previous_tokens: Sequence[str] = (),
    egress_check: Callable[[], None] = assert_no_default_route,
    recognize_fn: Callable[..., OCRPage] | None = None,
    rasterize_fn: Callable[[bytes, int], tuple[bytes, int, int]] | None = None,
) -> FastAPI:
    """Construct the isolated OCR worker ASGI app, failing closed without egress denial."""
    validated_token = _validate_worker_token(token)
    validated_previous = tuple(_validate_worker_token(prev) for prev in previous_tokens)
    valid_tokens = (validated_token, *validated_previous)
    egress_check()
    install_log_redaction()
    app = FastAPI(title="CaseProof Isolated OCR Worker", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    def _authorized(request: Request) -> bool:
        supplied = request.headers.get(TOKEN_HEADER, "")
        return bool(supplied) and any(hmac.compare_digest(supplied, tok) for tok in valid_tokens)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> JSONResponse:
        try:
            egress_check()
        except RuntimeError:
            return JSONResponse({"error": "ocr_worker_unready"}, status_code=503)
        if shutil.which("pdftoppm") is None or shutil.which("tesseract") is None:
            return JSONResponse({"error": "ocr_worker_unready"}, status_code=503)
        return JSONResponse({"status": "ok", "egress": "denied_no_default_route"})

    @app.post("/v1/ocr/recognize")
    async def recognize(request: Request) -> JSONResponse:
        if not _authorized(request):
            return JSONResponse({"error": "ocr_token_required"}, status_code=403)
        body = await _read_bounded_body(request)
        if body is None:
            return JSONResponse({"error": "ocr_payload_too_large"}, status_code=413)
        try:
            payload = RecognizeRequest.model_validate_json(body)
        except ValidationError:
            return JSONResponse({"error": "invalid_request"}, status_code=422)
        try:
            egress_check()
        except RuntimeError:
            return JSONResponse({"error": "ocr_worker_unready"}, status_code=503)
        try:
            raw, effective_page = _decode_and_verify_pdf(
                payload.pdf_base64,
                payload.original_sha256,
                payload.page_number,
                slice_sha256=payload.slice_sha256,
            )
            handler = recognize_fn or _recognize_local
            kwargs: dict[str, Any] = {
                "document_id": payload.document_id,
                "version_id": payload.version_id,
                "original_sha256": payload.original_sha256,
                "page_number": payload.page_number,
                "languages": tuple(payload.languages),
            }
            if handler is _recognize_local:
                kwargs["raster_page_number"] = effective_page
            page = handler(raw, **kwargs)
        except OCRUnavailable as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        return JSONResponse(asdict(page))

    @app.post("/v1/ocr/visual")
    async def visual(request: Request) -> Response:
        if not _authorized(request):
            return JSONResponse({"error": "ocr_token_required"}, status_code=403)
        body = await _read_bounded_body(request)
        if body is None:
            return JSONResponse({"error": "ocr_payload_too_large"}, status_code=413)
        try:
            payload = RasterizeRequest.model_validate_json(body)
        except ValidationError:
            return JSONResponse({"error": "invalid_request"}, status_code=422)
        try:
            egress_check()
        except RuntimeError:
            return JSONResponse({"error": "ocr_worker_unready"}, status_code=503)
        try:
            raw, effective_page = _decode_and_verify_pdf(
                payload.pdf_base64,
                payload.original_sha256,
                payload.page_number,
                slice_sha256=payload.slice_sha256,
            )
            from infrastructure.parsers.pdf_visual_fidelity import PDFVisualFidelity

            def isolated_binary(command: list[str], *, timeout: int) -> None:
                if Path(command[0]).name not in {"pdftoppm", "pdftotext", "tesseract"}:
                    raise OCRUnavailable("ocr_binary_denied")
                try:
                    egress_check()
                except RuntimeError:
                    raise OCRUnavailable("ocr_worker_unready") from None
                _run_worker_binary(command, timeout=timeout)

            visual_sha = payload.slice_sha256 if payload.slice_sha256 is not None else payload.original_sha256
            page = PDFVisualFidelity(run_binary=isolated_binary).inspect(
                raw,
                original_sha256=visual_sha,
                page_number=effective_page,
                original_sha256_override=payload.original_sha256 if payload.slice_sha256 is not None else None,
                page_number_override=payload.page_number if payload.slice_sha256 is not None else None,
            )
            response = JSONResponse(page)
            if len(response.body) > 24 * 1024 * 1024:
                raise OCRUnavailable("visual_response_budget")
            return response
        except (OCRUnavailable, ValueError, OSError):
            return JSONResponse({"error": "visual_unavailable"}, status_code=422)

    @app.post("/v1/ocr/rasterize")
    async def rasterize(request: Request) -> Response:
        if not _authorized(request):
            return JSONResponse({"error": "ocr_token_required"}, status_code=403)
        body = await _read_bounded_body(request)
        if body is None:
            return JSONResponse({"error": "ocr_payload_too_large"}, status_code=413)
        try:
            payload = RasterizeRequest.model_validate_json(body)
        except ValidationError:
            return JSONResponse({"error": "invalid_request"}, status_code=422)
        try:
            egress_check()
        except RuntimeError:
            return JSONResponse({"error": "ocr_worker_unready"}, status_code=503)
        try:
            raw, effective_page = _decode_and_verify_pdf(
                payload.pdf_base64,
                payload.original_sha256,
                payload.page_number,
                slice_sha256=payload.slice_sha256,
            )
            if rasterize_fn is not None:
                png, width, height = rasterize_fn(raw, effective_page)
            else:
                with tempfile.TemporaryDirectory(prefix="caseproof-ocr-raster-") as workspace:
                    png, width, height, _ = _rasterize_local(
                        raw, effective_page, Path(workspace)
                    )
        except OCRUnavailable as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        return Response(
            png,
            media_type="image/png",
            headers={
                "X-CaseProof-Image-Width": str(width),
                "X-CaseProof-Image-Height": str(height),
                "X-CaseProof-Image-SHA256": hashlib.sha256(png).hexdigest(),
            },
        )

    return app


def create_app() -> FastAPI:
    """ASGI factory entrypoint: uvicorn --factory apps.ocr_worker.server:create_app."""
    raw_previous = os.environ.get("CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS", "")
    previous_tokens = tuple(tok.strip() for tok in raw_previous.split(",") if tok.strip())
    return create_ocr_worker_app(
        token=os.environ.get("CASEPROOF_OCR_WORKER_TOKEN", ""),
        previous_tokens=previous_tokens,
    )
