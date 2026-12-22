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
_BOUNDED_EVENT = re.compile(r"^DEV_SCALE_(?:STAGE|ERROR) [A-Z0-9_:-]{1,80}$")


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
        if line in _STAGES or _BOUNDED_EVENT.fullmatch(line):
            clean += int(line == "ZERO_RESIDUAL_VERIFIED")
            print(line, flush=True)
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
