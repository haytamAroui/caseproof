"""Large signed-bundle transport: real handlers, mocked HTTPS only; never network."""
import http.client
import json
from collections import Counter
from hashlib import sha256
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from apps.api.dossier_journey import canonical
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from tests.test_scale_multi_read_gate import Bundle


class Wire:
    def __init__(self, monkeypatch, *, metadata=lambda block, q: block, storage=lambda data, i, n: (200, data)):
        self.bundle = b = Bundle()
        for i, row in enumerate(b.rows):
            row['media_type'] = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if not i else 'text/plain'
        report = json.loads(b.serialized)
        report['sources'] = b.rows
        report.pop('server_receipt')
        report['server_receipt'] = b.store.receipt(report)
        b.serialized = canonical(report)
        b.snapshot = sha256(b.serialized.encode()).hexdigest()
        b.store.client.library = SignedSourceLibrary(SignedOriginalsStorage('sb_publishable_fake'))
        self.lookups, self.nonces, self.gets = [], [], Counter()
        self.org = str(uuid4())
        self.lock = Lock()
        versions = [row['version_id'] for row in b.rows]
        bindings = [dict(org_id=self.org, case_id=b.case, document_id=row['document_id'], version_id=row['version_id'],
                         original_sha256_hex=row['sha256'], byte_length=row['byte_length'], media_type=row['media_type']) for row in b.rows]
        wire = self

        class Connection:
            def __init__(self, host, timeout):
                assert host.endswith('.supabase.co') and timeout == 12

            def request(self, method, path, headers, body=None):
                assert method == 'GET' and body is None and headers['Authorization'] == 'Bearer synthetic-actor'
                assert headers['Cache-Control'] == 'no-store' and headers['apikey'] == 'sb_publishable_fake'
                url = urlsplit(path)
                q = parse_qs(url.query)
                if url.path == '/rest/v1/caseproof_private_source_versions':
                    assert q['case_id'] == ['eq.' + b.case] and q['limit'] == ['53']
                    assert q['version_id'] == ['in.(' + ','.join(versions) + ')']
                    with wire.lock:
                        wire.lookups.append(path)
                        self.status, self.body = 200, json.dumps(metadata([r.copy() for r in reversed(bindings)], len(wire.lookups))).encode()
                else:
                    prefix = '/storage/v1/object/authenticated/caseproof-originals-dev/' + wire.org + '/' + b.case + '/'
                    assert url.path.startswith(prefix)
                    doc, ver, digest = url.path.removeprefix(prefix).split('/')
                    i = versions.index(ver)
                    assert doc == b.rows[i]['document_id'] and digest == b.rows[i]['sha256']
                    with wire.lock:
                        wire.nonces.append(q['cacheNonce'][0])
                        wire.gets[i] += 1
                        self.status, self.body = storage(b.data[i], i, wire.gets[i])

            def getresponse(self):
                return self

            def read(self, size):
                return self.body[:size]

            def close(self):
                pass

        monkeypatch.setattr(http.client, 'HTTPSConnection', Connection)


def test_52_object_reads_two_signed_view_queries_and_fresh_nonces(monkeypatch):
    w = Wire(monkeypatch, storage=lambda data, i, n: (503, b'') if n == 1 and i in {9, 21} else (200, data))
    res = w.bundle.get()
    assert res.status_code == 200 and res.json()['snapshot_hash'] == w.bundle.snapshot
    assert len(w.lookups) == 2 and w.lookups[0] == w.lookups[1]
    assert w.gets == Counter({i: 1 + (i in {9, 21}) for i in range(52)})
    assert len(set(w.nonces)) == 54


@pytest.mark.parametrize(('kind','code'), [('missing',404), ('duplicate',503), ('extra',503), ('alien',503),
                                          ('doc',503), ('digest',503), ('length',503), ('media',503), ('mixed_org',503)])
@pytest.mark.parametrize('which', [1, 2])
def test_pre_or_post_exact_metadata_never_fabricates_clearance(monkeypatch, kind, code, which):
    def metadata(rows, call):
        if call != which:
            return rows
        if kind == 'missing':
            return rows[:-1]
        if kind == 'duplicate':
            return [*rows[:-1], rows[0]]
        if kind == 'extra':
            return [*rows, rows[0]]
        column, value = {'alien': ('case_id', str(uuid4())), 'doc': ('document_id', str(uuid4())),
                         'digest': ('original_sha256_hex', 'a' * 64), 'length': ('byte_length', 123),
                         'mixed_org': ('org_id', str(uuid4())), 'media': ('media_type', 'image/png')}[kind]
        rows[0][column] = value
        return rows
    w = Wire(monkeypatch, metadata=metadata)
    res = w.bundle.get()
    assert res.status_code == code and 'paragraph_index' not in res.json()
    assert len(w.lookups) == which and sum(w.gets.values()) == (0 if which == 1 else 52)


@pytest.mark.parametrize('fault', ['denied', 'corrupt'])
def test_other_object_denial_or_same_length_corruption_still_blocks_anchor(monkeypatch, fault):
    def storage(raw, i, _):
        if i == 3:
            return 504, b''
        if i == 43:
            return (403, b'') if fault == 'denied' else (200, bytes(len(raw)))
        return 200, raw
    w = Wire(monkeypatch, storage=storage)
    res = w.bundle.get()
    assert res.status_code == (404 if fault == 'denied' else 503)
    assert w.gets == Counter(range(52)) and len(w.lookups) == 1


def test_unreadable_metadata_never_retry_as_object_error(monkeypatch):
    def down(rows, n):
        if n == 2:
            raise TimeoutError('do-not-expose')
        return rows
    w = Wire(monkeypatch, metadata=down)
    res = w.bundle.get()
    assert res.status_code == 503 and res.json() == {'error':'service_unavailable'}
    assert w.gets == Counter(range(52)) and len(w.lookups) == 2


def test_replaced_active_member_after_complete_signed_metadata_fence_is_not_old_snapshot(monkeypatch):
    w = Wire(monkeypatch)
    original_manifest = w.bundle.store.client.bundle_manifest
    calls = []
    def manifest(bearer, case):
        rows = [r.copy() for r in original_manifest(bearer, case)['sources']]
        if calls:
            rows[5]['role'] = 'draft'
        calls.append(True)
        return {'sources': rows}
    w.bundle.store.client.bundle_manifest = manifest
    assert w.bundle.get().status_code == 409 and len(calls) == 2
    assert w.gets == Counter(range(52)) and len(w.lookups) == 2

