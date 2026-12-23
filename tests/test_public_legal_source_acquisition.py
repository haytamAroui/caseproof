"""Public-registry acquisition controls: no paid provider, dossier data or publisher traffic."""

from __future__ import annotations

import hashlib
import http.client
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import asdict
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from application.litigation.legal_source_registry import (
    DEFAULT_REGISTRY,
    RegistryError,
    SourceRegistry,
)
from infrastructure.legal_sources.justel import MAX_BYTES, CaptureError, Response, acquire

WHEN = datetime(2026, 12, 23, 12, tzinfo=UTC)
RID = "be.civil.book8.fr.justel"


def _registry(**changes: Any) -> SourceRegistry:
    payload = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    row = payload["resources"][0]
    row.update(
        allowed_operations=["acquire", "store", "extract"],
        rights_evidence="disposable test permission",
        reviewed_on="2026-01-01",
        expires_on="2027-01-01",
    )
    row.update(changes)
    return SourceRegistry.from_json(json.dumps(payload))


def _doc(language: str = "fr", target: str = "2019A12168", title: str | None = None) -> bytes:
    if language == "fr":
        h, number, contents = "Titre", "Numéro", "Table des matières"
        title = title or '13 AVRIL 2019. - CODE CIVIL - LIVRE 8 : " La preuve " (NOTE : exemple)'
    else:
        h, number, contents = "Titel", "Nummer", "Inhoudstafel"
        title = title or '13 APRIL 2019. - BURGERLIJK WETBOEK - BOEK 8 : "Bewijs" (NOTA : voorbeeld)'
    return (
        f"<html><head><title>Justel</title></head><body><h2>{h}</h2><p>{target}</p>"
        f"<div>{title}</div><p>{number}: {target}</p><h2>{contents}</h2><article>Section 1</article></body></html>"
    ).encode()


def test_catalog_host_identity_and_missing_rights(tmp_path: Path) -> None:
    registry = SourceRegistry.from_file()
    assert len(registry.sources) == 12
    assert registry.require("be.civil.book5.fr.justel").document_id == "2022A32058"
    assert registry.require("be.civil.book5.fr.enactment").document_id == "2022032058"
    assert registry.require(RID).document_id == "2019A12168"
    assert registry.require("be.civil.book8.nl.enactment").document_id == "2019012168"
    assert registry.require("be.judicial.part1.fr.justel").document_id == "1967101052"
    assert registry.require("be.judicial.part4.fr.justel").document_id == "1967101055"
    calls: list[str] = []

    def unused(url: str, deadline: float) -> Response:
        calls.append(url)
        raise AssertionError("not authorized")

    result = acquire(registry, RID, tmp_path, fetch_once=unused, now=WHEN)
    assert result.status == "rights_pending" and not calls and not (tmp_path / "objects").exists()
    assert not result.eligible_for_publication and result.sha256 is None


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://example.test/eli/loi/2019/04/13/2019A12168/justel"},
        {"document_id": "2019041141"},
        {"document_id": "2022031987"},
        {"act": "belgium:code-judiciaire"},
        {"language": "nl"},
        {"representation": "enacting_law_record"},
        {
            "document_id": "2022A32058",
            "url": "https://www.ejustice.just.fgov.be/eli/loi/2022/04/28/2022A32058/justel",
        },
        {"approved_redirects": ["https://www.ejustice.just.fgov.be.example.test/path"]},
        {"approved_redirects": ["https://www.ejustice.just.fgov.be/path#fragment"]},
        {"approved_redirects": ["https://user@www.ejustice.just.fgov.be/path"]},
        {"approved_redirects": ["https://www.ejustice.just.fgov.be/path/../private"]},
        {"allowed_operations": ["extract"], "denied_operations": ["extract"]},
        {"expires_on": "2025-12-01"},
        {"rights_evidence": "pending"},
        {"approved_redirects": "bad"},
        {"allowed_operations": ["new_action"]},
    ],
)
def test_registry_rejects_mismatched_records(changes: dict[str, object]) -> None:
    with pytest.raises(RegistryError):
        _registry(**changes)


def test_duplicate_ids_and_duplicate_json_fields_rejected() -> None:
    raw = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    raw["resources"].append(raw["resources"][0])
    with pytest.raises(RegistryError, match="duplicate_registry_identity"):
        SourceRegistry.from_json(json.dumps(raw))
    with pytest.raises(RegistryError, match="duplicate_registry_field"):
        SourceRegistry.from_json('{"schema":"X","schema":"Y","resources":[]}')


def test_gates_independent_and_dated(tmp_path: Path) -> None:
    registry = _registry(allowed_operations=["store", "extract"])
    assert registry.require(RID).permitted("extract", on=WHEN.date())
    assert not registry.require(RID).permitted("provider_transfer", on=WHEN.date())
    assert not registry.require(RID).permitted("extract", on=date(2027, 1, 2))
    assert not registry.require(RID).permitted("extract", on=date(2025, 12, 31))
    assert (
        acquire(registry, RID, tmp_path, fetch_once=lambda *_: pytest.fail("no permission"), now=WHEN).status
        == "rights_pending"
    )


@pytest.fixture
def fixture_fetch() -> Iterator[tuple[list[Response], list[str], Any]]:
    """Disposable HTTP server returns fake publisher responses through an injected *test* transport."""
    replies: list[Response] = []
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            calls.append(self.path)
            reply = replies.pop(0)
            self.send_response(reply.status)
            for key, value in reply.headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(reply.data)

        def log_message(self, fmt: str, *args: Any) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()

        def fetch(url: str, deadline: float) -> Response:
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=1)
            try:
                conn.request("GET", urlsplit(url).path)
                reply = conn.getresponse()
                return Response(
                    reply.status, dict((k.lower(), v) for k, v in reply.getheaders()), reply.read()
                )
            finally:
                conn.close()

        try:
            yield replies, calls, fetch
        finally:
            server.shutdown()
            thread.join(2)


def test_transport_preserves_changed_bytes_and_each_receipt(tmp_path: Path, fixture_fetch: Any) -> None:
    replies, calls, fetch = fixture_fetch
    one = _doc()
    two = one.replace(b"Section 1", b"Section 2")
    for data in (one, one, two):
        replies.append(Response(200, {"content-type": "text/html;charset=utf-8"}, data))
    registry = _registry()
    results = [acquire(registry, RID, tmp_path, fetch_once=fetch, now=WHEN) for _ in range(3)]
    digest = hashlib.sha256(one).hexdigest()
    assert [r.status for r in results] == ["identity_matched_pending_review"] * 3
    assert len(calls) == 3 and len(list((tmp_path / "receipts").glob("*.json"))) == 3
    assert (tmp_path / "objects" / digest).read_bytes() == one
    assert results[0].sha256 == results[1].sha256 == digest
    assert results[2].sha256 != digest and not any(r.eligible_for_publication for r in results)
    assert len(list((tmp_path / "objects").iterdir())) == 2


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (Response(401, {}), "blocked_by_publisher"),
        (Response(403, {}), "blocked_by_publisher"),
        (Response(404, {}), "not_found"),
        (Response(503, {}), "publisher_unavailable"),
        (Response(429, {"retry-after": "3600"}), "rate_limited"),
        (Response(302, {"location": "https://example.test/?q=secret"}), "unapproved_redirect"),
        (Response(200, {"content-type": "text/html"}, b"<form>Login now</form>"), "identity_mismatch"),
        (Response(200, {"content-type": "text/html"}, _doc("nl")), "identity_mismatch"),
        (Response(200, {"content-type": "text/html"}, _doc(target="2019041141")), "identity_mismatch"),
        (
            Response(200, {"content-type": "text/html"}, _doc(title="Loi relative aux soins")),
            "identity_mismatch",
        ),
        (
            Response(
                200, {"content-type": "text/html"}, _doc(title="CODE CIVIL LIVRE 8 La preuve numérique")
            ),
            "identity_mismatch",
        ),
        (Response(200, {"content-type": "application/octet-stream"}, b"junk"), "unexpected_content"),
        (Response(200, {"content-type": "text/html"}, b""), "unexpected_content"),
    ],
)
def test_failures_never_accepted_or_retried(
    tmp_path: Path, fixture_fetch: Any, response: Response, reason: str
) -> None:
    replies, calls, fetch = fixture_fetch
    replies.append(response)
    r = acquire(_registry(), RID, tmp_path, fetch_once=fetch, now=WHEN)
    assert len(calls) == 1 and r.status == reason and not r.eligible_for_publication
    assert r.sha256 is None and not (tmp_path / "objects").exists()
    assert "secret" not in json.dumps(asdict(r))
    if response.status == 429:
        assert r.retry_after_seconds == 3600


def test_allowlisted_redirect_only(tmp_path: Path, fixture_fetch: Any) -> None:
    dest = "https://www.ejustice.just.fgov.be/cgi_loi/text.pl?numac=2019A12168"
    replies, calls, fetch = fixture_fetch
    replies.extend((Response(302, {"location": dest}), Response(200, {"content-type": "text/html"}, _doc())))
    result = acquire(_registry(approved_redirects=[dest]), RID, tmp_path, fetch_once=fetch, now=WHEN)
    assert (
        len(calls) == 2 and result.final_url == dest and result.sha256 and not result.eligible_for_publication
    )


def test_local_bytes_do_not_claim_network_acquisition_and_integrity_checked(tmp_path: Path) -> None:
    registry = _registry(allowed_operations=["store", "extract"])
    path = tmp_path / "source.html"
    path.write_bytes(_doc())
    result = acquire(registry, RID, tmp_path, local_file=path, now=WHEN)
    assert result.method == "local_import" and result.final_url is None and result.sha256
    assert "source.html" not in json.dumps(asdict(result))
    (tmp_path / "objects" / result.sha256).write_bytes(b"damaged")
    with pytest.raises(CaptureError, match="existing_object_mismatch"):
        acquire(registry, RID, tmp_path, local_file=path, now=WHEN)
    path.write_bytes(b"x" * (MAX_BYTES + 1))
    assert (
        acquire(registry, RID, tmp_path, local_file=path, now=WHEN).status
        == "body_too_large_or_invalid_length"
    )


def test_cli_native_operator_entry(tmp_path: Path) -> None:
    base = [sys.executable, "-m", "scripts.acquire_belgian_sources"]
    inventory = json.loads(subprocess.check_output([*base, "inspect-registry"]))
    assert len(inventory["sources"]) == 12 and not inventory["network_used"]
    filename = tmp_path / "not-read-because-no-rights.html"
    proc = subprocess.run(
        [
            *base,
            "import-local",
            "--resource",
            RID,
            "--input",
            str(filename),
            "--out",
            str(tmp_path / "receipts"),
        ],
        check=False,
        capture_output=True,
    )
    assert proc.returncode == 2 and json.loads(proc.stdout)["status"] == "rights_pending"
    registry = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    registry["resources"][0].update(
        allowed_operations=["store", "extract"],
        rights_evidence="test permission",
        reviewed_on="2000-01-01",
        expires_on="2099-01-01",
    )
    config = tmp_path / "operator.json"
    config.write_text(json.dumps(registry), encoding="utf-8")
    filename.write_bytes(_doc())
    receipt = json.loads(
        subprocess.check_output(
            [
                *base,
                "--registry",
                str(config),
                "import-local",
                "--resource",
                RID,
                "--input",
                str(filename),
                "--out",
                str(tmp_path / "local"),
            ]
        )
    )
    assert (
        receipt["sha256"] == hashlib.sha256(_doc()).hexdigest()
        and receipt["eligible_for_publication"] is False
    )


def test_local_dutch_header_identity_and_bytes(tmp_path: Path) -> None:
    rid = "be.civil.book8.nl.justel"
    config = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    row = next(item for item in config["resources"] if item["resource_id"] == rid)
    row.update(
        allowed_operations=["store", "extract"],
        rights_evidence="disposable test permission",
        reviewed_on="2026-01-01",
        expires_on="2027-01-01",
    )
    registry = SourceRegistry.from_json(json.dumps(config))
    body = _doc("nl")
    path = tmp_path / "source.html"
    path.write_bytes(body)
    receipt = acquire(registry, rid, tmp_path / "out", local_file=path, now=WHEN)
    assert receipt.status == "identity_matched_pending_review"
    assert receipt.sha256 == hashlib.sha256(body).hexdigest()
    assert (tmp_path / "out" / "objects" / receipt.sha256).read_bytes() == body
    path.write_bytes(body.replace(b"Inhoudstafel", b""))
    assert acquire(registry, rid, tmp_path / "out", local_file=path, now=WHEN).status == "identity_mismatch"
