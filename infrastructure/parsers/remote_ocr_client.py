"""Strict client for the isolated OCR worker service (SEC-06).

Only accepts loopback, RFC1918/private IP, or internal Docker/mDNS hostnames.
Never falls back to executing local OCR binaries in the API process.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import re
import struct
from decimal import Decimal, InvalidOperation
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

from pypdf import PdfReader, PdfWriter

from application.capacity_envelope import MAX_PDF_PAGES
from infrastructure.parsers.pdf_ocr import (
    LANGUAGES,
    MAX_WORDS,
    OCR_LIMIT,
    RASTER_DPI,
    OCRPage,
    OCRUnavailable,
    OCRWord,
)
from packages.evidence_kernel.domain.source_versions import SourceVersion

_SINGLE_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_INTERNAL_DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:internal|local)$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_JSON_RESPONSE = 24 * 1024 * 1024
_MAX_PNG_RESPONSE = 12 * 1024 * 1024


def _validate_worker_token(token: str) -> str:
    if (
        not isinstance(token, str)
        or not 32 <= len(token) <= 256
        or any(ch.isspace() for ch in token)
        or token.startswith(("sb_", "eyJ"))
    ):
        raise ValueError("dedicated OCR worker token (>=32 chars) required")
    return token


def validate_ocr_worker_url(url: str) -> tuple[str, str, int]:
    """Validate that an OCR worker URL targets an internal-only HTTP(S) endpoint."""
    if not isinstance(url, str) or not url or any(ch.isspace() for ch in url):
        raise ValueError("invalid OCR worker URL")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("OCR worker URL must use http or https")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("OCR worker URL must not include credentials")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("OCR worker URL must not include path, query, or fragment")
    host = parsed.hostname
    if not host:
        raise ValueError("OCR worker URL missing host")
    try:
        ip = ip_address(host)
    except ValueError:
        lower = host.lower()
        if not (
            _SINGLE_LABEL_RE.fullmatch(lower)
            or (len(lower) <= 253 and _INTERNAL_DOMAIN_RE.fullmatch(lower))
        ):
            raise ValueError("OCR worker URL must target an internal host") from None
        canonical_host = lower
    else:
        if ip.is_unspecified or ip.is_multicast or not (
            ip.is_loopback or (ip.is_private and not ip.is_reserved)
        ):
            raise ValueError("OCR worker URL must target a loopback or private IP")
        canonical_host = str(ip)
    try:
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise ValueError("invalid OCR worker URL port") from None
    if not 1 <= port <= 65535:
        raise ValueError("invalid OCR worker URL port")
    return parsed.scheme, canonical_host, port


def _is_valid_png(png: bytes, width: int, height: int) -> bool:
    return (
        24 <= len(png) <= _MAX_PNG_RESPONSE
        and png[:8] == bytes((137, 80, 78, 71, 13, 10, 26, 10))
        and png[12:16] == b"IHDR"
        and struct.unpack(">II", png[16:24]) == (width, height)
        and 0 < width <= 5000
        and 0 < height <= 6500
    )


def slice_single_pdf_page(raw: bytes, page_number: int) -> tuple[bytes, str] | None:
    """Extract a single target page into a valid 1-page PDF to avoid sending 50 MiB originals."""
    if not raw.startswith(b"%PDF-") or type(page_number) is not int or page_number < 1:
        return None
    try:
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted or len(reader.pages) <= 1 or page_number > len(reader.pages):
            return None
        writer = PdfWriter()
        writer.add_page(reader.pages[page_number - 1])
        buffer = io.BytesIO()
        writer.write(buffer)
        sliced = buffer.getvalue()
    except Exception:
        return None
    if not sliced.startswith(b"%PDF-") or len(sliced) >= len(raw):
        return None
    return sliced, hashlib.sha256(sliced).hexdigest()


class RemotePDFOCR:
    """PDFOCRAdapter client talking exclusively to the isolated OCR worker container."""

    def __init__(
        self,
        worker_url: str,
        token: str,
        *,
        timeout: float = 35.0,
        slice_threshold_bytes: int = 2_000_000,
    ) -> None:
        self._scheme, self._host, self._port = validate_ocr_worker_url(worker_url)
        self._token = _validate_worker_token(token)
        if not 1.0 <= timeout <= 120.0:
            raise ValueError("OCR worker timeout out of bounds")
        if type(slice_threshold_bytes) is not int or slice_threshold_bytes < 0:
            raise ValueError("OCR slice threshold out of bounds")
        self._timeout = timeout
        self._slice_threshold_bytes = slice_threshold_bytes

    def _prepare_pdf_payload(self, raw: bytes, page_number: int) -> tuple[bytes, str | None]:
        if len(raw) > self._slice_threshold_bytes:
            sliced = slice_single_pdf_page(raw, page_number)
            if sliced is not None:
                return sliced
        return raw, None

    def _post(self, path: str, payload: dict[str, object], max_bytes: int) -> tuple[int, dict[str, str], bytes]:
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        conn: http.client.HTTPConnection = (
            http.client.HTTPSConnection(self._host, self._port, timeout=self._timeout)
            if self._scheme == "https"
            else http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        )
        try:
            conn.request(
                "POST",
                path,
                body=encoded,
                headers={
                    "Content-Type": "application/json",
                    "Cache-Control": "no-store",
                    "X-CaseProof-OCR-Token": self._token,
                },
            )
            response = conn.getresponse()
            raw = response.read(max_bytes + 1)
            headers = {k.lower(): v for k, v in response.getheaders()}
            return response.status, headers, raw
        except (OSError, TimeoutError, http.client.HTTPException):
            raise OCRUnavailable("ocr_worker_unavailable") from None
        finally:
            conn.close()

    def recognize(
        self, source: SourceVersion, *, page_number: int, languages: tuple[str, ...],
    ) -> OCRPage:
        if source.media_type != "application/pdf" or not source.content.startswith(b"%PDF-"):
            raise OCRUnavailable("ocr_pdf_only")
        if len(source.content) > OCR_LIMIT or len(source.content) == 0:
            raise OCRUnavailable("ocr_input_budget")
        if type(page_number) is not int or not 1 <= page_number <= MAX_PDF_PAGES:
            raise OCRUnavailable("ocr_page_range")
        if (
            type(languages) is not tuple or not languages or len(languages) > 3
            or len(set(languages)) != len(languages)
            or any(language not in LANGUAGES for language in languages)
        ):
            raise OCRUnavailable("unsupported_ocr_languages")
        pdf_bytes, slice_sha256 = self._prepare_pdf_payload(source.content, page_number)
        req_payload: dict[str, object] = {
            "document_id": source.document_id,
            "version_id": source.version_id,
            "original_sha256": source.sha256_hex,
            "page_number": page_number,
            "languages": list(languages),
            "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        }
        if slice_sha256 is not None:
            req_payload["slice_sha256"] = slice_sha256
        status, headers, raw = self._post(
            "/v1/ocr/recognize",
            req_payload,
            _MAX_JSON_RESPONSE,
        )
        if status != 200 or len(raw) > _MAX_JSON_RESPONSE:
            raise OCRUnavailable("ocr_worker_rejected_or_failed")
        if "application/json" not in headers.get("content-type", "").lower():
            raise OCRUnavailable("ocr_worker_invalid_response")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise OCRUnavailable("ocr_worker_invalid_response") from None
        if not isinstance(data, dict):
            raise OCRUnavailable("ocr_worker_invalid_response")
        if (
            data.get("source_document_id") != source.document_id
            or data.get("source_version_id") != source.version_id
            or data.get("original_sha256") != source.sha256_hex
            or data.get("page_number") != page_number
            or data.get("image_dpi") != RASTER_DPI
            or data.get("status") != "draft_requires_human_review"
            or data.get("engine") != "poppler+tesseract-tsv-v1"
            or data.get("coordinate_basis") != "raster_pixels_top_left_150dpi"
        ):
            raise OCRUnavailable("ocr_worker_binding_mismatch")
        image_sha = data.get("image_sha256")
        width = data.get("image_width_px")
        height = data.get("image_height_px")
        content = data.get("content")
        raw_words = data.get("words")
        if (
            not isinstance(image_sha, str)
            or not _HEX64_RE.fullmatch(image_sha)
            or type(width) is not int
            or type(height) is not int
            or not (0 < width <= 5000 and 0 < height <= 6500)
            or not isinstance(content, str)
            or not 0 < len(content) <= 300_000
            or not isinstance(raw_words, list)
            or not 1 <= len(raw_words) <= MAX_WORDS
        ):
            raise OCRUnavailable("ocr_worker_invalid_payload")
        words: list[OCRWord] = []
        for item in raw_words:
            if not isinstance(item, dict):
                raise OCRUnavailable("ocr_worker_invalid_word")
            text = item.get("text")
            left, top, w, h = item.get("left"), item.get("top"), item.get("width"), item.get("height")
            confidence_raw = item.get("confidence")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 4096
                or any(type(v) is not int for v in (left, top, w, h))
                or not isinstance(confidence_raw, str)
            ):
                raise OCRUnavailable("ocr_worker_invalid_word")
            assert isinstance(left, int) and isinstance(top, int)
            assert isinstance(w, int) and isinstance(h, int)
            if not (0 <= left < width and 0 <= top < height and 0 < w <= width - left and 0 < h <= height - top):
                raise OCRUnavailable("ocr_worker_invalid_geometry")
            try:
                conf = Decimal(confidence_raw)
            except InvalidOperation:
                raise OCRUnavailable("ocr_worker_invalid_confidence") from None
            if conf.is_nan() or conf < -1 or conf > 100:
                raise OCRUnavailable("ocr_worker_invalid_confidence")
            words.append(OCRWord(text, left, top, w, h, str(conf)))
        return OCRPage(
            source_document_id=source.document_id,
            source_version_id=source.version_id,
            original_sha256=source.sha256_hex,
            page_number=page_number,
            image_sha256=image_sha,
            image_width_px=width,
            image_height_px=height,
            image_dpi=RASTER_DPI,
            content=content,
            words=tuple(words),
        )

    def rasterize_page(self, original: bytes, *, page_number: int) -> tuple[bytes, int, int]:
        if not original.startswith(b"%PDF-") or not 0 < len(original) <= OCR_LIMIT:
            raise OCRUnavailable("crop_pdf_input_budget")
        if type(page_number) is not int or not 1 <= page_number <= MAX_PDF_PAGES:
            raise OCRUnavailable("crop_page_range")
        pdf_bytes, slice_sha256 = self._prepare_pdf_payload(original, page_number)
        req_payload: dict[str, object] = {
            "original_sha256": hashlib.sha256(original).hexdigest(),
            "page_number": page_number,
            "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        }
        if slice_sha256 is not None:
            req_payload["slice_sha256"] = slice_sha256
        status, headers, raw = self._post(
            "/v1/ocr/rasterize",
            req_payload,
            _MAX_PNG_RESPONSE,
        )
        if status != 200 or len(raw) > _MAX_PNG_RESPONSE:
            raise OCRUnavailable("ocr_worker_rasterize_failed")
        if "image/png" not in headers.get("content-type", "").lower():
            raise OCRUnavailable("ocr_worker_invalid_response")
        try:
            width = int(headers["x-caseproof-image-width"])
            height = int(headers["x-caseproof-image-height"])
            image_sha = headers["x-caseproof-image-sha256"]
        except (KeyError, ValueError):
            raise OCRUnavailable("ocr_worker_invalid_headers") from None
        if not _HEX64_RE.fullmatch(image_sha) or hashlib.sha256(raw).hexdigest() != image_sha:
            raise OCRUnavailable("ocr_worker_image_digest_mismatch")
        if not _is_valid_png(raw, width, height):
            raise OCRUnavailable("crop_invalid_raster")
        return raw, width, height

    def inspect(self, raw: bytes, *, original_sha256: str, page_number: int) -> dict[str, Any]:
        """Accept only a bounded visual report bound to this exact source and page."""
        if (not raw.startswith(b"%PDF-") or len(raw) > OCR_LIMIT
                or hashlib.sha256(raw).hexdigest() != original_sha256
                or type(page_number) is not int or not 1 <= page_number <= MAX_PDF_PAGES):
            raise OCRUnavailable("visual_input_invalid")
        pdf_bytes, slice_sha256 = self._prepare_pdf_payload(raw, page_number)
        req_payload: dict[str, object] = {
            "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            "original_sha256": original_sha256,
            "page_number": page_number,
        }
        if slice_sha256 is not None:
            req_payload["slice_sha256"] = slice_sha256
        status, headers, body = self._post("/v1/ocr/visual", req_payload, _MAX_JSON_RESPONSE)
        if (status != 200 or len(body) > _MAX_JSON_RESPONSE
                or headers.get("content-type", "").split(";")[0] != "application/json"):
            raise OCRUnavailable("visual_unavailable")
        try:
            page = json.loads(body)
            if (not isinstance(page, dict) or page.get("schema") != "caseproof.visual-page.v2"
                    or not isinstance(page.get("regions"), list)
                    or len(page["regions"]) > MAX_WORDS
                    or page.get("processed_words") != len(page["regions"])
                    or type(page.get("complete")) is not bool
                    or not isinstance(page.get("representation_id"), str)
                    or not page["representation_id"]):
                raise ValueError
            parts = list(page["regions"])
            if page.get("page_context") is not None:
                parts.append(page["page_context"])
            for part in [page, *parts]:
                if (not isinstance(part, dict) or part.get("original_sha256") != original_sha256
                        or type(part.get("page_number")) is not int or part["page_number"] != page_number
                        or part.get("representation_id") != page["representation_id"]):
                    raise ValueError
                if part is not page:
                    crop = base64.b64decode(part["crop_base64"], validate=True)
                    if (len(crop) < 24 or not _is_valid_png(crop, *struct.unpack(">II", crop[16:24]))
                            or hashlib.sha256(crop).hexdigest() != part["crop_sha256"]):
                        raise ValueError
            return page
        except (ValueError, KeyError, TypeError, RecursionError):
            raise OCRUnavailable("visual_invalid_response") from None
