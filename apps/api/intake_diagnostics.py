"""Bounded, opt-in phase diagnostics for synthetic DEV source preservation.

No document, matter, payload, bearer, exception text or arbitrary HTTP header
can appear in these markers. They describe processing stages, not authority to
write or attest that bytes were preserved.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from threading import Lock
from time import perf_counter
from typing import ParamSpec, TypeVar

from fastapi import HTTPException

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.intake_diagnostics_contract import MAX_PRESERVE_MS, PreserveOutcome, PreserveStage
from apps.api.signed_supabase_originals import (
    PrivateObjectNotVisible,
    PrivateReadTemporarilyUnavailable,
    PrivateStorageDenied,
    PrivateStorageExists,
    PrivateStorageIntegrityError,
    PrivateStorageOutcomeUnknown,
)

__all__ = ["MAX_PRESERVE_MS", "PreserveOutcome", "PreserveStage", "preserve_attempt", "preserve_stage"]

_active: ContextVar[bool] = ContextVar("preserve_diagnostic_active", default=False)
_trace_lock = Lock()
_P = ParamSpec("_P")
_R = TypeVar("_R")


def _outcome(exc: BaseException) -> PreserveOutcome:
    if isinstance(exc, PrivateReadTemporarilyUnavailable):
        return PreserveOutcome.TRANSIENT
    if isinstance(exc, PrivateObjectNotVisible):
        # This is deliberately not called "absent"; the signed actor may be masked.
        return PreserveOutcome.NOT_VISIBLE
    if isinstance(exc, PrivateStorageDenied):
        return PreserveOutcome.DENIED
    if isinstance(exc, PrivateStorageExists):
        return PreserveOutcome.EXISTS
    if isinstance(exc, PrivateStorageOutcomeUnknown):
        return PreserveOutcome.UNCERTAIN
    if isinstance(exc, PrivateStorageIntegrityError):
        return PreserveOutcome.INTEGRITY
    if isinstance(exc, AccessRejected):
        if exc.code is AccessFailure.SERVICE_UNAVAILABLE:
            return PreserveOutcome.UNAVAILABLE
        if exc.code is AccessFailure.STALE_SNAPSHOT:
            return PreserveOutcome.REJECTED
        return PreserveOutcome.DENIED
    if isinstance(exc, HTTPException):
        if exc.status_code in (401, 403, 404):
            return PreserveOutcome.DENIED
        if exc.status_code in (502, 503, 504):
            return PreserveOutcome.UNAVAILABLE
        return PreserveOutcome.REJECTED
    return PreserveOutcome.ERROR


@contextmanager
def preserve_stage(stage: PreserveStage) -> Iterator[Callable[[PreserveOutcome], None]]:
    """Record only an enum outcome and bounded elapsed time; never alter a verdict."""
    if not _active.get():
        yield lambda _: None
        return
    start = perf_counter()
    outcome = PreserveOutcome.OK

    def mark(value: PreserveOutcome) -> None:
        nonlocal outcome
        if isinstance(value, PreserveOutcome):
            outcome = value

    try:
        yield mark
    except BaseException as exc:
        outcome = _outcome(exc)
        raise
    finally:
        # A logging failure must never turn a completed create into an uncertain
        # write or interfere with an intentionally fail-closed exception.
        elapsed = max(0, min(MAX_PRESERVE_MS, int((perf_counter() - start) * 1000)))
        if isinstance(stage, PreserveStage):
            try:
                # Multiple upload worker threads can complete a stage at the
                # same moment. Keep the line and its newline indivisible with
                # respect to the other preservation markers.
                with _trace_lock:
                    print(f"DEV_SCALE_PRESERVE {stage.value} {outcome.value} {elapsed}", flush=True)
            except (OSError, ValueError):
                pass


def preserve_attempt(fn: Callable[_P, _R]) -> Callable[_P, _R]:
    """Enable tracing only in this request, not unrelated source-library reads."""
    @wraps(fn)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        active = (os.environ.get("CASEPROOF_DEV_SCALE_PHASE_TRACE") == "YES"
                  and os.environ.get("CASEPROOF_SUPABASE_PROFILE") == "development")
        token = _active.set(active)
        try:
            with preserve_stage(PreserveStage.ATTEMPT):
                return fn(*args, **kwargs)
        finally:
            _active.reset(token)

    return wrapped
