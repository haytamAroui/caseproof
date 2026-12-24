"""Read existing private matters through the signed Supabase invoker view.

The bearer is passed to PostgREST; the database derives the actor and applies
the existing matter RLS. This adapter never creates matters or grants.
"""
from __future__ import annotations

import http.client
import json
from datetime import datetime
from uuid import UUID

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.supabase_config import supabase_host


class SignedMatterCatalog:
    def __init__(self, publishable_key: str) -> None:
        if (not publishable_key.startswith("sb_publishable_") or len(publishable_key) > 512
                or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
                       for c in publishable_key)):
            raise ValueError("A development publishable key is required")
        self._key = publishable_key

    def list_matters(self, bearer: str) -> list[dict[str, object]]:
        if (not isinstance(bearer, str) or not 0 < len(bearer) <= 8192
                or any(not 33 <= ord(char) <= 126 for char in bearer)):
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        conn = http.client.HTTPSConnection(supabase_host(), timeout=12)
        try:
            path = ("/rest/v1/caseproof_private_matters?"
                    "select=case_id,case_revision,state,title,updated_at"
                    "&order=updated_at.desc,case_id.asc&limit=101")
            conn.request("GET", path, headers={
                "apikey": self._key, "Authorization": "Bearer " + bearer,
                "Accept": "application/json", "Cache-Control": "no-store",
            })
            response = conn.getresponse()
            status, raw = response.status, response.read(65537)
        except (OSError, TimeoutError, http.client.HTTPException):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        finally:
            conn.close()
        if status in (401, 403):
            raise AccessRejected(AccessFailure.AUTHENTICATION_REQUIRED)
        if status != 200 or len(raw) > 65_536:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        try:
            rows = json.loads(raw)
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError("too many matters")
            result = []
            for row in rows:
                case_id, revision, state = row["case_id"], row["case_revision"], row["state"]
                if (not isinstance(case_id, str) or str(UUID(case_id)) != case_id
                        or UUID(case_id).int == 0 or type(revision) is not int or revision < 1
                        or not isinstance(state, str) or len(state) > 64):
                    raise ValueError("invalid matter")
                entry: dict[str, object] = {
                    "case_id": case_id,
                    "case_revision": revision,
                    "state": state,
                }
                if "title" in row:
                    title = row["title"]
                    if title is not None and (
                        not isinstance(title, str)
                        or not 1 <= len(title) <= 160
                        or not title.strip()
                    ):
                        raise ValueError("invalid matter title")
                    entry["title"] = title
                if "updated_at" in row:
                    updated_at = row["updated_at"]
                    if updated_at is not None:
                        if not isinstance(updated_at, str) or not 1 <= len(updated_at) <= 64:
                            raise ValueError("invalid matter updated_at")
                        parsed = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                        if parsed.tzinfo is None or parsed.utcoffset() is None:
                            raise ValueError("invalid matter updated_at timezone")
                    entry["updated_at"] = updated_at
                result.append(entry)
            return result
        except (ValueError, TypeError, KeyError):
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
