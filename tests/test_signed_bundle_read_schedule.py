"""Scheduling/marker contracts only. Actual signed route/wire coverage is separate."""
from collections import Counter
from threading import Barrier, Lock

import pytest

from apps.api import signed_bundle_read as scheduler
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.signed_supabase_originals import PrivateReadTemporarilyUnavailable
from scripts.dev_scale_evidence import load_timing


@pytest.fixture
def clock(monkeypatch):
    now = [5.0]
    monkeypatch.setattr(scheduler, "perf_counter", lambda: now[0])
    monkeypatch.setattr(scheduler, "sleep", lambda t: now.__setitem__(0, now[0] + t))
    monkeypatch.setenv("CASEPROOF_DEV_SCALE_PHASE_TRACE", "YES")
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "development")
    return now


def run(callback, n=52, *, deadline=125.0):
    return scheduler.read_signed_bundle(
        [{"n": i} for i in range(n)], callback, deadline=deadline, socket_seconds=12.0, meter=lambda _: None,
    )


def test_starts_four_wide_and_limits_concurrency_after_a_typed_failure(clock, capsys):
    first_group = Barrier(4, timeout=5)
    lock = Lock()
    calls = Counter()
    active = high = after = 0

    def read(row):
        nonlocal active, high, after
        index = row["n"]
        with lock:
            calls[index] += 1
            attempt = calls[index]
            active += 1
            high = max(high, active)
            if index >= 4 or attempt > 1:
                after = max(after, active)
        try:
            if index < 4 and attempt == 1:
                first_group.wait()
            error = PrivateReadTemporarilyUnavailable("private") if index in {1, 7, 9, 15, 23} and attempt == 1 else None
            return dict(row), b"bytes", None, error
        finally:
            with lock:
                active -= 1

    results = run(read)
    assert high == 4 and 1 <= after <= 2
    assert [r[0]["n"] for r in results] == list(range(52))
    assert calls == Counter({i: 1 + (i in {1, 7, 9, 15, 23}) for i in range(52)})
    assert capsys.readouterr().out.splitlines() == ["DEV_SCALE_BUNDLE RECOVERED 52 5 0 0 5"]


def test_admission_timeout_initial_partial_is_never_claimed_to_be_pure_transient(clock, capsys):
    def read(row):
        clock[0] = 123.0
        return None, None, None, PrivateReadTemporarilyUnavailable("private")

    with pytest.raises(scheduler.BundleReadAdmissionExpired) as exc:
        run(read)
    assert exc.value.http_status == 503
    assert capsys.readouterr().out.splitlines() == ["DEV_SCALE_BUNDLE INITIAL_DEADLINE 4 4 0 0 0"]


def test_masks_already_observed_win_over_deadline(clock, capsys):
    def read(row):
        clock[0] = 123.0
        return None, None, None, (AccessRejected(AccessFailure.RESOURCE_MASKED) if row["n"] == 2
                                  else PrivateReadTemporarilyUnavailable("private"))

    with pytest.raises(AccessRejected) as exc:
        run(read)
    assert exc.value.http_status == 404
    assert capsys.readouterr().out.splitlines() == ["DEV_SCALE_BUNDLE NONRETRYABLE 4 3 1 0 0"]


def test_recheck_budget_after_sleep_before_dispatch(clock, monkeypatch, capsys):
    calls = Counter()

    def read(row):
        calls[row["n"]] += 1
        return dict(row), b"bytes", None, PrivateReadTemporarilyUnavailable() if row["n"] == 0 else None

    monkeypatch.setattr(scheduler, "sleep", lambda _: clock.__setitem__(0, 115.0))
    with pytest.raises(scheduler.BundleReadTransientExhausted) as exc:
        run(read)
    assert not isinstance(exc.value, scheduler.BundleReadRetryable)
    assert calls == Counter(range(52))
    assert capsys.readouterr().out.splitlines() == ["DEV_SCALE_BUNDLE RECOVERY_DEADLINE 52 1 0 0 0"]


@pytest.mark.parametrize("line", [
    "DEV_SCALE_BUNDLE RECOVERED 52 5 0 0 5",
    "DEV_SCALE_BUNDLE NONRETRYABLE 4 3 1 0 0",
    "DEV_SCALE_BUNDLE INITIAL_DEADLINE 0 0 0 0 0",
])
def test_bounded_numeric_diagnostics_only(line):
    assert load_timing(line) == line


@pytest.mark.parametrize("line", [
    "DEV_SCALE_BUNDLE SOME_PRIVATE_IDENTIFIER 52 5 0 0 1",
    "DEV_SCALE_BUNDLE RECOVERED 53 5 0 0 5",
    "DEV_SCALE_BUNDLE RECOVERED 52 51 3 0 3",
    "DEV_SCALE_BUNDLE RECOVERED 52 13 0 0 13",
    "DEV_SCALE_BUNDLE RECOVERED 52 3 0 0 4",
    "DEV_SCALE_BUNDLE RECOVERED 52 03 0 0 3",
    "DEV_SCALE_BUNDLE RECOVERED 52 3 0 0 3 secret",
])
def test_unbounded_fields_never_relayed(line):
    assert load_timing(line) is None


def test_aggregate_marker_disabled_outside_protected_dev(clock, monkeypatch, capsys):
    monkeypatch.setenv("CASEPROOF_SUPABASE_PROFILE", "production")
    run(lambda r: (dict(r), b"bytes", None, None), n=16)
    assert not capsys.readouterr().out


@pytest.mark.parametrize(("fail_count", "time_expired", "eligible", "repeats"), [
    (1, False, True, 1), (2, False, True, 1), (3, False, False, 1),
    (1, True, False, 1), (13, False, False, 0), (52, False, False, 0),
])
def test_broad_outages_and_budget_exhaustion_never_authorize_an_outer_read(
    clock, fail_count, time_expired, eligible, repeats,
):
    calls = Counter()

    def read(row):
        i = row["n"]
        calls[i] += 1
        if calls[i] == 2 and time_expired:
            clock[0] = 123.0
        return dict(row), b"bytes", None, PrivateReadTemporarilyUnavailable() if i < fail_count else None

    with pytest.raises(scheduler.BundleReadTransientExhausted) as exc:
        run(read)
    assert isinstance(exc.value, scheduler.BundleReadRetryable) is eligible
    assert sum(calls.values()) == 52 + repeats


def test_slow_initial_interruption_recovers_width_after_clean_streak_and_repeats_stay_serial(clock, monkeypatch):
    # A virtual network takes 2.5s per wave irrespective of its width. Keeping
    # every remaining first read serial would exhaust the 120s admission bound.
    waves = []
    calls = Counter()
    parallel = [False]

    def read(row):
        index = row["n"]
        calls[index] += 1
        if not parallel[0]:
            waves.append([index])
            clock[0] += 2.5
        failure = index in {0, 17} and calls[index] == 1
        return dict(row), b"bytes", None, PrivateReadTemporarilyUnavailable() if failure else None

    class VirtualPool:
        def __init__(self, *, max_workers):
            assert max_workers == 4
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
        def map(self, fn, rows):
            waves.append([r["n"] for r in rows])
            parallel[0] = True
            try:
                clock[0] += 2.5
                return [fn(row) for row in rows]
            finally:
                parallel[0] = False

    monkeypatch.setattr(scheduler, "ThreadPoolExecutor", VirtualPool)
    assert len(run(read)) == 52 and clock[0] < 125
    assert waves[:12] == [[0, 1, 2, 3], *[[i] for i in range(4, 12)], [12, 13], [14, 15], [16, 17]]
    assert waves[12:21] == [*[[i] for i in range(18, 26)], [26, 27]]
    assert waves[-2:] == [[0], [17]]
    assert sum(calls.values()) == 54
