"""Hash-chained, secret-free audit log for privileged write authorization decisions."""
from __future__ import annotations

import hashlib
import json
import logging
import sys
import threading
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from apps.api.log_redaction import RedactingLogFilter

GENESIS_HASH = "0" * 64
AUDIT_SCHEMA = "caseproof-write-auth-audit-v1"
AUDIT_LOGGER_NAME = "caseproof.write_authorizer.audit"
AuditDecision = Literal["allow", "deny", "conflict", "error"]

_AUDIT_FIELDS = (
    "schema",
    "seq",
    "timestamp_utc",
    "operation",
    "rpc_name",
    "decision",
    "reason",
    "http_status",
    "idempotent_replay",
    "case_id",
    "operation_id",
    "actor_id",
    "request_nonce",
    "payload_sha256",
    "prev_hash",
    "entry_hash",
)


def _canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _compute_entry_hash(unsigned: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(unsigned).encode("utf-8")).hexdigest()


def verify_audit_chain(records: Sequence[Mapping[str, Any]]) -> None:
    """Verify sequential numbering, hash linkage, and per-entry SHA-256 integrity."""
    expected_prev = GENESIS_HASH
    for index, record in enumerate(records, start=1):
        if set(record.keys()) != set(_AUDIT_FIELDS):
            raise ValueError(f"audit record {index} has unexpected fields")
        if record["schema"] != AUDIT_SCHEMA:
            raise ValueError(f"audit record {index} has invalid schema")
        if type(record["seq"]) is not int or record["seq"] != index:
            raise ValueError(f"audit record {index} has out-of-order seq")
        if record["prev_hash"] != expected_prev:
            raise ValueError(f"audit record {index} breaks hash chain linkage")
        claimed = record["entry_hash"]
        unsigned = {k: v for k, v in record.items() if k != "entry_hash"}
        computed = _compute_entry_hash(unsigned)
        if not isinstance(claimed, str) or claimed != computed:
            raise ValueError(f"audit record {index} entry_hash mismatch")
        expected_prev = computed


class WriteAuditLogger:
    """Thread-safe hash-chained JSONL audit logger emitting metadata only.

    Never records bearer tokens, service keys, HMAC secrets, emails, rationales,
    filenames, document quotes, or authorization reference text.
    """

    def __init__(
        self,
        *,
        log_path: Path | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._prev_hash = GENESIS_HASH
        self._log_path = log_path
        if logger is None:
            default_logger = logging.getLogger(AUDIT_LOGGER_NAME)
            default_logger.setLevel(logging.INFO)
            if not default_logger.handlers:
                stream_handler = logging.StreamHandler(sys.stderr)
                stream_handler.setLevel(logging.INFO)
                stream_handler.setFormatter(logging.Formatter("%(message)s"))
                default_logger.addHandler(stream_handler)
                default_logger.propagate = False
            self._logger = default_logger
        else:
            self._logger = logger
        if not any(isinstance(f, RedactingLogFilter) for f in self._logger.filters):
            self._logger.addFilter(RedactingLogFilter())

    @property
    def last_hash(self) -> str:
        with self._lock:
            return self._prev_hash

    def emit(
        self,
        *,
        operation: str,
        rpc_name: str | None,
        decision: AuditDecision,
        reason: str,
        http_status: int,
        idempotent_replay: bool = False,
        case_id: str | None = None,
        operation_id: str | None = None,
        actor_id: str | None = None,
        request_nonce: str | None = None,
        payload_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Append one hash-chained audit record and return it."""
        with self._lock:
            self._seq += 1
            unsigned: dict[str, Any] = {
                "schema": AUDIT_SCHEMA,
                "seq": self._seq,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "operation": operation,
                "rpc_name": rpc_name,
                "decision": decision,
                "reason": reason,
                "http_status": int(http_status),
                "idempotent_replay": bool(idempotent_replay),
                "case_id": case_id,
                "operation_id": operation_id,
                "actor_id": actor_id,
                "request_nonce": request_nonce,
                "payload_sha256": payload_sha256,
                "prev_hash": self._prev_hash,
            }
            entry_hash = _compute_entry_hash(unsigned)
            record = {**unsigned, "entry_hash": entry_hash}
            line = _canonical_json(record)
            self._logger.info("%s", line)
            if self._log_path is not None:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                    handle.flush()
            self._prev_hash = entry_hash
            return record
