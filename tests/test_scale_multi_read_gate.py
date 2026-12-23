"""Read-only full-route tests for repeated transient failures on the 52-file limit."""
from collections import Counter
from hashlib import sha256
from threading import Lock
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import DossierStore, canonical, create_dossier_router
from apps.api.signed_supabase_originals import (
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageOutcomeUnknown,
)
from tests.test_f5_correction_routes import fixture


class Bundle:
    """Real signed snapshot and router, synthetic per-original read port, no writes."""

    def __init__(self):
        _, docx = fixture()
        self.case = str(uuid4())
        self.data = [docx] + [f'exhibit-{i}'.encode() for i in range(1, 52)]
        self.rows = [dict(role=('draft' if i == 0 else 'inventory' if i == 1 else 'exhibit'),
                          version_id=str(uuid4()), document_id=str(uuid4()),
                          sha256=sha256(data).hexdigest(), byte_length=len(data),
                          media_type='application/octet-stream') for i, data in enumerate(self.data)]
        self.brief = self.rows[0]['version_id']
        self.counts = Counter()
        self.faults = {}
        self.read_hook = None
        self.lock = Lock()
        self.store = DossierStore.__new__(DossierStore)
        self.store.receipt_key = b'test-only-key'
        self.store.client = SimpleNamespace(bundle_manifest=self.manifest, library=SimpleNamespace(read=self.read))
        self.store.rpc = self.rpc
        report = dict(case_id=self.case, brief_id=self.brief, sources=self.rows, findings=[dict(
            reference_id='ref-1', region='word/document.xml', literal='Stuk 1', offsets=dict(start=20, end=26))])
        report['server_receipt'] = self.store.receipt(report)
        self.serialized = canonical(report)
        self.snapshot = sha256(self.serialized.encode()).hexdigest()
        app = FastAPI()

        @app.exception_handler(AccessRejected)
        async def rejected(_: Request, error: AccessRejected):
            return JSONResponse({'error': error.code.value}, status_code=error.http_status)

        app.include_router(create_dossier_router(self.store))
        self.client = TestClient(app)

    def manifest(self, bearer, case_id):
        assert (bearer, case_id) == ('synthetic-actor', self.case)
        return {'sources': self.rows}

    def rpc(self, bearer, case_id, action, data):
        assert (bearer, case_id, action, data) == ('synthetic-actor', self.case, 'read', {'snapshot_hash': self.snapshot})
        return {'serialized': self.serialized}

    def read(self, *, bearer, case_id, document_id, version_id):
        assert (bearer, case_id) == ('synthetic-actor', self.case)
        index = next(i for i, row in enumerate(self.rows)
                     if (document_id, version_id) == (row['document_id'], row['version_id']))
        with self.lock:
            self.counts[index] += 1
            attempt = self.counts[index]
            if self.read_hook:
                self.read_hook(index, attempt)
        failure = self.faults.get((index, attempt))
        if failure is bytes:
            # Same length, deliberately different bytes: a size-only check must not pass.
            return bytes(len(self.data[index]))
        if failure:
            raise failure('do-not-disclose-source-details')
        return self.data[index]

    def get(self):
        return self.client.get(f'/v2/matters/{self.case}/briefs/{self.brief}/dossier/snapshots/{self.snapshot}'
                               '/references/ref-1/correction-anchor', headers={'Authorization': 'Bearer synthetic-actor'})


@pytest.mark.parametrize('bad', [(0, 51), (2, 19, 25, 50)])
def test_exact_snapshot_recovers_bounded_transients_without_rereading_healthy_sources(bad):
    b = Bundle()
    b.faults = {(i, 1): PrivateReadTemporarilyUnavailable for i in bad}
    response = b.get()
    assert response.status_code == 200 and b.counts == Counter({i: 1 + (i in bad) for i in range(52)})
    assert response.json()['snapshot_hash'] == b.snapshot
    assert response.json()['original_sha256'] == sha256(b.data[0]).hexdigest()
    assert response.json()['brief_version_id'] == b.brief and response.json()['paragraph_index'] == 1


@pytest.mark.parametrize(('extra', 'code'), [(PrivateStorageDenied, 404), (PrivateStorageOutcomeUnknown, 503),
                                             (bytes, 503)])
def test_proved_nontransient_sibling_vetoes_all_recovery(extra, code):
    b = Bundle()
    b.faults = {(0, 1): PrivateReadTemporarilyUnavailable, (37, 1): PrivateReadTemporarilyUnavailable,
                (51, 1): extra}
    response = b.get()
    assert response.status_code == code and response.json() == {'error': 'not_found' if code == 404 else 'service_unavailable'}
    assert b.counts == Counter(range(52))


def test_more_than_four_transients_never_create_a_second_wave():
    b = Bundle()
    b.faults = {(i, 1): PrivateReadTemporarilyUnavailable for i in (0, 5, 37, 45, 50)}
    response = b.get()
    assert response.status_code == 503 and response.json() == {'error': 'service_unavailable'}
    assert b.counts == Counter(range(52))


def test_upstream_change_during_recovery_cannot_validate_against_a_stale_snapshot():
    b = Bundle()
    # The latest backend manifest and returned bytes agree with each other, not with the signed revision.
    b.data[51] = b'new-data!'
    b.rows[51].update(sha256=sha256(b.data[51]).hexdigest(), byte_length=len(b.data[51]))
    b.faults = {(19, 1): PrivateReadTemporarilyUnavailable, (46, 1): PrivateReadTemporarilyUnavailable}
    response = b.get()
    assert response.status_code in {409, 412} and 'locator_identity' not in response.json()


def test_successful_recovery_is_request_local_and_does_not_hide_later_denial():
    b = Bundle()
    b.faults = {(17, 1): PrivateReadTemporarilyUnavailable, (50, 1): PrivateReadTemporarilyUnavailable}
    assert b.get().status_code == 200
    b.faults = {(7, 2): PrivateStorageDenied}
    response = b.get()
    assert response.status_code == 404 and response.json() == {'error': 'not_found'}
    assert b.counts == Counter({i: 2 + (i in {17, 50}) for i in range(52)})


def test_broken_snapshot_bytes_never_reach_the_source_port():
    b = Bundle()
    b.serialized += ' '
    response = b.get()
    assert response.status_code == 503 and response.json() == {'error': 'service_unavailable'}
    assert not b.counts


@pytest.mark.parametrize(('elapsed', 'code', 'n'), [(119.9, 200, 54), (120.0, 503, 52), (120.1, 503, 52)])
def test_first_recovery_admission_uses_elapsed_operation_time(monkeypatch, elapsed, code, n):
    b = Bundle()
    b.faults = {(5, 1): PrivateReadTemporarilyUnavailable, (37, 1): PrivateReadTemporarilyUnavailable}
    now = [900.0]
    monkeypatch.setattr('apps.api.dossier_journey.perf_counter', lambda: now[0])

    def finish_first_wave(_index, _attempt):
        if sum(b.counts.values()) == 52:
            now[0] = 900.0 + elapsed

    b.read_hook = finish_first_wave
    response = b.get()
    assert response.status_code == code and sum(b.counts.values()) == n


def test_expiry_between_recoveries_stops_further_admission(monkeypatch):
    b = Bundle()
    b.faults = {(5, 1): PrivateReadTemporarilyUnavailable, (37, 1): PrivateReadTemporarilyUnavailable}
    now = [700.0]
    monkeypatch.setattr('apps.api.dossier_journey.perf_counter', lambda: now[0])

    def advance_on_first_recovery(_index, attempt):
        if attempt == 2:
            now[0] = 820.0

    b.read_hook = advance_on_first_recovery
    response = b.get()
    assert response.status_code == 503 and sorted(b.counts.values()) == [1] * 51 + [2]


@pytest.mark.parametrize(('fault', 'code'), [(PrivateStorageDenied, 404), (bytes, 503), (PrivateStorageOutcomeUnknown, 503)])
def test_no_further_recovery_after_a_definitive_failure_on_a_retried_read(fault, code):
    b = Bundle()
    failed = (4, 17, 44)
    b.faults = {(i, 1): PrivateReadTemporarilyUnavailable for i in failed}
    b.faults.update({(i, 2): fault for i in failed})
    response = b.get()
    assert response.status_code == code and sorted(b.counts.values()) == [1] * 51 + [2]
    assert not {'before', 'locator_identity', 'paragraph_index'}.intersection(response.json())
