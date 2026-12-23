"""Single-resource Justel capture. Operator-only; writes candidates, never approved corpus packs."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import ssl
import time
import unicodedata
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import IO
from urllib.parse import urljoin, urlsplit

from application.litigation.legal_source_registry import RegisteredSource, SourceRegistry

MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 15.0
SCHEMA = "caseproof-public-source-acquisition-v1"
_REDIRECT = frozenset({301, 302, 303, 307, 308})


class CaptureError(ValueError):
    """Fixed diagnostic codes only."""


@dataclass(frozen=True)
class AcquisitionReceipt:
    schema: str
    resource_id: str
    document_id: str
    language: str
    source_uri: str
    final_url: str | None
    method: str
    acquired_at: str
    sha256: str | None
    byte_count: int
    media_type: str | None
    status: str
    retry_after_seconds: int | None = None
    eligible_for_publication: bool = False


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]
    data: bytes = b""


def _fetch_once(url: str, deadline: float) -> Response:
    # Called only after exact registry URL matching. No cookies, proxy, credentials,
    # referrer, arbitrary user headers, automatic redirects or retries.
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "www.ejustice.just.fgov.be":
        raise CaptureError("unapproved_location")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CaptureError("timeout")
    conn = http.client.HTTPSConnection(
        parts.hostname, timeout=min(remaining, 6), context=ssl.create_default_context()
    )
    try:
        conn.request(
            "GET",
            parts.path + ("?" + parts.query if parts.query else ""),
            headers={
                "Accept": "text/html, text/plain",
                "Accept-Encoding": "identity",
                "User-Agent": "CaseProof-PublicStatute/1.0",
            },
        )
        resp = conn.getresponse()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        if resp.status != 200:
            return Response(resp.status, headers)
        if headers.get("content-encoding", "identity").lower() != "identity":
            raise CaptureError("unsupported_encoding")
        length = headers.get("content-length")
        if length is not None and (
            not length.isascii() or not length.isdecimal() or len(length) > 15 or int(length) > MAX_BYTES
        ):
            raise CaptureError("body_too_large_or_invalid_length")
        body = bytearray()
        while True:
            if time.monotonic() >= deadline:
                raise CaptureError("timeout")
            chunk = resp.read1(min(65536, MAX_BYTES + 1 - len(body)))
            if not chunk:
                break
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise CaptureError("body_too_large_or_invalid_length")
        if length is not None and len(body) != int(length):
            raise CaptureError("truncated_response")
        return Response(resp.status, headers, bytes(body))
    finally:
        conn.close()


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self.skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.skip:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def _words(text: str) -> str:
    # Normalize metadata labels only; never rewrite retained act bytes.
    text = re.sub(r"[\u2010-\u2015\u2018\u2019]", " ", text)
    return " ".join(
        re.findall(
            r"[a-z0-9]+", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
        )
    )


def _inspect(source: RegisteredSource, data: bytes, content_type: str) -> tuple[str, str | None]:
    media = content_type.partition(";")[0].strip().lower()
    if media not in {"text/html", "text/plain"} or not data.strip() or b"\0" in data:
        return "unexpected_content", None
    if len(data) > MAX_BYTES:
        return "body_too_large_or_invalid_length", None
    charset = re.search(r"""(?:^|;)\s*charset\s*=\s*['"]?([\w-]+)""", content_type, re.I)
    encoding = charset.group(1).lower() if charset else "utf-8-sig"
    if encoding not in {"utf-8", "utf-8-sig", "iso-8859-1", "windows-1252"}:
        return "unsupported_encoding", None
    try:
        text = data.decode(encoding)
    except UnicodeError:
        return "invalid_text_encoding", None
    if media == "text/html":
        parser = _VisibleText()
        try:
            parser.feed(text)
            parser.close()
        except (ValueError, AssertionError):
            return "unexpected_content", None
        text = " ".join(parser.parts)
    normalized = _words(text)
    # Verify BOTH the title in the publisher title section AND the independently
    # labeled document number. A title/identifier mentioned in an article, the TOC,
    # a search result or a hyperlink is not a match. This does not authenticate bytes.
    lang = source.language
    heading, number, stop = (
        ("titre", "numero", "table des matieres") if lang == "fr" else ("titel", "nummer", "inhoudstafel")
    )
    prefix, boundary, _ = normalized.partition(stop)
    if not boundary:
        return "identity_mismatch", media
    prefix = prefix[:6500]
    doc = source.document_id.lower()
    # Some layouts place the document number after the title, some also show it just above.
    fields = re.search(
        rf"(?:^| ){heading} (?:(?:{doc}) )?(.+?) (?:source|bron|publication|publicatie|{number}) ", prefix
    )
    if not fields or not re.search(rf"\b{number} {doc}\b", prefix):
        return "identity_mismatch", media
    header = re.sub(r"^\d{1,2} [a-z]+ \d{4} ", "", fields.group(1))
    # Notes and article ranges are metadata, not part of the title. Do not ignore
    # additional title words that could distinguish another enactment.
    header = re.split(r" (?:note|nota|art \d+ (?:a|tot) \d+)\b", header, maxsplit=1)[0].strip()
    if header != _words(source.title):
        return "identity_mismatch", media
    return "identity_matched_pending_review", media


def _read_local(stream: IO[bytes]) -> bytes:
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise CaptureError("body_too_large_or_invalid_length")
    return data


def _retry_after(value: str | None, now: datetime) -> int | None:
    if not value:
        return None
    if re.fullmatch(r"[0-9]{1,9}", value):
        return int(value)
    try:
        dt = parsedate_to_datetime(value)
        return max(0, int((dt - now).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        return None


def _preserve(root: Path, receipt: AcquisitionReceipt, data: bytes | None) -> None:
    # root is a private, operator-chosen quarantine directory; never a public pack dir.
    if data is not None and receipt.sha256:
        objects = root / "objects"
        objects.mkdir(parents=True, exist_ok=True)
        path = objects / receipt.sha256
        try:
            with path.open("xb") as f:
                f.write(data)
        except FileExistsError:
            with path.open("rb") as f:
                old = _read_local(f)
            if old != data:
                raise CaptureError("existing_object_mismatch") from None
    receipts = root / "receipts"
    receipts.mkdir(parents=True, exist_ok=True)
    with (receipts / f"{uuid.uuid4().hex}.json").open("x", encoding="utf-8") as f:
        json.dump(asdict(receipt), f, sort_keys=True, indent=2)
        f.write("\n")


def acquire(
    registry: SourceRegistry,
    resource_id: str,
    output: Path,
    *,
    local_file: Path | None = None,
    local_media_type: str = "text/html",
    fetch_once: Callable[[str, float], Response] = _fetch_once,
    now: datetime | None = None,
) -> AcquisitionReceipt:
    source = registry.require(resource_id)
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        raise CaptureError("invalid_utc_clock")
    moment = moment.astimezone(UTC)
    method = "local_import" if local_file is not None else "publisher_https"
    data: bytes | None = None
    mime: str | None = None
    final_url: str | None = None
    retry_after: int | None = None
    status = "rights_pending"
    required = ("store", "extract") if local_file is not None else ("acquire", "store", "extract")
    if all(source.permitted(op, on=moment.date()) for op in required):
        try:
            if local_file is not None:
                if not local_file.is_file():
                    raise CaptureError("input_unavailable")
                with local_file.open("rb") as f:
                    data = _read_local(f)
                status, mime = _inspect(source, data, local_media_type)
            else:
                url = source.url
                visited: set[str] = set()
                deadline = time.monotonic() + TIMEOUT
                while True:
                    if not source.accepts_url(url) or url in visited or len(visited) >= 4:
                        raise CaptureError("unapproved_redirect")
                    if time.monotonic() >= deadline:
                        raise CaptureError("timeout")
                    visited.add(url)
                    response = fetch_once(url, deadline)
                    final_url = url
                    if response.status in _REDIRECT:
                        location = response.headers.get("location", "")
                        # Refuse control characters before urljoin could strip them.
                        if (
                            not location
                            or not location.isascii()
                            or any(ord(c) < 33 or ord(c) > 126 for c in location)
                        ):
                            raise CaptureError("unapproved_redirect")
                        url = urljoin(url, location)
                        continue
                    if response.status == 429:
                        retry_after = _retry_after(response.headers.get("retry-after"), moment)
                        raise CaptureError("rate_limited")
                    if response.status != 200:
                        code = {
                            401: "blocked_by_publisher",
                            403: "blocked_by_publisher",
                            404: "not_found",
                        }.get(response.status, "publisher_unavailable")
                        raise CaptureError(code)
                    data = response.data
                    status, mime = _inspect(source, data, response.headers.get("content-type", ""))
                    break
        except CaptureError as exc:
            status = str(exc)
        except (TimeoutError, http.client.HTTPException, OSError):
            status = "input_unavailable" if local_file is not None else "transport_failed"
    # Unexpected replies may belong to a different rights-holder. Keep a reason
    # only, never archive bytes that did not match the authorized identity.
    if status != "identity_matched_pending_review":
        data = None
    receipt = AcquisitionReceipt(
        SCHEMA,
        resource_id,
        source.document_id,
        source.language,
        source.url,
        final_url,
        method,
        moment.isoformat(),
        hashlib.sha256(data).hexdigest() if data is not None else None,
        len(data) if data is not None else 0,
        mime,
        status,
        retry_after,
    )
    _preserve(output, receipt, data)
    return receipt
