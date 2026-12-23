"""Isolated transport contract checks (no remote Supabase traffic)."""
from __future__ import annotations

import hashlib
import http.client
from uuid import uuid4

import pytest

from apps.api.signed_supabase_originals import (
    BUCKET,
    MAX_BYTES,
    OriginalRef,
    PrivateObjectNotVisible,
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageExists,
    PrivateStorageFailure,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
    SignedOriginalsStorage,
)

DATA = b"caseproof: original file bytes are immutable\n"
HASH = hashlib.sha256(DATA).hexdigest()
KEY = "sb_publishable_fixture_only"


def _ref() -> OriginalRef:
    return OriginalRef(uuid4(), uuid4(), uuid4(), uuid4(), HASH, "text/plain")


class FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body

    def read(self, size: int) -> bytes:
        return self.body[:size]


class FakeConnection:
    def __init__(self, host: str, *, timeout: float, results: list[tuple[int, bytes]],
                 requests: list[tuple[str, str, bytes | None, dict[str, str]]]) -> None:
        assert host == "ldwmocpxwskvhoojndrd.supabase.co"
        assert timeout == 12.0
        self.results = results
        self.requests = requests

    def request(
        self, method: str, path: str, body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.requests.append((method, path, body, headers or {}))

    def getresponse(self) -> FakeResponse:
        status, body = self.results.pop(0)
        return FakeResponse(status, body)

    def close(self) -> None:
        pass


def _fake(monkeypatch: pytest.MonkeyPatch, results: list[tuple[int, bytes]]) -> list:
    requests: list[tuple[str, str, bytes | None, dict[str, str]]] = []

    def build(host: str, timeout: float) -> FakeConnection:
        return FakeConnection(host, timeout=timeout, results=results, requests=requests)

    monkeypatch.setattr(http.client, "HTTPSConnection", build)
    return requests


def test_real_api_upload_and_verified_readback(monkeypatch: pytest.MonkeyPatch) -> None:
    ref = _ref()
    requests = _fake(monkeypatch, [(200, b'{"Key":"ok"}'), (200, DATA)])
    storage = SignedOriginalsStorage(KEY)
    storage.put_once(ref, "signed-fixture", DATA)
    assert storage.get_verified(ref, "signed-fixture") == DATA
    assert [r[0] for r in requests] == ["POST", "GET"]
    assert requests[0][1] == "/storage/v1/object/" + BUCKET + "/" + ref.path
    assert requests[1][1].startswith("/storage/v1/object/authenticated/" + BUCKET + "/" + ref.path + "?cacheNonce=")
    assert len(requests[1][1].split("?cacheNonce=", 1)[1]) == 32
    assert requests[0][2] == DATA
    assert requests[0][3]["x-upsert"] == "false"
    assert requests[0][3]["Authorization"] == "Bearer signed-fixture"
    assert "sb_secret_" not in repr(storage)
    assert requests[1][2] is None


@pytest.mark.parametrize("status,expected", [
    (409, PrivateStorageExists),
    (400, PrivateStorageDenied), (401, PrivateStorageDenied),
    (403, PrivateStorageDenied), (404, PrivateStorageDenied),
    (422, PrivateStorageDenied),
    (502, PrivateStorageOutcomeUnknown),
])
def test_put_fail_closed(monkeypatch: pytest.MonkeyPatch, status: int, expected: type) -> None:
    _fake(monkeypatch, [(status, b"SENSITIVE_ERROR_NO_LEAK")])
    with pytest.raises(expected) as caught:
        SignedOriginalsStorage(KEY).put_once(_ref(), "signed-fixture", DATA)
    assert "SENSITIVE_ERROR" not in str(caught.value)


@pytest.mark.parametrize("status,expected", [
    (401, PrivateStorageDenied), (403, PrivateStorageDenied),
    (404, PrivateStorageDenied), (500, PrivateStorageOutcomeUnknown),
])
def test_read_fail_closed(monkeypatch: pytest.MonkeyPatch, status: int, expected: type) -> None:
    _fake(monkeypatch, [(status, b"SENSITIVE_RESPONSE")])
    with pytest.raises(expected):
        SignedOriginalsStorage(KEY).get_verified(_ref(), "signed-fixture")


@pytest.mark.parametrize("body", [b"", b"tampered", b"x" * (MAX_BYTES + 1)])
def test_read_checksum_and_size_guard(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    _fake(monkeypatch, [(200, body)])
    with pytest.raises((PrivateStorageIntegrityError, PrivateStorageFailure)):
        SignedOriginalsStorage(KEY).get_verified(_ref(), "signed-fixture")


def test_refuses_wrong_digest_before_network(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _fake(monkeypatch, [])
    with pytest.raises(PrivateStorageIntegrityError):
        SignedOriginalsStorage(KEY).put_once(_ref(), "signed-fixture", b"changed")
    assert requests == []


@pytest.mark.parametrize("invalid", ["sb_secret_123", "service_role", "", "anon"])
def test_forbids_privileged_and_unpinned_keys(invalid: str) -> None:
    with pytest.raises(ValueError):
        SignedOriginalsStorage(invalid)


@pytest.mark.parametrize("invalid", ["bad\r\ninjection", "", "a" * 8193])
def test_no_untrusted_bearer_transport(invalid: str) -> None:
    with pytest.raises(ValueError):
        SignedOriginalsStorage(KEY).get_verified(_ref(), invalid)


def test_upload_rejects_oversize_and_empty_before_io(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _fake(monkeypatch, [])
    for data in (b"", b"x" * (MAX_BYTES + 1)):
        with pytest.raises(ValueError):
            SignedOriginalsStorage(KEY).put_once(_ref(), "user", data)
    assert requests == []


def test_object_path_is_bound_to_four_uuids_and_one_digest() -> None:
    ref = _ref()
    assert ref.path.count("/") == 4
    assert ref.path.endswith(HASH)
    with pytest.raises(ValueError):
        OriginalRef(uuid4(), uuid4(), uuid4(), uuid4(), HASH.upper(), "text/plain")
    with pytest.raises(ValueError):
        OriginalRef(uuid4(), uuid4(), uuid4(), uuid4(), HASH, "application/octet-stream")


@pytest.mark.parametrize("status", [502, 503, 504])
def test_only_read_gateway_errors_can_offer_recovery(monkeypatch, status):
    requests = _fake(monkeypatch, [(status, b""), (status, b"")])
    store = SignedOriginalsStorage(KEY)
    with pytest.raises(PrivateReadTemporarilyUnavailable):
        store.get_verified(_ref(), "actor")
    with pytest.raises(PrivateStorageOutcomeUnknown) as exc:
        store.put_once(_ref(), "actor", DATA)
    assert not isinstance(exc.value, PrivateReadTemporarilyUnavailable)
    assert [r[0] for r in requests] == ["GET", "POST"]


@pytest.mark.parametrize(("fault", "recoverable"), [(TimeoutError(), True), (OSError(), False)])
def test_io_retry_boundary_excludes_unspecified_or_trust_failure(monkeypatch, fault, recoverable):
    _fake(monkeypatch, [])

    def unavailable(self):
        raise fault

    monkeypatch.setattr(FakeConnection, "getresponse", unavailable)
    with pytest.raises(PrivateStorageOutcomeUnknown) as exc:
        SignedOriginalsStorage(KEY).get_verified(_ref(), "actor")
    assert isinstance(exc.value, PrivateReadTemporarilyUnavailable) is recoverable


@pytest.mark.parametrize(("status", "expected"), [
    (302, PrivateStorageOutcomeUnknown), (400, PrivateStorageDenied),
    (401, PrivateStorageDenied), (403, PrivateStorageDenied),
    (404, PrivateStorageDenied), (429, PrivateStorageOutcomeUnknown), (500, PrivateStorageOutcomeUnknown),
    (502, PrivateReadTemporarilyUnavailable), (503, PrivateReadTemporarilyUnavailable),
    (504, PrivateReadTemporarilyUnavailable),
])
def test_signed_get_known_non_200_status_wins_over_interrupted_body(monkeypatch, status, expected):
    reads = []

    def interrupted(self, _):
        reads.append(1)
        raise TimeoutError("interrupted error body")

    requests = _fake(monkeypatch, [(status, b"")])
    monkeypatch.setattr(FakeResponse, "read", interrupted)
    with pytest.raises(expected) as exc:
        SignedOriginalsStorage(KEY).get_verified(_ref(), "actor")
    assert type(exc.value) is expected
    assert len(reads) == int(status in (400, 404)) and [r[0] for r in requests] == ["GET"]

@pytest.mark.parametrize(("status", "body", "expected"), [
    (400, b'{"code":"NoSuchKey"}', PrivateObjectNotVisible),
    (404, b'{"statusCode":"404","error":"not_found","message":"Object not found"}', PrivateObjectNotVisible),
    (400, b'{"code":"InvalidRequest"}', PrivateStorageDenied),
    (404, b'{"code":"NoSuchBucket"}', PrivateStorageDenied),
    (400, b'{"code":"AccessDenied","statusCode":"404","error":"not_found","message":"Object not found"}',
     PrivateStorageDenied),
    (400, b'{"code":"NoSuchKey","statusCode":"403"}', PrivateStorageDenied),
    (400, b'{"code":"NoSuchKey","message":"' + b"x" * 2048 + b'"}', PrivateStorageDenied),
    (400, b"not-json", PrivateStorageDenied),
    (401, b'{"code":"NoSuchKey"}', PrivateStorageDenied),
])
def test_precreate_only_known_missing_object_errors_can_offer_single_authorized_create(
    monkeypatch, status, body, expected,
):
    _fake(monkeypatch, [(status, body)])
    with pytest.raises(expected) as caught:
        SignedOriginalsStorage(KEY).get_verified(_ref(), "actor")
    assert type(caught.value) is expected


@pytest.mark.parametrize(("body", "expected"), [
    (b'{"statusCode":"409","error":"Duplicate","message":"The resource already exists"}', PrivateStorageExists),
    (b'{"code":"KeyAlreadyExists"}', PrivateStorageExists),
    (b'{"code":"InvalidRequest","statusCode":"409","error":"Duplicate","message":"The resource already exists"}',
     PrivateStorageDenied),
    (b'{"statusCode":"409","error":"AccessDenied","message":"The resource already exists"}', PrivateStorageDenied),
    (b'{"message":"The resource already exists"}', PrivateStorageDenied),
    (b"not-json", PrivateStorageDenied),
])
def test_only_known_wrapped_upload_duplicate_can_reconcile(monkeypatch, body, expected):
    requests = _fake(monkeypatch, [(400, body)])
    with pytest.raises(expected) as caught:
        SignedOriginalsStorage(KEY).put_once(_ref(), "actor", DATA)
    assert type(caught.value) is expected
    assert [r[0] for r in requests] == ["POST"]
