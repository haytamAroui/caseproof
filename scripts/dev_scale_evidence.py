"""Allowlisted evidence stream for the protected DEV scale job; never emit raw driver output."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterable
from uuid import UUID

_STAGES = {"DEV_SCALE_INTAKE_STARTED", "DEV_SCALE_INTAKE_COMPLETE", "DEV_SCALE_OCR_CHECKED",
           "DOSSIER_CORRECTED_WORD_INHERITED_RIGHTS_VERIFIED", "DOSSIER_CORRECTED_FINAL_SIGNED_DOCX_RELEASE_AND_HASH_VERIFIED",
           "DOSSIER_CORRECTION_COMMIT_REPLAY_RECHECK_COLD_REOPEN_REVOKE_PASSED",
           "M05_STORAGE_EMPTY_VERIFIED", "ZERO_RESIDUAL_VERIFIED"}
_STAGES.update({
    "DEV_SCALE_STAGE INTAKE_MANIFEST_REGISTERED",
    "DEV_SCALE_STAGE INTAKE_RIGHTS_RECORDED",
    "DEV_SCALE_STAGE INTAKE_UPLOAD_WAIT",
    "DEV_SCALE_STAGE INTAKE_OCR_INGESTED", "DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED",
})
UI_FAILURES = frozenset({"UI_REJECTED", "UI_STOPPED", "RIGHTS_REQUIRED", "TARGET_CHANGED"})
# Preserve actionable failures, but do not relay arbitrary uppercase strings.
_ERRORS = frozenset({
    "DEV_SCALE_STAGE_SOURCE_SCOPE_MISMATCH", "DEV_SCALE_STAGE_READBACK_MISMATCH",
    "DEV_SCALE_STAGE_RIGHTS_MISMATCH", "DEV_SCALE_STAGE_INVALID",
    "SCALE_MANIFEST_FAILED", "SCALE_RESERVATION_COUNT", "SCALE_RESERVATION_SOURCE_HASH",
    "SCALE_RESERVATION_IDENTITIES_CHANGED", "SCALE_CREATE_FAILED", "SCALE_OWNER_GRANT_FAILED",
    "SCALE_NO_OWNED_MANIFEST", "SCALE_DOWNLOAD_FAILED", "SCALE_CORRECTED_TEXT_ABSENT",
    "SCALE_MISSING_REFERENCE_INCORRECTLY_RESOLVED", "DEV_SCALE_SCAN_NOT_EXERCISED",
    "DEV_SCALE_SIGNED_SOURCE_SCOPE_MISMATCH", "DEV_SCALE_SOURCE_PAGE_OR_COVERAGE_SCOPE_MISMATCH",
    "CORRECTION_RESERVATION_FAILED", "CORRECTION_COMMIT_REPLAY_FAILED", "CORRECTION_CHANGED_EVIDENCE",
    "CORRECTION_INHERITED_RIGHTS_NOT_VERIFIED", "CORRECTION_FINAL_CONFIRMATION_NOT_BOUND",
    "CORRECTION_INVALID_EXPECTED_SNAPSHOT", "CORRECTION_EXPORT_WRONG_REVISION", "CORRECTION_EXPORT_WRONG_DECISIONS",
    "CORRECTION_FINAL_REVIEW_NOT_BOUND", "CORRECTION_COLD_REOPEN_CHANGED_REPORT",
    "CORRECTION_RESERVED_REVISION_MISMATCH", "CORRECTION_SOURCE_MEMBERSHIP_MISMATCH",
    "CORRECTION_RECHECK_INHERITED_OLD_CONFIRMATION", "CORRECTION_UNGRANTED_COMMIT_NOT_DENIED",
    "CORRECTION_REVOKED_OPERATION_NOT_DENIED", "CORRECTION_REVOKED_RELEASE_NOT_DENIED",
    "CORRECTION_FINAL_SIGNED_RELEASE_MISSING", "SCALE_FINAL_MAPPED_REFERENCE_MISSING",
    "DEV_SCALE_PARTIAL_SCOPE_MISMATCH", "DOSSIER_RESPONSE_SIZE_LIMIT_EXCEEDED",
    "PROTECTED_RELEASE_ATTESTATION_MISMATCH", "PROTECTED_RELEASE_READBACK_MISMATCH",
    "PROTECTED_RELEASE_DOCX_INTEGRITY_MISMATCH", "PROTECTED_RELEASE_DOCX_CANNOT_REOPEN",
    "PROTECTED_RELEASE_PRIVATE_ACCESS_NOT_MASKED",
    "CORRECTION_PREVIEW_DIGEST_OR_LENGTH_MISMATCH", "PROTECTED_RELEASE_NOT_PERSISTED", "UNEXPECTED",
}) | UI_FAILURES


def public_error(value: str) -> str:
    if value in _ERRORS:
        return value
    # The internal HTTP helper sometimes includes a dossier/brief ID as its last
    # path segment. Retain the status and method, never that segment.
    match = re.fullmatch(r"DOSSIER_HTTP_FAILURE:([1-5][0-9]{2}):(GET|POST)(?::[^\r\n]*)?", value)
    return f"DOSSIER_HTTP_FAILURE:{match[1]}:{match[2]}" if match else "UNEXPECTED"


# These values are the whole public diagnostic vocabulary. Never use exception
# messages, URLs, response bodies, actor names or document identifiers here.
_PHASES = frozenset({"SIGN_IN", "MATTER", "OWNER_GRANT", "FILE_SELECT", "RESERVE",
                     "RIGHTS", "PRESERVE", "READBACK", "OCR", "CONFIRM", "CONFIRM_PRE", "CONFIRM_POST", "CONFIRM_VERIFY", "REVIEW_EXPORT",
                     "WORD_ANCHOR", "WORD_REVIEW", "WORD_PREVIEW", "WORD_RESERVE", "WORD_COMMIT", "WORD_REPLAY",
                     "WORD_RIGHTS", "WORD_RECHECK", "WORD_EXPORT", "EXHIBIT_VERIFY", "COLD_REOPEN", "FINAL_CONFIRM",
                     "FINAL_REPORT", "FINAL_REVIEW", "FINAL_EXPORT", "SIGN_EXPORT", "EXPORT_READ", "WEB_DOWNLOAD", "REVOKE"})
_CODES = frozenset({"BEGIN", "PROGRESS", "FINAL_READ", "UI_REJECTED", "UI_STOPPED", "RIGHTS_REQUIRED",
                    "TIMEOUT", "REFUSED", "HTTP_FAILED", "UNEXPECTED", "TARGET_CHANGED", "NETWORK"})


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
            and row.get("review_scope") == "partial_review"
            and type(row.get("reviewed_findings")) is int and row["reviewed_findings"] == 1
            and type(row.get("total_findings")) is int and 1 < row["total_findings"] <= 10_000
            and all(isinstance(row.get(k), str) and re.fullmatch("[0-9a-f]{64}", row[k]) for k in hashes)
            and isinstance(row.get("commit"), str) and re.fullmatch("[0-9a-f]{40}", row["commit"])
            and type(row.get("byte_length")) is int and row["byte_length"] > 0):
        raise ValueError("invalid receipt summary")
    out = {k: row[k] for k in (*hashes, "commit", "byte_length", "lang", "scale", "verified", "artifact_kind",
                              "review_scope", "reviewed_findings", "total_findings")}
    for k in ("release_id", "case_id", "brief_id"):
        out[k] = str(UUID(row[k]))
    return "DEV_SCALE_SIGNED " + json.dumps(out, sort_keys=True)


def load_timing(line: str) -> str | None:
    if line.startswith("DEV_SCALE_BUNDLE "):
        from apps.api.intake_diagnostics_contract import BundleReadResult

        marker = re.fullmatch(r"DEV_SCALE_BUNDLE ([A-Z_]{1,24})" + r" (0|[1-9][0-9]?)" * 5, line)
        if marker and marker[1] in BundleReadResult.__members__:
            observed, transient, masked, invalid, repeats = map(int, marker.groups()[1:])
            if (observed <= 52 and transient + masked + invalid <= observed
                    and repeats <= min(12, transient)):
                return line
        return None
    if line.startswith("DEV_SCALE_PRESERVE "):
        # The public workflow relay runs under plain Python, outside the backend venv.
        from apps.api.intake_diagnostics_contract import MAX_PRESERVE_MS, PreserveOutcome, PreserveStage

        marker = re.fullmatch(r"DEV_SCALE_PRESERVE ([A-Z_]{1,24}) ([A-Z_]{1,24}) (0|[1-9][0-9]{0,5})", line)
        if (marker and marker[1] in PreserveStage.__members__ and marker[2] in PreserveOutcome.__members__
                and int(marker[3]) <= MAX_PRESERVE_MS):
            return line
        return None
    match = re.fullmatch(
        r"DEV_SCALE_LOAD (START|CONTEXT|FIRST_RIGHTS|FETCH_PARSE|MAPPED_GEOMETRY|VISUAL|RECONCILE|FINAL_RIGHTS"
        r"|SNAPSHOT|SNAP_READ|SNAP_BOUND|BYTES_BOUND|BYTES_MASKED|BYTES_RETRY|BYTES_TRANSIENT|BYTES_INVALID"
        r"|BUNDLE_PRE|BUNDLE_OBJECTS|BUNDLE_POST|GEOMETRY_START|GEOMETRY_RETRY|GEOMETRY_UNAVAILABLE"
        r"|DECISIONS_READ|DECISIONS_BOUND|EXPORT_REPORT_READ|EXPORT_REPORT_BOUND"
        r"|EXPORT_RIGHTS_READ|EXPORT_RIGHTS_BOUND|EXPORT_CITATION_CHECK|EXPORT_CITATION_DONE|EXPORT_RENDERED"
        r"|GEOMETRY_BATCH|GEOMETRY_SPLIT"
        r"|GEOMETRY_BATCH_HTTP(?:400|401|403|404|429|500|502|503|504|_OTHER)"
        r"|GEOMETRY_BATCH_(?:TYPED_IO|OTHER_IO|BODY_LIMIT|INVALID|INTEGRITY))"
        r" (0|[1-9][0-9]{0,5})",
        line,
    )
    if match and int(match[2]) <= 600_000:
        return line
    return None


def emit(
    lines: Iterable[str], *, stage: str = "full", lang: str | None = None,
    scale: str | None = None, commit: str | None = None,
) -> int:
    staged = stage in ("preserve", "geometry")
    invalid_stage = stage != "full" and (
        not staged or lang not in ("fr", "nl") or scale != "limit"
        or not isinstance(commit, str) or re.fullmatch("[0-9a-f]{40}", commit) is None
    )
    verified_stage = storage_empty = stage_milestone = 0
    milestones = ["DEV_SCALE_INTAKE_COMPLETE", "DEV_SCALE_STEP READBACK PROGRESS 52/52 0"]
    if stage == "geometry":
        milestones += ["DEV_SCALE_STAGE INTAKE_OCR_INGESTED", "DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED",
                       "DEV_SCALE_OCR_CHECKED"]
    expected_stage = f"DEV_SCALE_STAGE_VERIFIED {stage} {lang} {scale} {commit} 52 {1000 if stage == 'geometry' else 0}"
    signed = clean = 0
    invalid_receipt = False
    for raw in lines:
        line = raw.rstrip()
        if staged and line in milestones:
            if stage_milestone < len(milestones) and line == milestones[stage_milestone]:
                stage_milestone += 1
            else:
                invalid_stage = True
        if staged and line == "DOSSIER_COMPLETE_SIGNED_JOURNEY_AND_TEARDOWN_PASSED":
            invalid_stage = True
        if line in _STAGES or (line.startswith("DEV_SCALE_ERROR ") and
                               line == "DEV_SCALE_ERROR " + public_error(line.removeprefix("DEV_SCALE_ERROR "))):
            if staged and (line.startswith(("DEV_SCALE_ERROR ", "DOSSIER_CORRECTED_",
                                            "DOSSIER_CORRECTION_"))
                           or (stage == "preserve" and line in {"DEV_SCALE_OCR_CHECKED",
                               "DEV_SCALE_STAGE INTAKE_OCR_INGESTED", "DEV_SCALE_STAGE INTAKE_CONFIRMATION_SAVED"})):
                invalid_stage = True
            if staged and line == "M05_STORAGE_EMPTY_VERIFIED":
                storage_empty += 1
                invalid_stage |= verified_stage != 1
            if line == "ZERO_RESIDUAL_VERIFIED":
                if staged:
                    invalid_stage |= storage_empty != 1 or verified_stage != 1
                clean += 1
            print(line, flush=True)
        elif line.startswith("DEV_SCALE_STAGE_VERIFIED "):
            if (staged and not invalid_stage and line == expected_stage and not clean and not storage_empty
                    and stage_milestone == len(milestones)):
                verified_stage += 1
                print(line, flush=True)
            else:
                invalid_stage = True
        elif load_timing(line):
            print(line, flush=True)
        elif re.fullmatch(r"DEV_SCALE_UPLOAD_RESPONSES [1-5][0-9]{2} [1-9][0-9]{0,4}", line):
            # HTTP status plus its cumulative count only. Never log source identity.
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
                # Do not close the driver's output pipe while its finally block
                # still has to remove the owned sources and users.
                invalid_receipt = True
                continue
            print(public, flush=True)
            signed += 1
    if staged:
        return 0 if not invalid_receipt and not invalid_stage and signed == 0 and verified_stage == storage_empty == clean == 1 else 1
    return 0 if not invalid_receipt and not invalid_stage and signed == clean == 1 else 1


if __name__ == "__main__":
    raise SystemExit(emit(sys.stdin, stage=os.getenv("CASEPROOF_DEV_SCALE_STAGE", "full"),
                          lang=os.getenv("CASEPROOF_DEV_SCALE_LANG"), scale=os.getenv("CASEPROOF_DEV_SCALE_SIZE"),
                          commit=os.getenv("GITHUB_SHA")))
