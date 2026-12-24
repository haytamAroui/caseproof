"""Report projection refuses foreign bindings and invalid chronological keyset navigation."""
import json
from unittest.mock import patch

import pytest

from apps.api.access_control import AccessRejected
from apps.api.workspace_reports import WorkspaceReports
from tests.test_clearbrief_signed_matter_catalog import CASE, Connection


def projection(rows=None, cursor=None, case=CASE):
    return {'schema': 'caseproof-workspace-reports-v2', 'case_id': case,
            'reports': [] if rows is None else rows, 'next_cursor': cursor}


ROW = {'brief_id': CASE, 'snapshot_hash': 'a'*64, 'created_at': '2026-11-01T12:00:00.000000Z'}
ROW_OLDER = {'brief_id': CASE, 'snapshot_hash': 'f'*64, 'created_at': '2026-11-01T11:59:59.999999Z'}
ROW_SAME_TS_LOWER = {'brief_id': CASE, 'snapshot_hash': '9'*64, 'created_at': '2026-11-01T12:00:00.000000Z'}


def call(payload, after=None):
    conn = Connection(json.dumps(payload).encode())
    with patch('apps.api.workspace_reports.http.client.HTTPSConnection', return_value=conn):
        result = WorkspaceReports('sb_publishable_test').read('signed', CASE, after)
    assert conn.request_args[0][1] == '/rest/v1/rpc/caseproof_workspace_reports_v2'
    assert conn.request_args[0][0] == 'POST'
    assert conn.request_args[0][2] is not None
    return result


def test_valid_and_empty_catalogue_never_requests_a_check():
    assert call(projection()).reports == []
    res = call(projection([ROW, ROW_SAME_TS_LOWER, ROW_OLDER]))
    assert [r.snapshot_hash for r in res.reports] == ['a'*64, '9'*64, 'f'*64]


def test_twenty_row_page_with_composite_cursor():
    rows = [
        {'brief_id': CASE, 'snapshot_hash': f'{i:064x}', 'created_at': f'2026-11-01T12:00:{59 - i:02d}.000000Z'}
        for i in range(20)
    ]
    cursor = f"2026-11-01T12:00:{40:02d}.000000Z_{19:064x}"
    assert call(projection(rows, cursor=cursor)).next_cursor == cursor
    after_cursor = f"2026-11-01T12:00:{39:02d}.000000Z_{19:064x}"
    older_row = {'brief_id': CASE, 'snapshot_hash': f'{99:064x}', 'created_at': '2026-11-01T12:00:38.000000Z'}
    assert len(call(projection([older_row]), after=after_cursor).reports) == 1


@pytest.mark.parametrize('payload,after', [
    (projection([ROW, ROW]), None),
    (projection([ROW_OLDER, ROW]), None),
    (projection([ROW_SAME_TS_LOWER, ROW]), None),
    (projection([ROW], cursor=f"2026-11-01T12:00:00.000000Z_{'a'*64}"), None),
    (projection([ROW]), f"2026-11-01T11:59:59.000000Z_{'f'*64}"),
    (projection([ROW]), 'a'*64),
    (projection([ROW], case='foreign'), None),
    (projection([{**ROW, 'private_text': 'must-not-project'}]), None),
])
def test_invalid_report_catalogue_fails_closed(payload, after):
    with pytest.raises(AccessRejected):
        call(payload, after)


def test_stale_database_v1_response_cannot_masquerade_as_chronological():
    with pytest.raises(AccessRejected):
        call({**projection([ROW]), "schema": "caseproof-workspace-reports-v1"})
