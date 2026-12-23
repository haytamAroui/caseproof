"""Read only the authenticated, immutable Word revision in a frozen report."""
from __future__ import annotations

import hashlib
from typing import Any

from application.capacity_envelope import MAX_SOURCE_BYTES
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore

_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def read_frozen_draft(store: DossierStore, bearer: str, report: dict[str, Any]) -> bytes:
    """Call only after an authorized frozen report and current processing grant."""
    brief = report.get("brief_id")
    case = report.get("case_id")
    sources = report.get("sources")
    if not isinstance(case, str) or not isinstance(brief, str) or not isinstance(sources, list):
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    drafts = [s for s in sources if isinstance(s, dict) and s.get("role") == "draft"]
    if len(drafts) != 1 or drafts[0].get("version_id") != brief:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    frozen = drafts[0]
    keys = ("role", "version_id", "document_id", "media_type", "byte_length", "sha256")
    if (
        frozen.get("media_type") != _DOCX
        or not isinstance(frozen.get("document_id"), str)
        or type(frozen.get("byte_length")) is not int
        or not 1 <= frozen["byte_length"] <= MAX_SOURCE_BYTES
    ):
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    row, body = store.source_original(bearer, case, brief, brief)
    if (
        any(row.get(k) != frozen.get(k) for k in keys)
        or not isinstance(body, bytes)
        or len(body) != frozen["byte_length"]
        or hashlib.sha256(body).hexdigest() != frozen.get("sha256")
    ):
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    return body
