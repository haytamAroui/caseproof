"""DEV cold export diagnostics never carry source identifiers or grant authority."""
from __future__ import annotations

from unittest.mock import Mock

import pytest

from application.data_rights import Action
from apps.api.access_control import AccessFailure, AccessRejected
from scripts.dev_scale_evidence import emit, load_timing
from tests.test_f6_reviewed_exports import BRIEF, CASE, SNAPSHOT, base, client, header

MARKERS = [
    "EXPORT_REPORT_READ", "DECISIONS_READ", "DECISIONS_BOUND",
    "EXPORT_REPORT_BOUND", "EXPORT_RIGHTS_READ", "EXPORT_RIGHTS_BOUND",
    "EXPORT_CITATION_CHECK", "EXPORT_CITATION_DONE", "EXPORT_RENDERED",
]


@pytest.mark.parametrize(("failure", "last", "status"), [
    ("report", "EXPORT_REPORT_READ", 503),
    ("decisions", "DECISIONS_READ", 503),
    ("malformed_decisions", "DECISIONS_READ", 503),
    ("rights", "EXPORT_RIGHTS_READ", 503),
    ("denied_rights", "EXPORT_RIGHTS_READ", 404),
    ("citation", "EXPORT_CITATION_CHECK", 404),
    (None, "EXPORT_RENDERED", 200),
])
def test_export_stage_markers_stop_at_exact_failed_gate(monkeypatch, capsys, failure, last, status):
    monkeypatch.setenv("CASEPROOF_DEV_SCALE_PHASE_TRACE", "YES")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "development")
    api, store = client()
    if failure == "report":
        store.reopen = Mock(side_effect=AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
    elif failure == "decisions":
        store.rpc = Mock(side_effect=AccessRejected(AccessFailure.SERVICE_UNAVAILABLE))
    elif failure == "malformed_decisions":
        store.rpc = Mock(return_value={"decisions": "invalid"})
    else:
        store.rpc = Mock(wraps=store.rpc)
    store.rights_gate = Mock()
    if failure in ("rights", "denied_rights"):
        store.rights_gate.require_bundle.side_effect = AccessRejected(
            AccessFailure.SERVICE_UNAVAILABLE if failure == "rights" else AccessFailure.RESOURCE_MASKED
        )
    citation = Mock()
    if failure == "citation":
        citation.side_effect = AccessRejected(AccessFailure.RESOURCE_MASKED)
    monkeypatch.setattr("apps.api.dossier_export_release.require_citation_export", citation)
    response = api.get(base().removesuffix("/releases") + "/export", headers=header(),
                       params={"snapshot_hash": SNAPSHOT})
    assert response.status_code == status
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[1] for line in lines] == MARKERS[:MARKERS.index(last) + 1]
    assert all(load_timing(line) == line for line in lines)
    assert all(CASE not in line and BRIEF not in line and SNAPSHOT not in line for line in lines)
    assert not store.saved  # diagnostics never create a release
    if MARKERS.index(last) >= MARKERS.index("EXPORT_RIGHTS_READ"):
        store.rights_gate.require_bundle.assert_called_once_with(
            bearer="signed", case_id=CASE, sources=store.report["sources"], action=Action.EXPORT,
        )
    else:
        store.rights_gate.require_bundle.assert_not_called()
    if MARKERS.index(last) < MARKERS.index("EXPORT_CITATION_CHECK"):
        citation.assert_not_called()
    else:
        citation.assert_called_once()
    if status == 200:
        assert response.json()["snapshot_hash"] == SNAPSHOT
        assert response.json()["human_decisions"]  # still renders the actual decision ledger
    else:
        assert response.json() == {"error": (
            "not_found" if status == 404 else "service_unavailable"
        )}


@pytest.mark.parametrize(("profile", "trace"), [("production", "YES"), ("development", "NO")])
def test_export_markers_do_not_log_without_explicit_dev_trace(monkeypatch, capsys, profile, trace):
    monkeypatch.setenv("CASEPROOF_DEV_SCALE_PHASE_TRACE", trace)
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", profile)
    api, store = client()
    store.rights_gate = Mock()
    response = api.get(base().removesuffix("/releases") + "/export", headers=header(),
                       params={"snapshot_hash": SNAPSHOT})
    assert response.status_code == 200
    assert "DEV_SCALE_LOAD" not in capsys.readouterr().out
    store.rights_gate.require_bundle.assert_called_once()


def test_export_markers_are_fixed_bounded_and_not_stage_pass_evidence(capsys):
    lines = [f"DEV_SCALE_LOAD {marker} 42" for marker in MARKERS]
    unsafe = [
        "DEV_SCALE_LOAD EXPORT_RIGHTS_READ 600001",
        "DEV_SCALE_LOAD EXPORT_RIGHTS_READ 1 PRIVATE",
        "DEV_SCALE_LOAD EXPORT_PRIVATE_CASE 1",
        "DEV_SCALE_LOAD DECISIONS_READ 001",
    ]
    assert emit([*unsafe, *lines]) == 1
    assert capsys.readouterr().out.splitlines() == lines


def test_cold_reopen_http_failure_has_redacted_status_not_unexpected(capsys):
    from scripts.dev_scale_live import IntakeProgress

    state = IntakeProgress(52)
    state.set("COLD_REOPEN")
    state.note_failure(RuntimeError("DOSSIER_HTTP_FAILURE:503:GET:private_case/snapshot"))
    assert state.status == 503
    lines = capsys.readouterr().out.splitlines()
    assert lines[-2:] == [
        "DEV_SCALE_STEP COLD_REOPEN HTTP_FAILED 0/52 503",
        "DEV_SCALE_ERROR DOSSIER_HTTP_FAILURE:503:GET",
    ]
    assert emit(lines) == 1
    assert capsys.readouterr().out.splitlines() == lines
