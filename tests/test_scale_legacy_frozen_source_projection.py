"""Frozen legacy source projections must not weaken current signed bundle authorization."""
from collections import Counter
from hashlib import sha256
from json import loads
from uuid import uuid4

import pytest

from apps.api.dossier_journey import canonical
from tests.test_scale_signed_bulk_library import Wire


def freeze_legacy(wire, transform=lambda rows: rows, fields=('version_id', 'sha256', 'role')):
    """Recreate a historically signed projection, not a bypass of receipt verification."""
    bundle = wire.bundle
    report = loads(bundle.serialized)
    report.pop('server_receipt')
    report['sources'] = transform([{key: row[key] for key in fields} for row in bundle.rows])
    report['server_receipt'] = bundle.store.receipt(report)
    bundle.serialized = canonical(report)
    bundle.snapshot = sha256(bundle.serialized.encode()).hexdigest()
    return bundle


@pytest.mark.parametrize('fields', [('version_id', 'sha256', 'role'),
                                    ('version_id', 'sha256', 'role', 'document_id')])
def test_legacy_frozen_rows_accept_current_signed_52_file_bundle_after_exact_fences(monkeypatch, fields):
    wire = Wire(monkeypatch)
    bundle = freeze_legacy(wire, fields=fields)
    response = bundle.get()
    assert response.status_code == 200 and response.json()['snapshot_hash'] == bundle.snapshot
    assert response.json()['original_sha256'] == sha256(bundle.data[0]).hexdigest()
    assert response.json()['paragraph_index'] == 1
    assert len(wire.lookups) == 2 and wire.lookups[0] == wire.lookups[1]
    assert wire.gets == Counter(range(52)) and len(set(wire.nonces)) == 52


@pytest.mark.parametrize('field,value', [('sha256', '0' * 64), ('version_id', str(uuid4())),
                                        ('role', 'inventory'), ('document_id', str(uuid4())),
                                        ('media_type', 'image/png'), ('byte_length', 1234567),
                                        ('version_number', 7), ('filename', 'old-exhibit.pdf')])
def test_present_legacy_fields_are_still_bound_to_current_original(monkeypatch, field, value):
    wire = Wire(monkeypatch)

    def stale(rows):
        rows[42][field] = value
        return rows

    bundle = freeze_legacy(wire, stale)
    response = bundle.get()
    assert response.status_code in {409, 503} and 'locator_identity' not in response.json()


@pytest.mark.parametrize('kind', ['missing', 'duplicate', 'extra', 'no-hash', 'bad-hash'])
def test_legacy_projection_never_permits_missing_duplicated_or_unbound_original(monkeypatch, kind):
    wire = Wire(monkeypatch)

    def invalid(rows):
        if kind == 'missing':
            return rows[:-1]
        if kind == 'duplicate':
            return [*rows, rows[17].copy()]
        if kind == 'extra':
            return [*rows, {**rows[17], 'version_id': str(uuid4())}]
        if kind == 'no-hash':
            rows[17].pop('sha256')
        else:
            rows[17]['sha256'] = None
        return rows

    bundle = freeze_legacy(wire, invalid)
    response = bundle.get()
    assert response.status_code in {409, 503} and 'paragraph_index' not in response.json()


@pytest.mark.parametrize('when', [1, 2])
@pytest.mark.parametrize('fault,code', [('missing', 404), ('modified', 503)])
def test_legacy_frozen_projection_does_not_skip_strict_current_signed_pre_post(monkeypatch, when, fault, code):
    def metadata(rows, call):
        if call == when:
            if fault == 'missing':
                return rows[:-1]
            # Neither field is in the frozen legacy report. Both belong to the live authority.
            rows[-1]['media_type'] = 'image/png'
        return rows

    wire = Wire(monkeypatch, metadata=metadata)
    bundle = freeze_legacy(wire)
    assert bundle.get().status_code == code
    assert len(wire.lookups) == when and sum(wire.gets.values()) == (0 if when == 1 else 52)


def test_legacy_frozen_projection_does_not_mask_storage_digest_change(monkeypatch):
    def storage(data, i, _):
        return (200, bytes(len(data))) if i == 51 else (200, data)

    wire = Wire(monkeypatch, storage=storage)
    bundle = freeze_legacy(wire)
    response = bundle.get()
    assert response.status_code == 503 and response.json() == {'error': 'service_unavailable'}
    assert wire.gets == Counter(range(52))
