"""Read-only authorized frozen-report navigation; never runs a check."""
from __future__ import annotations

import http.client
import json
import re
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Header, Query
from pydantic import ValidationError

from application.litigation.workspace_contract import REPORT_CURSOR_PATTERN, ReportCatalogView
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.litigation_evidence_app import _token
from apps.api.supabase_config import supabase_host

_CURSOR_RE = re.compile(REPORT_CURSOR_PATTERN)


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone required")
    return parsed.astimezone(UTC)


def _parse_cursor(value: str) -> tuple[datetime, str]:
    if not _CURSOR_RE.fullmatch(value):
        raise ValueError("invalid cursor")
    ts_raw, digest = value.split("_", 1)
    return (_parse_utc(ts_raw), digest)


class WorkspaceReports:
    def __init__(self, key: str):
        self.key = key

    def read(self, bearer: str, case: str, after: str | None) -> ReportCatalogView:
        try:
            if str(UUID(case)) != case or UUID(case).int == 0:
                raise ValueError()
            after_key = _parse_cursor(after) if after is not None else None
        except ValueError:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED) from None
        con = http.client.HTTPSConnection(supabase_host(), timeout=15)
        try:
            con.request('POST', '/rest/v1/rpc/caseproof_workspace_reports_v2',
                        json.dumps({'p_case': case, 'p_after': after}).encode(),
                        {'apikey': self.key, 'Authorization': 'Bearer ' + bearer,
                         'Content-Type': 'application/json', 'Cache-Control': 'no-store'})
            response = con.getresponse()
            status, raw = response.status, response.read(32769)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            con.close()
        if status in (401, 403, 404):
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if status != 200 or len(raw) > 32768:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            projection = json.loads(raw)
            if not isinstance(projection, dict) or projection.get("schema") != "caseproof-workspace-reports-v2":
                raise ValueError("chronological database contract required")
            projection["schema"] = "caseproof-workspace-reports-v1"
            result = ReportCatalogView.model_validate(projection)
            keys = [(_parse_utc(r.created_at), r.snapshot_hash) for r in result.reports]
            hashes = [digest for _, digest in keys]
            if (
                result.case_id != case
                or len(set(hashes)) != len(hashes)
                or any(keys[i] >= keys[i - 1] for i in range(1, len(keys)))
                or (after_key is not None and any(k >= after_key for k in keys))
                or (
                    result.next_cursor is not None
                    and (len(keys) != 20 or _parse_cursor(result.next_cursor) != keys[-1])
                )
            ):
                raise ValueError()
            return result
        except (ValueError, ValidationError, TypeError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None


def create_workspace_reports_router(reports: WorkspaceReports | None) -> APIRouter:
    router = APIRouter()

    @router.get('/v2/workspace/matters/{case_id}/reports', response_model=ReportCatalogView,
                response_model_by_alias=True)
    def read(case_id: str, after: str | None = Query(default=None, pattern=REPORT_CURSOR_PATTERN),
             authorization: str | None = Header(default=None)) -> ReportCatalogView:
        bearer = _token(authorization)
        if reports is None:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        return reports.read(bearer, case_id, after)

    return router
