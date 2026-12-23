"""Standard-library-only allowlist for DEV preservation diagnostics.

The live API and the hosted CI stdout relay share this contract. The relay is
invoked with bare Python and must not import API runtime dependencies.
"""

from enum import StrEnum

MAX_PRESERVE_MS = 600_000


class PreserveStage(StrEnum):
    ATTEMPT = "ATTEMPT"
    STATE = "STATE"
    MANIFEST = "MANIFEST"
    SOURCE_METADATA = "SOURCE_METADATA"
    INITIAL_RIGHTS = "INITIAL_RIGHTS"
    PARSE = "PARSE"
    EXISTING = "EXISTING"
    SIBLINGS = "SIBLINGS"
    CAPACITY = "CAPACITY"
    PREWRITE_RIGHTS = "PREWRITE_RIGHTS"
    CREATE = "CREATE"
    CREATE_METADATA = "CREATE_METADATA"
    POST = "POST"
    POST_READBACK = "POST_READBACK"
    REBIND = "REBIND"
    RECONCILE = "RECONCILE"
    FINAL_BUNDLE = "FINAL_BUNDLE"
    FINAL_RIGHTS = "FINAL_RIGHTS"


class PreserveOutcome(StrEnum):
    OK = "OK"
    TRANSIENT = "TRANSIENT"
    NOT_VISIBLE = "NOT_VISIBLE"
    DENIED = "DENIED"
    EXISTS = "EXISTS"
    UNCERTAIN = "UNCERTAIN"
    INTEGRITY = "INTEGRITY"
    UNAVAILABLE = "UNAVAILABLE"
    REJECTED = "REJECTED"
    ERROR = "ERROR"
    INCOMPLETE = "INCOMPLETE"


class BundleReadResult(StrEnum):
    """Fixed diagnostics for authenticated large-bundle GETs, never evidence."""

    CLEAN = "CLEAN"
    NONRETRYABLE = "NONRETRYABLE"
    INITIAL_DEADLINE = "INITIAL_DEADLINE"
    RECOVERY_DEADLINE = "RECOVERY_DEADLINE"
    CAP_EXHAUSTED = "CAP_EXHAUSTED"
    RETRY_TRANSIENT = "RETRY_TRANSIENT"
    RETRY_MASKED = "RETRY_MASKED"
    RETRY_INVALID = "RETRY_INVALID"
    RECOVERED = "RECOVERED"
