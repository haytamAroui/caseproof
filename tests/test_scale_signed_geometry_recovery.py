"""Exercise the read-only, real signed geometry RPC transport at 52-page scale."""
from collections import Counter
from hashlib import sha256
from json import dumps, loads
from threading import Lock
from time import sleep
from uuid import uuid4

import pytest

from apps.api import dossier_journey
from apps.api.access_control import AccessRejected
from apps.api.litigation_live_journey import JourneyClient


class GeometryWire:
    def __init__(self, monkeypatch, *, n=52, faults=None, on_read=None, allow_error_body=False):
        self.plan = [(str(uuid4()), sha256(str(i).encode()).hexdigest(), i % 20 + 1) for i in range(n)]
        self.indices = {(version, page): i for i, (version, _, page) in enumerate(self.plan)}
        self.calls = Counter()
        self.concurrent = self.maximum = 0
        self.lock = Lock()
        self.faults = faults or {}
        self.on_read = on_read
        wire = self

        class Connection:
            def __init__(self, host, timeout):
                assert host.endswith('.supabase.co') and timeout == 15
                self.index = None

            def request(self, method, path, body, headers):
                assert method == 'POST' and path == '/rest/v1/rpc/caseproof_signed_ocr_geometry'
                assert headers['Authorization'] == 'Bearer synthetic-actor'
                assert headers['apikey'] == 'sb_publishable_fake' and headers['Cache-Control'] == 'no-store'
                params = loads(body)
                assert set(params) == {'p_version', 'p_page'}
                index = wire.indices[(params['p_version'], params['p_page'])]
                self.index = index
                with wire.lock:
                    wire.calls[index] += 1
                    attempt = wire.calls[index]
                    wire.concurrent += 1
                    wire.maximum = max(wire.maximum, wire.concurrent)
                    if wire.on_read:
                        wire.on_read(index, attempt)
                self.fault = fault = wire.faults.get((index, attempt))
                self.status = fault if type(fault) is int else 200

            def getresponse(self):
                sleep(.003)
                if isinstance(self.fault, type) and issubclass(self.fault, OSError):
                    raise self.fault('private network detail')
                return self

            def read(self, limit):
                # Reading a denied/error response body could turn its already
                # observed HTTP status into a misleading transport timeout.
                if self.status != 200 and allow_error_body:
                    return b'{}'
                assert self.status == 200 and limit == 8 * 1024 * 1024 + 2048
                if self.fault == 'absent':
                    return b'[]'
                if self.fault == 'malformed':
                    return b'not-json'
                _, digest, page = wire.plan[self.index]
                if self.fault == 'wrong-page':
                    page += 1
                original = 'f' * 64 if self.fault == 'wrong-original' else digest
                payload = dumps({'schema': 'caseproof.ocr.geometry.v1', 'original_sha256': original,
                                 'page_number': page, 'coordinate_basis': 'raster_px',
                                 'words': [{'left': 1, 'top': 2, 'width': 3, 'height': 4}]})
                digest = sha256(payload.encode()).hexdigest()
                row = dict(original_sha256_hex=original, geometry_sha256_hex=digest, page_number=page,
                           word_count=1, coordinate_basis='raster_px', payload=payload)
                if self.fault == 'corrupt':
                    row['geometry_sha256_hex'] = '0' * 64
                return dumps([row]).encode()

            def close(self):
                if self.index is not None:
                    with wire.lock:
                        wire.concurrent -= 1

        monkeypatch.setattr('apps.api.litigation_live_journey.http.client.HTTPSConnection', Connection)
        self.client = JourneyClient('sb_publishable_fake')

    def run(self):
        return dossier_journey._load_signed_geometry(self.client, 'synthetic-actor', self.plan)


@pytest.mark.parametrize('bad', [(0, 51), (2, 19, 25, 50)])
def test_real_geometry_rpc_recovers_only_failed_read_slots_and_keeps_all_page_bindings(monkeypatch, bad):
    faults = {(i, 1): fault for i, fault in zip(bad, [503, TimeoutError, 504, ConnectionResetError], strict=False)}
    wire = GeometryWire(monkeypatch, faults=faults)
    geometry = wire.run()
    assert wire.calls == Counter({i: 1 + (i in bad) for i in range(52)})
    assert 1 < wire.maximum <= 8 and wire.concurrent == 0
    assert len(geometry) == 52
    for version, _, page in wire.plan:
        assert geometry[version][str(page)]['crop']['page_number'] == page


def test_more_than_four_geometry_transients_never_create_second_wave(monkeypatch):
    wire = GeometryWire(monkeypatch, faults={(i, 1): 503 for i in range(5)})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.calls == Counter(range(52))


@pytest.mark.parametrize('fault', [500, 429, OSError])
def test_unknown_service_error_vetoes_multi_read_recovery(monkeypatch, fault):
    wire = GeometryWire(monkeypatch, faults={(3, 1): 503, (9, 1): TimeoutError, (15, 1): fault})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.calls == Counter(range(52))


@pytest.mark.parametrize('fault', ['absent', 'malformed', 'corrupt', 'wrong-page', 'wrong-original', 401, 403, 404])
def test_denied_or_invalid_geometry_never_becomes_evidence_and_never_retries(monkeypatch, fault):
    wire = GeometryWire(monkeypatch, faults={(51, 1): fault, (3, 1): 502})
    geometry = wire.run()
    assert wire.plan[51][0] not in geometry and wire.plan[3][0] in geometry
    assert len(geometry) == 51 and wire.calls == Counter({i: 1 + (i == 3) for i in range(52)})


@pytest.mark.parametrize('fault', [503, TimeoutError, 500, OSError])
def test_exhausted_or_unknown_recovery_never_creates_geometry(monkeypatch, fault):
    wire = GeometryWire(monkeypatch, faults={(2, 1): 503, (5, 1): 502, (2, 2): fault})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.calls == Counter({i: 1 + (i == 2) for i in range(52)})


@pytest.mark.parametrize('elapsed,expected', [(119.9, 54), (120.0, 52)])
def test_geometry_recovery_respects_elapsed_admission_budget(monkeypatch, elapsed, expected):
    now = [900.0]
    monkeypatch.setattr(dossier_journey, 'perf_counter', lambda: now[0])
    wire = GeometryWire(monkeypatch, faults={(1, 1): 503, (2, 1): 504})
    wire.on_read = lambda _i, _n: now.__setitem__(0, 900.0 + elapsed) if sum(wire.calls.values()) == 52 else None
    if expected == 52:
        with pytest.raises(AccessRejected) as error:
            wire.run()
        assert error.value.http_status == 503
    else:
        assert len(wire.run()) == 52
    assert sum(wire.calls.values()) == expected


def test_small_geometry_read_has_at_most_one_transient_recovery(monkeypatch):
    wire = GeometryWire(monkeypatch, n=3, faults={(1, 1): 503, (2, 1): 504})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.calls == Counter(range(3))


def test_geometry_rpc_503_is_service_unavailable_not_masked_absence(monkeypatch):
    wire = GeometryWire(monkeypatch, n=1, faults={(0, 1): 503}, allow_error_body=True)
    version, _, page = wire.plan[0]
    with pytest.raises(AccessRejected) as error:
        wire.client.read_geometry('synthetic-actor', version, page)
    assert error.value.http_status == 503 and wire.calls == Counter({0: 1})


def test_transient_followed_by_definitive_sidecar_denial_leaves_no_geometry(monkeypatch):
    wire = GeometryWire(monkeypatch, n=3, faults={(1, 1): 503, (1, 2): 404})
    geometry = wire.run()
    assert len(geometry) == 2 and wire.plan[1][0] not in geometry
    assert wire.calls == Counter({0: 1, 1: 2, 2: 1})


def test_deadline_between_geometry_recoveries_stops_further_admission(monkeypatch):
    now = [900.0]
    monkeypatch.setattr(dossier_journey, 'perf_counter', lambda: now[0])
    wire = GeometryWire(monkeypatch, faults={(1, 1): 503, (2, 1): 504})
    wire.on_read = lambda _i, n: now.__setitem__(0, 1020.0) if n == 2 else None
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.calls == Counter({i: 1 + (i == 1) for i in range(52)})


def test_real_transport_rejects_a_valid_digest_for_wrong_requested_page(monkeypatch):
    wire = GeometryWire(monkeypatch, n=1, faults={(0, 1): 'wrong-page'})
    version, _, page = wire.plan[0]
    with pytest.raises(AccessRejected) as error:
        wire.client.read_geometry('synthetic-actor', version, page)
    assert error.value.http_status == 404 and wire.calls == Counter({0: 1})


def test_geometry_diagnostic_markers_only_expose_fixed_phase_and_elapsed_bound():
    from scripts.dev_scale_evidence import load_timing

    for phase in ('GEOMETRY_START', 'GEOMETRY_RETRY', 'GEOMETRY_UNAVAILABLE'):
        assert load_timing(f'DEV_SCALE_LOAD {phase} 12') == f'DEV_SCALE_LOAD {phase} 12'
        assert load_timing(f'DEV_SCALE_LOAD {phase} private-id') is None
        assert load_timing(f'DEV_SCALE_LOAD {phase} 600001') is None
