"""Bounded read-only backpressure within a single signed metadata fence.

This code schedules object reads only; it cannot issue writes or release a
partial bundle. The caller still verifies digest, size, post-read metadata and
the current manifest. No authorization or byte data are cached between requests.
"""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, sleep
from typing import Any

from application.capacity_envelope import MAX_SOURCE_COUNT
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.intake_diagnostics_contract import BundleReadResult
from apps.api.signed_supabase_originals import PrivateReadTemporarilyUnavailable

SourceRead = tuple[dict[str, Any] | None, bytes | None, tuple[Any, Any] | None, BaseException | None]
MAX_INITIAL_WORKERS = 4
MAX_REPEAT_GETS = 12
CLEAN_READS_TO_WIDEN = 8
ADMISSION_SECONDS = 120.0
BACKOFF_SECONDS = 0.25


class BundleReadUnavailable(AccessRejected):
    """No complete result; repeating metadata/content probes cannot clear this failure."""

    def __init__(self) -> None:
        super().__init__(AccessFailure.SERVICE_UNAVAILABLE)


class BundleReadTransientExhausted(BundleReadUnavailable):
    """Only proven transient authenticated object reads remain unresolved."""


class BundleReadRetryable(BundleReadTransientExhausted):
    """Only an isolated repeated interruption; may opt into one bound UI read."""


class BundleReadInvalid(BundleReadUnavailable):
    """Unverified backend or integrity failure; never retry or probe as a partial upload."""


class BundleReadAdmissionExpired(BundleReadUnavailable):
    """Time budget expired before every first read: unobserved slots remain unknown."""


def _masked(error: BaseException | None) -> bool:
    return isinstance(error, AccessRejected) and error.code is AccessFailure.RESOURCE_MASKED


def read_signed_bundle(
    rows: Sequence[Mapping[str, Any]],
    read_one: Callable[[Mapping[str, Any]], SourceRead],
    *,
    deadline: float,
    socket_seconds: float,
    meter: Callable[[str], None],
) -> list[SourceRead]:
    """Never start a GET without a socket-timeout's worth of admission budget.

    This is an admission deadline, not a promise to interrupt a running socket
    or parser. One wave is submitted at a time; the first typed interruption
    reduces the next wave to one outstanding GET. Eight consecutive clean first
    reads permit at most two workers, never the original four. Completing initial
    observations before any retry lets a missing, corrupt or uncertain sibling
    veto recovery. Only unresolved, independently authorized bytes are retried.
    """
    if not 16 <= len(rows) <= MAX_SOURCE_COUNT or not 0.1 <= socket_seconds <= 30.0:
        raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
    repeats = 0
    outcomes: list[SourceRead] = []
    width = MAX_INITIAL_WORKERS
    clean_streak = 0
    # 16 -> 4; 32 -> 8; 52 -> 12. Do not retry an outage across a whole dossier.
    limit = min(MAX_REPEAT_GETS, len(rows) // 4)
    can_trace = (os.environ.get("CASEPROOF_DEV_SCALE_PHASE_TRACE") == "YES"
                 and os.environ.get("CASEPROOF_SUPABASE_PROFILE") == "development")

    def can_start(extra: float = 0.0) -> bool:
        return perf_counter() + socket_seconds + extra < deadline

    with ThreadPoolExecutor(max_workers=MAX_INITIAL_WORKERS) as pool:
        while len(outcomes) < len(rows) and can_start():
            start = len(outcomes)
            if width == 1:
                group = [read_one(rows[start])]
            else:
                group = list(pool.map(read_one, rows[start:start + width]))
            outcomes.extend(group)
            if any(isinstance(item[3], PrivateReadTemporarilyUnavailable) for item in group):
                width = 1
                clean_streak = 0
            elif width == 1:
                clean_streak = clean_streak + 1 if group[0][3] is None else 0
                if clean_streak >= CLEAN_READS_TO_WIDEN:
                    width = 2

    failed = [i for i, item in enumerate(outcomes) if item[3] is not None]
    typed = sum(isinstance(outcomes[i][3], PrivateReadTemporarilyUnavailable) for i in failed)
    masked = sum(_masked(outcomes[i][3]) for i in failed)
    invalid = len(failed) - typed - masked

    def trace(result: BundleReadResult) -> None:
        if can_trace:
            # Counts describe the initial pass only; repeats counts actual read
            # invocations, including a failed last retry. Never log identities.
            print(f"DEV_SCALE_BUNDLE {result.value} {len(outcomes)} {typed} {masked} {invalid} {repeats}", flush=True)

    def exhausted(result: BundleReadResult) -> BundleReadTransientExhausted:
        trace(result)
        meter("BYTES_TRANSIENT")
        # A capacity or deadline refusal must not be turned into a fresh 52-GET
        # operation by the browser. Only a narrow confirmed read interruption,
        # with time and retry budget remaining, is eligible for that protocol.
        if (result is BundleReadResult.RETRY_TRANSIENT and typed <= 2
                and repeats < limit and can_start(BACKOFF_SECONDS)):
            return BundleReadRetryable()
        return BundleReadTransientExhausted()

    if masked or invalid:
        trace(BundleReadResult.NONRETRYABLE)
        meter("BYTES_MASKED" if masked else "BYTES_INVALID")
        if masked:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        raise BundleReadInvalid()
    if len(outcomes) != len(rows):
        # Unobserved slots may also be missing/denied/invalid. We cannot
        # describe an incomplete initial classification as purely transient.
        trace(BundleReadResult.INITIAL_DEADLINE)
        raise BundleReadAdmissionExpired()
    if not failed:
        trace(BundleReadResult.CLEAN)
        return outcomes
    if len(failed) > limit:
        raise exhausted(BundleReadResult.CAP_EXHAUSTED)
    if not can_start(BACKOFF_SECONDS):
        raise exhausted(BundleReadResult.RECOVERY_DEADLINE)
    sleep(BACKOFF_SECONDS)  # Once, not per source. Recheck after the actual sleep.
    for index in failed:
        if not can_start():
            raise exhausted(BundleReadResult.RECOVERY_DEADLINE)
        repeats += 1
        meter("BYTES_RETRY")
        outcomes[index] = read_one(rows[index])
        error = outcomes[index][3]
        if isinstance(error, PrivateReadTemporarilyUnavailable):
            raise exhausted(BundleReadResult.RETRY_TRANSIENT)
        if error is not None:
            denied = _masked(error)
            trace(BundleReadResult.RETRY_MASKED if denied else BundleReadResult.RETRY_INVALID)
            meter("BYTES_MASKED" if denied else "BYTES_INVALID")
            if denied:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            raise BundleReadInvalid()
    trace(BundleReadResult.RECOVERED)
    return outcomes
