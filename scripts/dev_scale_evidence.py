"""Allowlisted evidence stream for the protected DEV scale job; never emit raw driver output."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from uuid import UUID

_STAGES = {"DEV_SCALE_INTAKE_STARTED", "DEV_SCALE_INTAKE_COMPLETE", "DEV_SCALE_OCR_CHECKED",
           "DOSSIER_CORRECTED_WORD_INHERITED_RIGHTS_VERIFIED", "DOSSIER_CORRECTED_FINAL_SIGNED_DOCX_RELEASE_AND_HASH_VERIFIED",
           "M05_STORAGE_EMPTY_VERIFIED", "ZERO_RESIDUAL_VERIFIED"}


# These values are the whole public diagnostic vocabulary. Never use exception
# messages, URLs, response bodies, actor names or document identifiers here.
_PHASES = frozenset({"SIGN_IN", "MATTER", "OWNER_GRANT", "FILE_SELECT", "RESERVE",
                     "RIGHTS", "PRESERVE", "READBACK", "OCR", "CONFIRM", "REVIEW_EXPORT"})
_CODES = frozenset({"BEGIN", "PROGRESS", "UI_REJECTED", "UI_STOPPED", "RIGHTS_REQUIRED",
                    "TIMEOUT", "REFUSED", "UNEXPECTED", "TARGET_CHANGED", "NETWORK"})


def diagnostic(phase: str, code: str, count: int, total: int, status: int = 0) -> str:
    if (phase not in _PHASES or code not in _CODES
            or type(count) is not int or type(total) is not int or type(status) is not int
            or not 0 <= count <= total or total not in (12, 52)
            or (status != 0 and not 100 <= status <= 599)):
        raise ValueError("invalid bounded diagnostic")
    return f"DEV_SCALE_STEP {phase} {code} {count}/{total} {status}"


def _parse_diagnostic(line: str) -> str:
    m = re.fullmatch(r"DEV_SCALE_STEP ([A-Z_]{1,14}) ([A-Z_]{1,16}) ([0-9]{1,2})/([0-9]{2}) ([0-9]{1,3})", line)
    if not m:
        raise ValueError("invalid bounded diagnostic")
    phase, code, count, total, status = m.groups()
    result = diagnostic(phase, code, int(count), int(total), int(status))
    if result != line:
        raise ValueError("invalid bounded diagnostic")
    return result


def summary(value: str) -> str:
    row = json.loads(value)
    hashes = ("artifact_sha256", "manifest_sha256", "snapshot_hash")
    if not (isinstance(row, dict) and row.get("verified") is True and row.get("artifact_kind") == "docx"
            and row.get("lang") in ("fr", "nl") and row.get("scale") in ("limit", "representative")
            and all(isinstance(row.get(k), str) and re.fullmatch("[0-9a-f]{64}", row[k]) for k in hashes)
            and isinstance(row.get("commit"), str) and re.fullmatch("[0-9a-f]{40}", row["commit"])
            and type(row.get("byte_length")) is int and row["byte_length"] > 0):
        raise ValueError("invalid receipt summary")
    out = {k: row[k] for k in (*hashes, "commit", "byte_length", "lang", "scale", "verified", "artifact_kind")}
    for k in ("release_id", "case_id", "brief_id"):
        out[k] = str(UUID(row[k]))
    return "DEV_SCALE_SIGNED " + json.dumps(out, sort_keys=True)


def emit(lines: Iterable[str]) -> int:
    signed = clean = 0
    for raw in lines:
        line = raw.rstrip()
        if line in _STAGES:
            clean += int(line == "ZERO_RESIDUAL_VERIFIED")
            print(line, flush=True)
        elif line.startswith("DEV_SCALE_STEP "):
            try:
                public = _parse_diagnostic(line)
            except ValueError:
                # Not evidence. Continue draining so teardown and its marker are not lost.
                continue
            print(public, flush=True)
        elif line.startswith("DEV_SCALE_SIGNED "):
            try:
                public = summary(line.removeprefix("DEV_SCALE_SIGNED "))
            except (TypeError, ValueError, AttributeError, KeyError):
                return 1
            print(public, flush=True)
            signed += 1
    return 0 if signed == clean == 1 else 1


if __name__ == "__main__":
    raise SystemExit(emit(sys.stdin))
