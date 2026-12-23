"""Independent wire-contract tests for bounded authenticated geometry batching.

Mock only HTTPS, not the live JourneyClient or geometry projection. The legacy
single-page path deliberately returns 500: high-cardinality remote reads must
use the exact signed batch instead of masking generic errors or repeating them.
"""
from collections import Counter
from hashlib import sha256
from json import dumps, loads
from threading import Lock
from uuid import uuid4

import pytest

from apps.api import dossier_journey
from apps.api.access_control import AccessRejected
from apps.api.litigation_live_journey import JourneyClient

SCHEMA = 'caseproof-signed-ocr-geometry-batch-v1'
MAX_RESPONSE = 16 * 1024 * 1024 + 8192


class BatchWire:
    def __init__(self, monkeypatch, *, n=52, mutate=None, faults=None, split_at=None, on_read=None):
        self.case = str(uuid4())
        # Same version may legitimately request two pages. Page 300 is a valid PDF
        # page even where stored geometry can only exist for lower physical pages.
        first = str(uuid4())
        self.plan = [(first if i < 2 else str(uuid4()), sha256(b'first' if i < 2 else str(i).encode()).hexdigest(),
                      300 if i == 1 else i % 20 + 1) for i in range(n)]
        self.indices = {(v, p): i for i, (v, _, p) in enumerate(self.plan)}
        self.calls = Counter()
        self.groups = []
        self.legacy = 0
        self.lock = Lock()
        self.mutate = mutate
        self.faults = faults or {}
        self.split_at = split_at
        self.on_read = on_read
        wire = self

        class Connection:
            def __init__(self, host, timeout):
                assert host.endswith('.supabase.co') and 0 < timeout <= 30

            def request(self, method, path, body, headers):
                assert method == 'POST'
                assert headers['Authorization'] == 'Bearer synthetic-actor'
                assert headers['apikey'] == 'sb_publishable_fake' and headers['Cache-Control'] == 'no-store'
                params = loads(body)
                if path == '/rest/v1/rpc/caseproof_signed_ocr_geometry':
                    # No status body contains data; generic 500 must be surfaced, not guessed.
                    with wire.lock:
                        wire.legacy += 1
                    self.status = 500
                    self.failure = None
                    return
                assert path == '/rest/v1/rpc/caseproof_signed_ocr_geometry_batch'
                assert set(params) == {'p_case', 'p_pages'} and params['p_case'] == wire.case
                entries = params['p_pages']
                assert isinstance(entries, list) and 1 <= len(entries) <= 8
                group = []
                for requested in entries:
                    assert set(requested) == {'version_id', 'original_sha256_hex', 'page_number'}
                    i = wire.indices[requested['version_id'], requested['page_number']]
                    assert requested['original_sha256_hex'] == wire.plan[i][1]
                    assert i not in group
                    group.append(i)
                self.group = tuple(group)
                with wire.lock:
                    wire.groups.append(self.group)
                    before = wire.calls[self.group]
                    wire.calls[self.group] += 1
                    if wire.on_read:
                        wire.on_read(self.group, before + 1)
                self.attempt = before + 1
                self.failure = wire.faults.get((self.group[0], self.attempt))
                self.status = self.failure if type(self.failure) is int else 200

            def getresponse(self):
                if isinstance(self.failure, type) and issubclass(self.failure, OSError):
                    raise self.failure('private upstream details')
                return self

            def read(self, limit):
                assert self.status == 200 and 0 < limit <= MAX_RESPONSE + 1
                if self.failure == 'overflow':
                    return b'x' * (MAX_RESPONSE + 1)
                rows = [wire.row(i) for i in self.group]
                result = {'schema': SCHEMA, 'state': 'complete', 'rows': rows}
                if wire.split_at and len(rows) > wire.split_at:
                    result = {'schema': SCHEMA, 'state': 'split_required', 'rows': []}
                if wire.mutate:
                    result = wire.mutate(result, self.group, self.attempt)
                return dumps(result, separators=(',', ':')).encode()

            def close(self):
                pass

        monkeypatch.setattr('apps.api.litigation_live_journey.http.client.HTTPSConnection', Connection)
        self.client = JourneyClient('sb_publishable_fake')

    def row(self, i):
        version, digest, page = self.plan[i]
        if i in {1, 13, 51}:
            return dict(version_id=version, page_number=page, original_sha256_hex=digest, present=False,
                        geometry_sha256_hex=None, coordinate_basis=None, word_count=None, payload=None)
        words = [{'left': 1 + i, 'top': 2, 'width': 3, 'height': 4}]
        payload = dumps(dict(schema='caseproof.ocr.geometry.v1', original_sha256=digest, page_number=page,
                             coordinate_basis='raster_px', words=words))
        return dict(version_id=version, page_number=page, original_sha256_hex=digest, present=True,
                    geometry_sha256_hex=sha256(payload.encode()).hexdigest(), coordinate_basis='raster_px',
                    word_count=1, payload=payload)

    def run(self):
        return dossier_journey._load_signed_geometry(self.client, 'synthetic-actor', self.plan, case_id=self.case)


def require_exact_projection(wire, result):
    found = {(version, int(page)): row['crop'] for version, by_page in result.items() for page, row in by_page.items()}
    expected = {(version, page) for i, (version, _, page) in enumerate(wire.plan) if i not in {1, 13, 51}}
    assert set(found) == expected
    for version, page in expected:
        i = wire.indices[version, page]
        assert found[version, page] == dict(page_number=page, left=1 + i, top=2, width=3, height=4,
                                            geometry_sha256=wire.row(i)['geometry_sha256_hex'])


def test_52_page_geometry_requests_no_more_than_seven_exact_signed_batches(monkeypatch):
    wire = BatchWire(monkeypatch)
    require_exact_projection(wire, wire.run())
    assert len(wire.groups) == 7 and wire.legacy == 0
    assert Counter(i for group in wire.groups for i in group) == Counter(range(52))


def test_only_explicit_transport_failures_are_recovered_and_successful_chunks_are_never_repeated(monkeypatch):
    wire = BatchWire(monkeypatch, faults={(0, 1): 503, (16, 1): TimeoutError})
    require_exact_projection(wire, wire.run())
    assert wire.legacy == 0 and len(wire.groups) == 9
    assert all(count == (2 if group[0] in {0, 16} else 1) for group, count in wire.calls.items())


@pytest.mark.parametrize('bad_status', [500, 429, OSError])
def test_generic_service_error_is_terminal_and_not_a_missing_sidecar_or_repeat(monkeypatch, bad_status):
    wire = BatchWire(monkeypatch, faults={(0, 1): 503, (16, 1): bad_status})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.legacy == 0
    assert all(count == 1 for count in wire.calls.values())


@pytest.mark.parametrize('status', [400, 401, 403, 404])
def test_whole_batch_denial_is_not_a_valid_authorized_absence(monkeypatch, status):
    wire = BatchWire(monkeypatch, faults={(0, 1): status, (16, 1): 503})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status in {404, 503} and wire.legacy == 0
    assert all(count == 1 for count in wire.calls.values())


@pytest.mark.parametrize('kind', ['missing', 'duplicate', 'extra', 'wrong-page', 'wrong-version', 'wrong-original',
                                 'forged-digest', 'words-count', 'wrong-basis', 'payload-page', 'absent-payload',
                                 'bad-present', 'wrong-schema', 'invalid-state', 'reordered', 'negative-left', 'zero-width', 'boolean-height', 'missing-top', 'outside-raster'])
def test_unverified_batch_response_cannot_fabricate_or_silently_drop_evidence(monkeypatch, kind):
    def mutate(result, group, attempt):
        if group[0] != 0:
            return result
        rows = result['rows']
        if kind == 'missing':
            rows.pop()
        elif kind == 'duplicate':
            rows[-1] = rows[0].copy()
        elif kind == 'extra':
            rows.append(rows[0].copy())
        elif kind == 'wrong-page':
            rows[0]['page_number'] = 250
        elif kind == 'wrong-version':
            rows[0]['version_id'] = str(uuid4())
        elif kind == 'wrong-original':
            rows[0]['original_sha256_hex'] = 'f' * 64
        elif kind == 'forged-digest':
            rows[0]['geometry_sha256_hex'] = '0' * 64
        elif kind == 'words-count':
            rows[0]['word_count'] = 2
        elif kind == 'wrong-basis':
            rows[0]['coordinate_basis'] = 'different_basis'
        elif kind == 'payload-page':
            obj = loads(rows[0]['payload'])
            obj['page_number'] = 250
            rows[0]['payload'] = dumps(obj)
            rows[0]['geometry_sha256_hex'] = sha256(rows[0]['payload'].encode()).hexdigest()
        elif kind in {'negative-left', 'zero-width', 'boolean-height', 'missing-top', 'outside-raster'}:
            obj = loads(rows[0]['payload'])
            word = obj['words'][0]
            if kind == 'missing-top':
                word.pop('top')
            elif kind == 'outside-raster':
                obj['image_width_px'] = obj['image_height_px'] = 1
            else:
                key, value = {'negative-left': ('left', -1), 'zero-width': ('width', 0),
                              'boolean-height': ('height', True)}[kind]
                word[key] = value
            rows[0]['payload'] = dumps(obj)
            rows[0]['geometry_sha256_hex'] = sha256(rows[0]['payload'].encode()).hexdigest()
        elif kind == 'absent-payload':
            rows[1]['payload'] = rows[0]['payload']
        elif kind == 'bad-present':
            rows[0]['present'] = 'true'
        elif kind == 'reordered':
            rows[:] = reversed(rows)
        elif kind == 'wrong-schema':
            result['schema'] = 'old-schema'
        else:
            result['state'] = 'maybe'
        return result

    wire = BatchWire(monkeypatch, mutate=mutate)
    with pytest.raises(AccessRejected):
        wire.run()
    assert wire.legacy == 0 and all(count == 1 for count in wire.calls.values())


def test_explicit_splitting_has_bounded_halves_and_no_unscoped_fallback(monkeypatch):
    wire = BatchWire(monkeypatch, n=8, split_at=2)
    require_exact_projection(wire, wire.run())
    assert wire.legacy == 0
    assert sorted(map(len, wire.groups)) == [2, 2, 2, 2, 4, 4, 8]
    assert all(count == 1 for count in wire.calls.values())


def test_single_page_split_request_fails_closed_and_never_loops(monkeypatch):
    wire = BatchWire(monkeypatch, n=1, mutate=lambda r, g, a: {'schema': SCHEMA, 'state': 'split_required', 'rows': []})
    with pytest.raises(AccessRejected):
        wire.run()
    assert wire.groups == [(0,)] and wire.legacy == 0


def test_oversize_transport_body_is_terminal_not_a_split_or_retry(monkeypatch):
    wire = BatchWire(monkeypatch, n=8, faults={(0, 1): 'overflow'})
    with pytest.raises(AccessRejected):
        wire.run()
    assert wire.groups == [tuple(range(8))] and wire.legacy == 0

@pytest.mark.parametrize('bad', ['empty', 'duplicate', 'nine', 'invalid-case', 'invalid-version', 'invalid-digest',
                                'zero-page', 'boolean-page', 'oversize-page'])
def test_invalid_batch_call_rejected_before_signed_network(monkeypatch, bad):
    wire = BatchWire(monkeypatch, n=9)
    plan, case = list(wire.plan[:2]), wire.case
    if bad == 'empty':
        plan = []
    elif bad == 'duplicate':
        plan = [plan[0], plan[0]]
    elif bad == 'nine':
        plan = wire.plan
    elif bad == 'invalid-case':
        case = 'forged'
    else:
        v, digest, page = plan[0]
        if bad == 'invalid-version':
            v = 'not-a-uuid'
        elif bad == 'invalid-digest':
            digest = 'not-a-sha256'
        elif bad == 'zero-page':
            page = 0
        elif bad == 'boolean-page':
            page = True
        else:
            page = 301
        plan[0] = (v, digest, page)
    with pytest.raises((AccessRejected, ValueError)):
        wire.client.read_geometry_batch('synthetic-actor', case, plan)
    assert wire.groups == [] and wire.legacy == 0

@pytest.mark.parametrize('bad_status', [503, TimeoutError, 500, OSError])
def test_failed_chunk_second_attempt_never_repeats_or_publishes_partial_geometry(monkeypatch, bad_status):
    wire = BatchWire(monkeypatch, faults={(0, 1): 503, (0, 2): bad_status})
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503
    assert wire.calls[tuple(range(8))] == 2 and max(wire.calls.values()) == 2 and wire.legacy == 0


def test_recovery_admission_budget_refuses_retries_after_first_wave_deadline(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(dossier_journey, 'perf_counter', lambda: clock[0])
    wire = BatchWire(monkeypatch, faults={(0, 1): 503})
    wire.on_read = lambda _group, _attempt: clock.__setitem__(0, 120.0) if len(wire.groups) == 7 else None
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and len(wire.groups) == 7 and max(wire.calls.values()) == 1
    assert wire.legacy == 0

def test_total_page_plan_over_disclosed_capacity_is_refused_before_any_network(monkeypatch):
    wire = BatchWire(monkeypatch, n=1001)
    with pytest.raises(AccessRejected):
        wire.run()
    assert wire.groups == [] and wire.legacy == 0


def test_queued_split_batches_do_not_start_after_elapsed_budget(monkeypatch):
    now = [900.0]
    monkeypatch.setattr(dossier_journey, 'perf_counter', lambda: now[0])
    wire = BatchWire(monkeypatch, split_at=1)

    def cross_deadline(group, attempt):
        if len(group) < 8 and len(wire.groups) > 7:
            now[0] = 1020.0

    wire.on_read = cross_deadline
    with pytest.raises(AccessRejected) as error:
        wire.run()
    assert error.value.http_status == 503 and wire.legacy == 0
    # Initial wave 7 chunks; at most the four already-admitted split workers
    # can reach the wire. No queued child or later wave may begin.
    assert 8 <= len(wire.groups) <= 11
    assert all(len(group) >= 2 for group in wire.groups)


@pytest.mark.parametrize(('fault', 'category', 'recovers'), [
    (400, 'HTTP400', False), (401, 'HTTP401', False), (403, 'HTTP403', False), (404, 'HTTP404', False),
    (429, 'HTTP429', False), (500, 'HTTP500', False), (502, 'HTTP502', True), (503, 'HTTP503', True),
    (504, 'HTTP504', True), (418, 'HTTP_OTHER', False), (TimeoutError, 'TYPED_IO', True),
    (OSError, 'OTHER_IO', False), ('overflow', 'BODY_LIMIT', False),
])
def test_batch_failure_diagnostic_is_fixed_allowlisted_category_not_raw_upstream(monkeypatch, capsys, fault, category, recovers):
    from scripts.dev_scale_evidence import load_timing

    monkeypatch.setenv('CASEPROOF_DEV_SCALE_PHASE_TRACE', 'YES')
    monkeypatch.setenv('CASEPROOF_SUPABASE_PROFILE', 'development')
    wire = BatchWire(monkeypatch, n=1, faults={(0, 1): fault})
    if recovers:
        require_exact_projection(wire, wire.run())
    else:
        with pytest.raises(AccessRejected):
            wire.run()
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith(f'DEV_SCALE_LOAD GEOMETRY_BATCH_{category} ') for line in lines)
    assert all(load_timing(line) == line for line in lines)
    assert not any(wire.case in line or 'synthetic-actor' in line or 'private upstream details' in line for line in lines)
    assert load_timing(f'DEV_SCALE_LOAD GEOMETRY_BATCH_{category} {wire.case}') is None
    assert load_timing('DEV_SCALE_LOAD GEOMETRY_BATCH_HTTP599 12') is None


@pytest.mark.parametrize('category', ['INVALID', 'INTEGRITY'])
def test_batch_validation_diagnostic_has_no_source_or_payload(monkeypatch, capsys, category):
    from scripts.dev_scale_evidence import load_timing

    monkeypatch.setenv('CASEPROOF_DEV_SCALE_PHASE_TRACE', 'YES')
    monkeypatch.setenv('CASEPROOF_SUPABASE_PROFILE', 'development')

    def mutate(result, group, attempt):
        if category == 'INVALID':
            result['rows'][0]['version_id'] = str(uuid4())
        else:
            result['rows'][0]['geometry_sha256_hex'] = '0' * 64
        return result

    wire = BatchWire(monkeypatch, n=1, mutate=mutate)
    with pytest.raises(AccessRejected):
        wire.run()
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith(f'DEV_SCALE_LOAD GEOMETRY_BATCH_{category} ') for line in lines)
    assert all(load_timing(line) == line for line in lines)
    assert all(wire.plan[0][0] not in line and wire.plan[0][1] not in line for line in lines)
    assert wire.groups == [(0,)] and wire.legacy == 0
