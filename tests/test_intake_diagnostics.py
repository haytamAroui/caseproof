from __future__ import annotations

import re
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from apps.api import intake_diagnostics as diag
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.signed_supabase_originals import (
    PrivateObjectNotVisible,
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageExists,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
)


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CASEPROOF_DEV_SCALE_PHASE_TRACE", "YES")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "development")


def _markers(capsys: pytest.CaptureFixture[str]) -> list[tuple[str, str, int]]:
    lines = capsys.readouterr().out.splitlines()
    result = []
    for line in lines:
        match = re.fullmatch(r"DEV_SCALE_PRESERVE ([A-Z_]+) ([A-Z_]+) (0|[1-9][0-9]*)", line)
        assert match is not None, line
        stage, outcome, elapsed = match.groups()
        assert stage in {s.value for s in diag.PreserveStage}
        assert outcome in {s.value for s in diag.PreserveOutcome}
        ms = int(elapsed)
        assert 0 <= ms <= diag.MAX_PRESERVE_MS
        result.append((stage, outcome, ms))
    return result


@pytest.mark.parametrize("trace,profile", [("NO", "development"), ("YES", "production")])
def test_disabled_and_production_silent(trace: str, profile: str, monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("CASEPROOF_DEV_SCALE_PHASE_TRACE", trace)
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", profile)

    @diag.preserve_attempt
    def preserve() -> bytes:
        with diag.preserve_stage(diag.PreserveStage.POST):
            return b"unchanged bytes"

    assert preserve() == b"unchanged bytes"
    assert capsys.readouterr().out == ""


def test_scoped_trace_and_explicit_incomplete_outcome(enabled: None,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    with diag.preserve_stage(diag.PreserveStage.POST):
        pass  # An unrelated signed-library write is not part of this trace.

    @diag.preserve_attempt
    def preserve() -> bytes:
        with diag.preserve_stage(diag.PreserveStage.POST):
            pass
        with diag.preserve_stage(diag.PreserveStage.FINAL_BUNDLE) as mark:
            mark(diag.PreserveOutcome.INCOMPLETE)
        return b"original bytes"

    assert preserve() == b"original bytes"
    with diag.preserve_stage(diag.PreserveStage.POST):
        pass
    assert [(s, o) for s, o, _ in _markers(capsys)] == [
        ("POST", "OK"), ("FINAL_BUNDLE", "INCOMPLETE"), ("ATTEMPT", "OK"),
    ]


@pytest.mark.parametrize("exc,expected", [
    (PrivateObjectNotVisible("sensitive source id"), "NOT_VISIBLE"),
    (PrivateReadTemporarilyUnavailable("sensitive response text"), "TRANSIENT"),
    (PrivateStorageDenied("sensitive source id"), "DENIED"),
    (PrivateStorageExists("sensitive source id"), "EXISTS"),
    (PrivateStorageOutcomeUnknown("sensitive receipt"), "UNCERTAIN"),
    (PrivateStorageIntegrityError("sensitive checksum"), "INTEGRITY"),
    (AccessRejected(AccessFailure.RESOURCE_MASKED), "DENIED"),
    (AccessRejected(AccessFailure.SERVICE_UNAVAILABLE), "UNAVAILABLE"),
    (AccessRejected(AccessFailure.STALE_SNAPSHOT), "REJECTED"),
    (HTTPException(422, "sensitive body"), "REJECTED"),
    (HTTPException(503, "sensitive body"), "UNAVAILABLE"),
    (RuntimeError("DEV_SCALE_PRESERVE secret injection\nshould not print"), "ERROR"),
])
def test_trace_never_leaks_or_transforms_failure(exc: BaseException, expected: str,
                                                  enabled: None, capsys: pytest.CaptureFixture[str]) -> None:
    @diag.preserve_attempt
    def preserve() -> None:
        with diag.preserve_stage(diag.PreserveStage.EXISTING):
            raise exc

    with pytest.raises(type(exc)) as failure:
        preserve()
    assert failure.value is exc
    assert [(s, o) for s, o, _ in _markers(capsys)] == [
        ("EXISTING", expected), ("ATTEMPT", expected),
    ]
    with diag.preserve_stage(diag.PreserveStage.POST):
        pass
    assert capsys.readouterr().out == ""


def test_logging_failure_does_not_change_success_or_failure(enabled: None,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise BrokenPipeError("closed trace stream")

    monkeypatch.setattr("builtins.print", broken)

    @diag.preserve_attempt
    def preserve(fails: bool) -> int:
        with diag.preserve_stage(diag.PreserveStage.POST):
            if fails:
                raise PrivateStorageOutcomeUnknown("write state unknown")
            return 7

    assert preserve(False) == 7
    with pytest.raises(PrivateStorageOutcomeUnknown, match="write state unknown"):
        preserve(True)


def test_concurrent_attempts_emit_whole_lines(enabled: None, capsys: pytest.CaptureFixture[str]) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(6)

    @diag.preserve_attempt
    def preserve(index: int) -> int:
        with diag.preserve_stage(diag.PreserveStage.POST):
            barrier.wait(timeout=10)
        return index

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(preserve, range(6))) == list(range(6))
    records = [(s, o) for s, o, _ in _markers(capsys)]
    assert records.count(("POST", "OK")) == 6
    assert records.count(("ATTEMPT", "OK")) == 6
    assert len(records) == 12


@pytest.mark.parametrize("post_status,read_status,markers", [
    (200, 200, [("CREATE_METADATA", "OK"), ("POST", "OK"), ("POST_READBACK", "OK"), ("ATTEMPT", "OK")]),
    (503, None, [("CREATE_METADATA", "OK"), ("POST", "UNCERTAIN"), ("ATTEMPT", "UNCERTAIN")]),
    (200, 503, [("CREATE_METADATA", "OK"), ("POST", "OK"), ("POST_READBACK", "TRANSIENT"), ("ATTEMPT", "TRANSIENT")]),
])
def test_real_signed_transport_distinguishes_post_from_post_readback(
    post_status: int, read_status: int | None, markers: list[tuple[str, str]], enabled: None,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from tests.test_signed_supabase_source_library import DATA, args, fake_http, library, meta

    responses = [meta(), (post_status, b"untrusted provider response")]
    if read_status is not None:
        responses.extend([meta(), (read_status, DATA)])
        if read_status == 200:
            responses.append(meta())
    calls = fake_http(monkeypatch, responses)
    live_library = library()
    preserve = diag.preserve_attempt(live_library.put_once)
    if post_status != 200 or read_status != 200:
        with pytest.raises(PrivateStorageOutcomeUnknown):
            preserve(**args(), data=DATA)
    else:
        preserve(**args(), data=DATA)
    assert sum(method == "POST" for method, *_ in calls) == 1
    assert [(s, o) for s, o, _ in _markers(capsys)] == markers


@pytest.mark.parametrize("rights_fail,expected_status", [(True, 503), (False, 200)])
def test_intake_route_reports_rights_failure_or_exact_readback(
    rights_fail: bool, expected_status: int, enabled: None,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from tests.test_multi_exhibit_intake import CASE_ID, _in_memory_intake, _make_docx, _make_pdf

    gate = Mock()
    if rights_fail:
        gate.require.side_effect = AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    files = [("draft", "d.docx", _make_docx(["draft"])),
             ("inventory", "i.txt", b"Piece 1 synthetic"), ("exhibit", "a.pdf", _make_pdf(1))]
    api, rows, _, counts = _in_memory_intake(monkeypatch, files, rights_gate=gate)
    row = rows[1]
    response = api.post(
        f"/v2/workspace/intake/matters/{CASE_ID}/sources/{row['document_id']}/{row['version_id']}/bytes",
        headers={"Authorization": "Bearer sensitive-synthetic", "Content-Type": str(row["media_type"]),
                 "X-CaseProof-SHA256": str(row["sha256"])}, content=files[1][2],
    )
    assert response.status_code == expected_status
    observed = [(s, o) for s, o, _ in _markers(capsys)]
    assert observed[:3] == [("STATE", "OK"), ("MANIFEST", "OK"), ("SOURCE_METADATA", "OK")]
    if rights_fail:
        assert counts["put"] == 0
        assert observed[3:] == [("INITIAL_RIGHTS", "UNAVAILABLE"), ("ATTEMPT", "UNAVAILABLE")]
    else:
        assert counts["put"] == 1
        assert observed[3:] == [
            ("INITIAL_RIGHTS", "OK"), ("PARSE", "OK"), ("EXISTING", "NOT_VISIBLE"),
            ("SIBLINGS", "INCOMPLETE"), ("PREWRITE_RIGHTS", "OK"), ("CREATE", "OK"),
            ("RECONCILE", "OK"), ("FINAL_RIGHTS", "OK"), ("ATTEMPT", "OK"),
        ]
