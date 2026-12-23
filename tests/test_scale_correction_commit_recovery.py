"""Exercise the full signed correction route after an existing durable reservation."""
from collections import Counter
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest

from application.data_rights import Action
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import canonical
from apps.api.signed_supabase_originals import (
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageExists,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
)
from infrastructure.parsers.dossier_docx_export import corrected_docx_preview
from tests.test_scale_multi_read_gate import Bundle


class PendingCorrection:
    def __init__(self):
        self.bundle = b = Bundle()
        self.command = dict(snapshot_hash=b.snapshot, original_sha256=sha256(b.data[0]).hexdigest(),
                            reference_id='ref-1', paragraph_index=1, before='Stuk 1', after='Stuk 2',
                            request_id=str(uuid4()))
        self.derivative = corrected_docx_preview(b.data[0], expected_sha256=self.command['original_sha256'],
                                                 paragraph_index=1, before='Stuk 1', after='Stuk 2')
        digest = sha256(canonical({'case': b.case, 'brief': b.brief,
                                  **{k: v for k, v in self.command.items() if k != 'request_id'}}).encode()).hexdigest()
        self.reservation = dict(state='reserved', parent_version_id=b.brief, parent_snapshot_hash=b.snapshot,
                                reference_id='ref-1', document_id=b.rows[0]['document_id'], version_id=str(uuid4()),
                                original_sha256=sha256(self.derivative).hexdigest(), byte_length=len(self.derivative),
                                command_sha256=digest)
        self.writes = self.readbacks = self.activations = 0
        self.saved = None
        self.put_fault = None
        self.read_faults = []
        self.complete_before_second_reserve = False
        b.store.revisions = SimpleNamespace(reserve=self.reserve, activate=self.activate)
        b.store.client.library = SimpleNamespace(read=self.read, put_once=self.put_once)
        b.store.correction_review_receipt = lambda *_: pytest.fail('reserved command already has actor review')

    def reserve(self, bearer, case, request, action, values):
        assert (bearer, case, request) == ('synthetic-actor', self.bundle.case, self.command['request_id'])
        assert values['command_sha256'] == self.reservation['command_sha256']
        if action == 'reserve' and self.complete_before_second_reserve:
            self.reservation['state'] = 'active'
        return dict(self.reservation)

    def activate(self, bearer, case, request, digest, size):
        assert (bearer, case, request, digest, size) == (
            'synthetic-actor', self.bundle.case, self.command['request_id'], self.reservation['original_sha256'],
            self.reservation['byte_length'])
        self.activations += 1
        self.reservation['state'] = 'active'
        return dict(self.reservation)

    def put_once(self, *, bearer, case_id, document_id, version_id, data):
        assert (bearer, case_id, document_id, version_id, data) == (
            'synthetic-actor', self.bundle.case, self.reservation['document_id'], self.reservation['version_id'],
            self.derivative)
        self.writes += 1
        if self.put_fault is PrivateStorageDenied or self.put_fault is PrivateStorageIntegrityError:
            raise self.put_fault('do-not-disclose-source-details')
        self.saved = data
        if self.put_fault:
            raise self.put_fault('do-not-disclose-source-details')

    def read(self, *, bearer, case_id, document_id, version_id):
        if version_id != self.reservation['version_id']:
            return self.bundle.read(bearer=bearer, case_id=case_id, document_id=document_id, version_id=version_id)
        assert (bearer, case_id, document_id) == ('synthetic-actor', self.bundle.case, self.reservation['document_id'])
        self.readbacks += 1
        if self.readbacks <= len(self.read_faults):
            fault = self.read_faults[self.readbacks - 1]
            if fault:
                raise fault('do-not-disclose-source-details')
        return self.saved

    def post(self):
        b = self.bundle
        headers = {'Authorization': 'Bearer synthetic-actor', 'If-Match': 'snapshot_id:' + b.snapshot,
                   'Idempotency-Key': self.command['request_id']}
        return b.client.post(f'/v2/matters/{b.case}/briefs/{b.brief}/dossier/corrections/commit',
                             headers=headers, json=self.command)


@pytest.mark.parametrize(('fault', 'status'), [(PrivateStorageDenied, 404), (bytes, 503),
                                              (PrivateStorageOutcomeUnknown, 503)])
def test_reserved_retry_cannot_skip_sibling_original_verification(fault, status):
    op = PendingCorrection()
    op.bundle.faults = {(51, 1): fault}
    result = op.post()
    assert result.status_code == status and op.bundle.counts == Counter(range(52))
    assert (op.writes, op.readbacks, op.activations) == (0, 0, 0)
    assert op.reservation['state'] == 'reserved'


def test_reserved_retry_rejects_changed_signed_sibling_digest_before_write():
    op = PendingCorrection()
    b = op.bundle
    b.data[51] = b'changed-source'
    b.rows[51].update(sha256=sha256(b.data[51]).hexdigest(), byte_length=len(b.data[51]))
    assert op.post().status_code == 412 and op.bundle.counts == Counter(range(52))
    assert (op.writes, op.readbacks, op.activations) == (0, 0, 0)


@pytest.mark.parametrize('fault', [None, PrivateStorageExists, PrivateStorageOutcomeUnknown])
def test_reserved_correction_resolves_ambiguous_put_with_one_signed_read_recovery_and_never_rewrites(fault):
    op = PendingCorrection()
    op.put_fault = fault
    op.bundle.faults = {(17, 1): PrivateReadTemporarilyUnavailable, (33, 1): PrivateReadTemporarilyUnavailable}
    op.read_faults = [PrivateReadTemporarilyUnavailable]
    result = op.post()
    assert result.status_code == 200 and result.json()['version_id'] == op.reservation['version_id']
    assert op.bundle.counts == Counter({i: 1 + (i in {17, 33}) for i in range(52)})
    assert (op.writes, op.readbacks, op.activations) == (1, 2, 1)
    replay = op.post()
    assert replay.status_code == 200 and replay.json()['committed'] is True
    assert (op.writes, op.readbacks, op.activations) == (1, 2, 1)


@pytest.mark.parametrize(('fault', 'code'), [(PrivateStorageDenied, 404), (PrivateStorageIntegrityError, 503)])
def test_definitive_put_failure_is_sanitized_and_never_retried(fault, code):
    op = PendingCorrection()
    op.put_fault = fault
    response = op.post()
    assert response.status_code == code and 'do-not-disclose' not in response.text
    assert (op.writes, op.readbacks, op.activations) == (1, 0, 0)
    assert op.reservation['state'] == 'reserved'


@pytest.mark.parametrize(('faults', 'code'), [
    ([PrivateStorageDenied], 404), ([PrivateStorageOutcomeUnknown], 503), ([PrivateStorageIntegrityError], 503),
    ([PrivateReadTemporarilyUnavailable, PrivateStorageDenied], 404),
    ([PrivateReadTemporarilyUnavailable, PrivateReadTemporarilyUnavailable], 503),
])
def test_readback_failure_remains_reserved_and_cannot_repeat_the_put(faults, code):
    op = PendingCorrection()
    op.put_fault = PrivateStorageOutcomeUnknown
    op.read_faults = faults
    response = op.post()
    assert response.status_code == code and 'do-not-disclose' not in response.text
    assert (op.writes, op.readbacks, op.activations) == (1, len(faults), 0)
    assert op.reservation['state'] == 'reserved'


def test_same_operation_activated_during_reopen_returns_durable_receipt_without_new_write():
    op = PendingCorrection()
    op.complete_before_second_reserve = True
    result = op.post()
    assert result.status_code == 200 and result.json()['committed'] is True
    assert result.json()['version_id'] == op.reservation['version_id']
    assert (op.writes, op.readbacks, op.activations) == (0, 0, 0)


@pytest.mark.parametrize(('deny_at', 'writes', 'reads'), [(1, 0, 0), (2, 0, 0), (3, 1, 1)])
def test_reserved_retry_requires_current_bundle_rights_before_processing_write_and_activation(deny_at, writes, reads):
    op = PendingCorrection()
    checked = []

    def gate(*, bearer, case_id, sources, action):
        assert (bearer, case_id, action) == ('synthetic-actor', op.bundle.case, Action.PROCESS)
        assert {row['version_id'] for row in sources} == {row['version_id'] for row in op.bundle.rows}
        checked.append(True)
        if len(checked) == deny_at:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    op.bundle.store.rights_gate = SimpleNamespace(require_bundle=gate)
    assert op.post().status_code == 404
    assert len(checked) == deny_at and (op.writes, op.readbacks, op.activations) == (writes, reads, 0)
    assert op.reservation['state'] == 'reserved'
