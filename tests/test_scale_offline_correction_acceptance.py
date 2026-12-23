"""Maximum-scale FR/NL acceptance, real routers/parser/receipts, disposable hosted ports.

This test never accesses hosted Supabase or Requesty. It exercises application
contracts, not the database's RLS/RPC implementation or provider latency.
"""
from __future__ import annotations

import base64
import io
import os
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from json import dumps, loads
from threading import Lock
from time import perf_counter, sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest
from docx import Document
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.data_rights import RightsPolicy
from apps.api import dossier_journey
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.dossier_export_release import verify_signed_export_artifact
from apps.api.dossier_journey import DossierStore, canonical, create_dossier_router
from apps.api.litigation_live_journey import JourneyClient
from apps.api.signed_document_parse import parse_verified_original
from apps.api.signed_supabase_originals import PrivateObjectNotVisible, PrivateReadTemporarilyUnavailable
from infrastructure.parsers.engines import parse_pdf
from infrastructure.parsers.pdf_ocr import OCRUnavailable
from scripts.dossier_live_acceptance import fixture_correction_command
from scripts.synthetic_scale_fixture import check_scale_report, complete_bindings, make_bundle
from tests.fixtures.dossier_journey import confirmation


def digest(raw):
    return sha256(raw).hexdigest()


class OfflineStore(DossierStore):
    """Strict stateful test transport; application code is not replaced."""

    def __init__(self, bundle):
        self.case = str(uuid4())
        self.actor = str(uuid4())
        self.rows = [dict(src.metadata(), filename=src.filename, version_id=str(uuid4()),
                          document_id=str(uuid4()), version_number=1) for src in bundle]
        self.originals = {row['version_id']: src.content for row, src in zip(self.rows, bundle, strict=True)}
        self.confirmation = self.pending = self.revoked_version = None
        self.reservations, self.snapshots, self.decisions, self.releases = {}, {}, {}, {}
        self.head = ''
        self.denied = False
        self.write_counts = Counter()
        self.source_calls = Counter()
        self.rights_calls = Counter()
        self.fail_once = set()
        self.receipt_key = b'isolated-synthetic-test-receipt-key'
        self.rights_gate = SignedRightsGate(SignedRightsPolicyReader('sb_publishable_fake'))
        self.revisions = SimpleNamespace(reserve=self.reserve, activate=self.activate,
                                         verifier=SimpleNamespace(verify_bearer=self.identity))
        self.client = SimpleNamespace(bundle_manifest=self.manifest,
                                      library=SimpleNamespace(read=self.read, put_once=self.put),
                                      read_geometry=self.geometry)
        self.visual = SimpleNamespace(inspect=self.visual_unavailable)

    def auth(self, bearer, case):
        if bearer != 'synthetic-owner' or case != self.case or self.denied:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    def identity(self, bearer):
        self.auth(bearer, self.case)
        return SimpleNamespace(subject_id=self.actor)

    def signature(self):
        return digest(canonical(self.rows).encode())

    def manifest(self, bearer, case):
        self.auth(bearer, case)
        return {'sources': deepcopy(self.rows)}

    def geometry(self, bearer, version, page):
        self.auth(bearer, self.case)
        # No fabricated sidecar. Missing visual evidence remains unassessed.
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    def visual_unavailable(self, *args, **kwargs):
        raise OCRUnavailable('local_synthetic_visual_port_unavailable')

    def get_row(self, document, version):
        rows = [*self.rows, *([self.pending] if self.pending else [])]
        return next((r for r in rows if (r['document_id'], r['version_id']) == (document, version)), None)

    def policy(self, *, bearer, case_id, document_id, version_id):
        self.auth(bearer, case_id)
        self.rights_calls[version_id] += 1
        sleep(0.005)  # deterministic fixture-port delay, not a hosted latency measurement
        if version_id == self.revoked_version or not self.get_row(document_id, version_id):
            return None
        return RightsPolicy(1, 'synthetic mandate', {'process': True, 'export': True})

    def read(self, *, bearer, case_id, document_id, version_id):
        self.auth(bearer, case_id)
        self.source_calls[version_id] += 1
        sleep(0.01)  # exercise bounded read concurrency with nonzero latency
        if version_id in self.fail_once:
            self.fail_once.remove(version_id)
            raise PrivateReadTemporarilyUnavailable('synthetic interrupted GET')
        if not self.get_row(document_id, version_id) or version_id not in self.originals:
            raise PrivateObjectNotVisible('synthetic scoped source absent')
        return self.originals[version_id]

    def put(self, *, bearer, case_id, document_id, version_id, data):
        self.auth(bearer, case_id)
        row = self.get_row(document_id, version_id)
        assert row and row is self.pending and len(data) == row['byte_length'] and digest(data) == row['sha256']
        assert version_id not in self.originals
        self.originals[version_id] = data
        self.write_counts['bytes'] += 1

    def rpc(self, bearer, case, action, data=None):
        self.auth(bearer, case)
        if action == 'context':
            return {'bundle_signature': self.signature(), 'confirmation': deepcopy(self.confirmation)}
        if action == 'confirm':
            assert data['bundle_signature'] == self.signature()
            self.confirmation = {**deepcopy(data), 'reviewer_id': self.actor, 'timestamp': '2026-01-01T10:00:00Z'}
            self.write_counts['confirm'] += 1
            return deepcopy(self.confirmation)
        pin = data['snapshot_hash']
        if action == 'snapshot':
            assert pin == digest(data['serialized'].encode())
            self.snapshots[pin] = data['serialized']
            self.head = pin
            return {}
        if action in ('read', 'historical_read'):
            if pin not in self.snapshots or (action == 'read' and pin != self.head):
                raise HTTPException(412, 'stale synthetic snapshot')
            return {'serialized': self.snapshots[pin]}
        if action == 'decisions':
            return {'decisions': deepcopy(self.decisions.get(pin, []))}
        if action == 'review':
            assert pin == self.head
            row = {**deepcopy(data), 'reviewer_id': self.actor, 'timestamp': '2026-01-01T10:00:00Z'}
            self.decisions.setdefault(pin, []).append(row)
            self.write_counts['review'] += 1
            return row
        raise AssertionError(action)

    def reserve(self, bearer, case, request, action, data):
        self.auth(bearer, case)
        state = self.reservations.get(request)
        if state is not None and state['command_sha256'] != data['command_sha256']:
            raise HTTPException(409, 'changed command')
        if action == 'status':
            return deepcopy(state or {'state': 'absent'})
        assert action == 'reserve' and data['snapshot_hash'] == self.head
        assert data['parent_version_id'] == self.rows[0]['version_id']
        assert data['parent_sha256'] == self.rows[0]['sha256']
        assert any(row['reference_id'] == data['reference_id'] for row in self.decisions[self.head])
        if state is None:
            version = str(uuid4())
            self.pending = {**self.rows[0], 'version_id': version, 'version_number': 2,
                            'sha256': data['sha256'], 'byte_length': data['byte_length']}
            state = {**data, 'state': 'reserved', 'document_id': self.pending['document_id'], 'version_id': version,
                     'parent_snapshot_hash': data['snapshot_hash'], 'original_sha256': data['sha256']}
            self.reservations[request] = state
            self.write_counts['reserve'] += 1
        return deepcopy(state)

    def activate(self, bearer, case, request, digest_, length):
        self.auth(bearer, case)
        state = self.reservations[request]
        assert state['state'] == 'reserved' and digest_ == state['original_sha256'] and length == state['byte_length']
        assert digest(self.originals[state['version_id']]) == digest_
        self.rows[0] = self.pending
        self.pending = self.confirmation = None
        self.head = ''
        state['state'] = 'active'
        self.write_counts['activate'] += 1
        return deepcopy(state)

    def release_actor(self, bearer):
        self.auth(bearer, self.case)
        return {'actor_id': self.actor, 'actor_label': 'synthetic@example.test', 'actor_label_type': 'confirmed_email'}

    def export_rpc(self, bearer, case, action, release_id, data):
        self.auth(bearer, case)
        if action == 'authorize':
            return {'authorized': True}
        saved = self.releases.get(release_id)
        if action == 'status':
            return deepcopy(saved['status'] if saved else {'state': 'absent'})
        if action == 'release':
            manifest = data['manifest']
            assert self.head == manifest['snapshot_hash'] and data['human_decisions'] == self.decisions[self.head]
            assert manifest['brief_id'] == self.rows[0]['version_id'] and len(manifest['sources']) == 52
            assert self.verify_receipt({k: v for k, v in manifest.items() if k != 'server_receipt'}, manifest['server_receipt'])
            for k, raw in data['contents'].items():
                assert digest(base64.b64decode(raw, validate=True)) == manifest['artifacts'][k]['sha256']
            status = {'state': 'released', 'release_id': release_id, 'brief_id': manifest['brief_id'],
                      'snapshot_hash': self.head, 'manifest': manifest}
            self.releases[release_id] = {'status': status, 'contents': data['contents']}
            self.write_counts['release'] += 1
            return deepcopy(status)
        if action == 'artifact' and saved:
            return {'manifest': deepcopy(saved['status']['manifest']), 'content_base64': saved['contents'][data['format']]}
        raise AssertionError(action)


@pytest.mark.parametrize('lang', ['fr', 'nl'])
@pytest.mark.parametrize('real_visual', [False, pytest.param(True, marks=pytest.mark.skipif(
    os.getenv('CASEPROOF_OFFLINE_SCALE_REAL_VISUAL') != 'YES', reason='optional local isolated OCR binaries'))])
def test_maximum_synthetic_dossier_correction_review_release_and_revoke(monkeypatch, lang, real_visual):
    fixture, bundle = make_bundle(lang, 'limit')
    store = OfflineStore(bundle)
    original_rows = deepcopy(store.rows)
    scan_row = original_rows[3]
    scan_artifacts = {}
    if real_visual:
        from application.litigation.ocr_cache import InMemoryOCRPageCache
        from infrastructure.parsers.ocr_geometry_sidecar import verify_page_geometry
        from infrastructure.parsers.pdf_ocr import LocalPDFOCR
        from infrastructure.parsers.pdf_visual_fidelity import PDFVisualFidelity

        store.visual = PDFVisualFidelity()
        store.ocr_cache = InMemoryOCRPageCache()
        # Ingest the true scan with the same OCR geometry conversion used in DEV.
        # Persist only into this disposable test port, never external Storage.
        def save_geometry(ref, payload):
            assert verify_page_geometry(ref, payload)['words']
            scan_artifacts[ref.page_number] = (ref, payload.decode())
        class ScanParser:
            def parse(self, source):
                return parse_pdf(source.content)
        parse_verified_original(document_id=scan_row['document_id'], version_id=scan_row['version_id'],
                                data=bundle[3].content, media_type=scan_row['media_type'],
                                parser=ScanParser(), ocr=LocalPDFOCR(), persist_geometry=save_geometry)
        assert 1 in scan_artifacts

    # Use the actual signed geometry and rights batch HTTP clients throughout
    # the full 1,000-page route test. The remote authorized ports are simulated.
    # The real OCR branch verifies the exact encoded geometry and page digest.
    client = JourneyClient('sb_publishable_fake')
    client.library = store.client.library
    client.bundle_manifest = store.manifest
    store.client = client
    batch_groups = Counter()
    rights_groups = Counter()
    single_rights = Counter()
    batch_lock = Lock()
    injected = []
    def policy_projection(document, version):
        policy = store.policy(bearer='synthetic-owner', case_id=store.case,
                              document_id=document, version_id=version)
        if policy is None:
            return {'policy_status': 'missing'}
        return {'policy_status': 'present', 'policy_version': policy.version,
                'origin': policy.origin, 'classification': policy.classification,
                'authorization_reference_present': policy.authorization_reference is not None,
                **{action: policy.permissions.get(action, False)
                   for action in ('process', 'indexForSearch', 'useAcrossMatters', 'export')}}

    class SignedConnection:
        def __init__(self, host, timeout):
            assert host.endswith('.supabase.co') and 0 < timeout <= 30

        def request(self, method, path, body, headers):
            assert method == 'POST'
            assert headers['apikey'] == 'sb_publishable_fake' and headers['Cache-Control'] == 'no-store'
            assert headers['Authorization'] == 'Bearer synthetic-owner'
            data = loads(body)
            assert data['p_case'] == store.case
            if path == '/rest/v1/rpc/caseproof_rights_bundle_snapshot':
                assert set(data) == {'p_case', 'p_sources'}
                identities = data['p_sources']
                assert 2 <= len(identities) <= 52
                assert all(set(identity) == {'document_id', 'version_id'} for identity in identities)
                versions = tuple(identity['version_id'] for identity in identities)
                assert len(set(versions)) == len(identities)
                rights_groups[versions] += 1
                self.status = 200
                self.data = dumps({'case_id': store.case, 'sources': [
                    {**identity, 'policy': policy_projection(identity['document_id'], identity['version_id'])}
                    for identity in identities
                ]}).encode()
                return
            if path == '/rest/v1/rpc/caseproof_rights_current':
                assert set(data) == {'p_case', 'p_document', 'p_version'}
                single_rights[data['p_version']] += 1
                self.status = 200
                self.data = dumps(policy_projection(data['p_document'], data['p_version'])).encode()
                return
            assert path == '/rest/v1/rpc/caseproof_signed_ocr_geometry_batch'
            assert set(data) == {'p_case', 'p_pages'} and data['p_case'] == store.case
            assert 1 <= len(data['p_pages']) <= 8
            keys = tuple((item['version_id'], item['page_number']) for item in data['p_pages'])
            assert len(set(keys)) == len(keys)
            entries = []
            for item in data['p_pages']:
                version, page = item['version_id'], item['page_number']
                row = next(r for r in store.rows if r['version_id'] == version)
                assert row['role'] == 'exhibit' and item['original_sha256_hex'] == row['sha256']
                policy = store.policy(bearer='synthetic-owner', case_id=store.case, document_id=row['document_id'], version_id=version)
                assert policy is not None
                found = scan_artifacts.get(page) if version == scan_row['version_id'] else None
                if found is None:
                    entries.append({**item, 'present': False, 'geometry_sha256_hex': None, 'coordinate_basis': None,
                                    'word_count': None, 'payload': None})
                else:
                    ref, payload = found
                    entries.append({**item, 'present': True, 'geometry_sha256_hex': ref.geometry_sha256,
                                    'coordinate_basis': ref.coordinate_basis, 'word_count': ref.word_count, 'payload': payload})
            with batch_lock:
                batch_groups[keys] += 1
                if not injected:
                    injected.append(keys)
                    self.status = 503  # one genuine explicit transient batch failure
                    return
            self.status = 200
            self.data = dumps({'schema': 'caseproof-signed-ocr-geometry-batch-v1', 'state': 'complete', 'rows': entries}).encode()

        def getresponse(self):
            return self

        def read(self, limit):
            assert self.status == 200 and 0 < limit <= 16 * 1024 * 1024 + 8192 + 1
            return self.data[:limit]

        def close(self):
            pass

    monkeypatch.setattr('apps.api.litigation_live_journey.http.client.HTTPSConnection', SignedConnection)

    class Parser:
        def parse(self, source):
            return parse_pdf(source.content)

    # Same actual PDF engine, only the external OS worker process replaced for
    # explicitly generated fixture PDFs. Never a stub page count or parser result.
    monkeypatch.setattr(dossier_journey, 'parse_verified_original', lambda **kw: parse_verified_original(**kw, parser=Parser()))
    app = FastAPI()
    app.include_router(create_dossier_router(store))

    @app.exception_handler(AccessRejected)
    async def rejected(_: Request, error: AccessRejected):
        return JSONResponse({'error': error.code.value}, status_code=error.http_status)

    api = TestClient(app)
    headers = {'Authorization': 'Bearer synthetic-owner'}
    base = f"/v2/matters/{store.case}/briefs/{original_rows[0]['version_id']}/dossier"

    def request(method, url, payload=None, *, extra=None, code=200, token=headers):
        response = api.request(method, url, json=payload, headers={**token, **(extra or {})})
        assert response.status_code == code, (method, url.rsplit('/', 1)[-1], response.status_code, response.text[:300])
        return response.json()

    def confirm(current, prefix):
        payload = complete_bindings(confirmation(current['bundle_signature'], str(uuid4()), original_rows[2]['version_id'],
                                                  original_rows[3]['version_id'], fixture=fixture), original_rows, fixture)
        request('POST', prefix + '/confirmation', payload)
        checked = request('GET', prefix)
        check_scale_report(checked, original_rows, 'limit')
        return checked

    def review(prefix, report, row):
        req = str(uuid4())
        request('POST', prefix + '/reviews', {
            'snapshot_hash': report['snapshot_hash'], 'reference_id': row['reference_id'], 'request_id': req,
            'decision': 'CONFIRMED_QUALIFIED', 'rationale': 'Synthetic review of the exact bound reference',
            'reviewed_region_ids': [r['region_id'] for r in row.get('visual_assessment', {}).get('regions', [])],
        }, extra={'If-Match': 'snapshot_id:' + report['snapshot_hash'], 'Idempotency-Key': req})
        return req

    start = perf_counter()
    before = request('GET', base)
    current = confirm(before, base)
    if real_visual:
        scan = current['findings'][1]
        assert scan['ocr_uncertainty'] == 'requires_human_confirmation' and scan['ocr_crop']
    assert len(injected) == 1 and batch_groups[injected[0]] == 2
    assert len(batch_groups) >= 7 and sum(batch_groups.values()) <= 10
    first = current['findings'][0]
    path = base + f"/snapshots/{current['snapshot_hash']}/references/{first['reference_id']}/correction-anchor"
    failures = {original_rows[17]['version_id'], original_rows[37]['version_id']}
    store.source_calls.clear()
    store.fail_once = failures.copy()
    anchor = request('GET', path)
    assert store.source_calls == Counter({r['version_id']: 1 + (r['version_id'] in failures) for r in original_rows})
    # A same-size altered last exhibit must fail, even though the draft was unchanged.
    version = original_rows[-1]['version_id']
    exact = store.originals[version]
    store.originals[version] = exact[:-1] + bytes([exact[-1] ^ 1])
    request('GET', path, code=503)
    store.originals[version] = exact
    command = fixture_correction_command(anchor, first, current, bundle[0], fixture=fixture)
    bound = {'If-Match': 'snapshot_id:' + command['snapshot_hash'], 'Idempotency-Key': command['request_id']}
    request('POST', base + '/corrections/commit', command, extra=bound, code=409)
    assert not store.reservations
    review(base, current, first)
    request('POST', base + '/corrections/commit', command, extra=bound, code=404,
            token={'Authorization': 'Bearer foreign'})
    assert not store.reservations
    preview = request('POST', base + '/corrections/preview', {k: v for k, v in command.items() if k != 'request_id'}, extra=bound)
    assert not preview['committed']
    reg = request('POST', base + '/corrections/commit', command, extra=bound)
    assert reg['committed'] and reg['original_sha256'] == preview['derivative_sha256']
    replay = request('POST', base + '/corrections/commit', command, extra=bound)
    assert replay['version_id'] == reg['version_id']
    assert store.write_counts['reserve'] == store.write_counts['activate'] == store.write_counts['bytes'] == 1
    assert digest(store.originals[original_rows[0]['version_id']]) == original_rows[0]['sha256']
    assert store.rows[1:] == original_rows[1:]
    revised = base.replace(original_rows[0]['version_id'], reg['version_id'])
    request('POST', base + '/recheck', code=409)
    request('GET', base + '/export?snapshot_hash=' + current['snapshot_hash'], code=412)
    rechecked = request('POST', revised + '/recheck')
    assert rechecked['snapshot_hash'] != current['snapshot_hash'] and rechecked['coverage']['checked'] == 0
    for src in original_rows[1:]:
        readback = api.get(revised + '/sources/' + src['version_id'] + '/original', headers=headers)
        assert readback.status_code == 200 and digest(readback.content) == src['sha256']
    prior_batch_reads, prior_single_reads = sum(rights_groups.values()), sum(single_rights.values())
    reopened = request('GET', revised + '/export?snapshot_hash=' + rechecked['snapshot_hash'])
    assert reopened['human_decisions'] == []
    assert sum(rights_groups.values()) == prior_batch_reads + 1
    assert sum(single_rights.values()) == prior_single_reads
    final = confirm(reopened, revised)
    assert final['findings'][0]['identity'] != 'resolved'
    row = next(f for f in reversed(final['findings']) if f['technical_check'] == 'checked')
    req = review(revised, final, row)
    reviewed = request('GET', revised + '/export?snapshot_hash=' + final['snapshot_hash'])
    assert [r['request_id'] for r in reviewed['human_decisions']] == [req]
    release_id = str(uuid4())
    payload = {'release_id': release_id, 'snapshot_hash': final['snapshot_hash'], 'release_type': 'partial_review',
               'partial_acknowledged': True, 'release_acknowledged': True, 'acknowledgement_version': 'caseproof-release-ack-v1'}
    # Revocation of the final exhibit must deny even when all other 51 sources allow.
    store.revoked_version = original_rows[-1]['version_id']
    request('POST', revised + '/releases', payload, code=404)
    assert not store.releases
    store.revoked_version = None
    release = request('POST', revised + '/releases', payload)
    assert release == request('POST', revised + '/releases', payload) and store.write_counts['release'] == 1
    artifact_path = revised + f'/releases/{release_id}/artifacts/docx'
    exported = api.get(artifact_path, headers=headers)
    assert exported.status_code == 200 and release['manifest']['artifacts']['docx']['sha256'] == digest(exported.content)
    report = verify_signed_export_artifact(release['manifest'], exported.content, kind='docx', verify_receipt=store.verify_receipt,
                                          expected_case_id=store.case, expected_brief_id=reg['version_id'],
                                          expected_snapshot_hash=final['snapshot_hash'], expected_release_id=release_id,
                                          expected_source_sha256=reg['original_sha256'], expected_review_request_ids=[req],
                                          expected_review_sha256=digest(canonical(reviewed['human_decisions']).encode()))
    assert report['verified'] and fixture.reference.removesuffix('1') + '99' in Document(io.BytesIO(exported.content)).paragraphs[0].text
    saved = store.releases[release_id]
    original_artifact = saved['contents']['docx']
    saved['contents']['docx'] = base64.b64encode(exported.content + b'tampered').decode('ascii')
    assert api.get(artifact_path, headers=headers).status_code == 503
    saved['contents']['docx'] = original_artifact
    original_receipt = saved['status']['manifest']['server_receipt']
    saved['status']['manifest']['server_receipt'] = '0' * 64
    assert api.get(artifact_path, headers=headers).status_code == 503
    saved['status']['manifest']['server_receipt'] = original_receipt
    assert api.get(artifact_path, headers=headers).content == exported.content
    assert api.get(artifact_path, headers={'Authorization': 'Bearer foreign'}).status_code == 404
    store.denied = True
    assert api.get(artifact_path, headers=headers).status_code == 404
    assert any(len(group) == 52 and original_rows[0]['version_id'] in group for group in rights_groups)
    assert any(len(group) == 52 and reg['version_id'] in group for group in rights_groups)
    print(f'OFFLINE_SCALE_ROUTE {lang} {perf_counter() - start:.2f}s: 52 sources, correction/replay/recheck, '
          f'review/sign/readback/revoke; real_visual={real_visual}; rights_batches={sum(rights_groups.values())}')
