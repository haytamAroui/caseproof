"""Private, signed-host content grants. Lookup is read-only and never authorizes for itself."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from application.litigation.content_release import ContentRelease
from apps.api.luna_run_ledger import ReviewRunLedger, digest_key
from apps.api.requesty_legal_review import DOSSIER_REQUESTY_DESTINATION

REVIEW_CONSENT_TERMS = "caseproof-requesty-eu-v1"
MAX_GRANT_SECONDS = 300
_AUDIT_RETENTION = timedelta(days=30).total_seconds()
_HEX64 = re.compile(r"[0-9a-f]{64}")
_CLAIM = re.compile(r"lclaim-[0-9a-f]{32}")


def _grant_keys(
    case: str, brief: str, snapshot: str, caller: str, reference: str | None, destination: str
) -> tuple[str, str, str]:
    if not (
        isinstance(case, str)
        and 0 < len(case) <= 128
        and isinstance(brief, str)
        and 0 < len(brief) <= 128
        and _HEX64.fullmatch(snapshot)
        and _HEX64.fullmatch(caller)
        and destination == DOSSIER_REQUESTY_DESTINATION
        and (reference is None or _CLAIM.fullmatch(reference))
    ):
        raise ValueError("invalid review grant scope")
    scope = digest_key("native-review-scope-v1", case, brief, snapshot, caller, destination)
    base = digest_key(scope, None)
    return scope, base, digest_key(scope, reference)


@dataclass(frozen=True)
class ReviewContentGrantStore:
    """Only trusted, authenticated Web routes can write. No bearer/document text is stored."""

    ledger: ReviewRunLedger
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    fixture_scope: tuple[str, str] | None = None
    case_eligible: Callable[[str], bool] | None = None

    def allows_case(self, case: str) -> bool:
        if self.case_eligible is not None:
            try:
                return self.case_eligible(case) is True
            except Exception:
                return False
        return True

    def allows_native_scope(self, case: str, brief: str) -> bool:
        if self.fixture_scope is not None and self.fixture_scope != (case, brief):
            return False
        return self.allows_case(case)

    def __post_init__(self) -> None:
        if self.ledger.managed_schema:
            return
        with self.ledger._txn() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS content_grant(k TEXT PRIMARY KEY,scope TEXT NOT NULL,"
                " issued DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL, revoked DOUBLE PRECISION, terms TEXT NOT NULL, token TEXT NOT NULL, run_key TEXT NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS content_grant_scope ON content_grant(scope)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS content_grant_event(k TEXT NOT NULL, observed DOUBLE PRECISION NOT NULL,"
                " action TEXT NOT NULL, terms TEXT NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS content_grant_event_date ON content_grant_event(observed)")

    @staticmethod
    def _release(release: ContentRelease, grant_id: str, expires: float) -> ContentRelease:
        return ContentRelease(
            case_id=release.case_id,
            brief_id=release.brief_id,
            snapshot_hash=release.snapshot_hash,
            destination=release.destination,
            caller_digest=release.caller_digest,
            expires_at=datetime.fromtimestamp(expires, UTC),
            reference_id=release.reference_id,
            grant_id=grant_id,
        )

    def record_grant(self, release: ContentRelease, terms_version: str) -> ContentRelease:
        """Trusted route only: caller has confirmed up-to-date terms for this exact revision/claim."""
        if not self.allows_native_scope(release.case_id, release.brief_id):
            raise ValueError("review is not enabled for this fixture")
        scope, base, key = _grant_keys(
            release.case_id,
            release.brief_id,
            release.snapshot_hash,
            release.caller_digest,
            release.reference_id,
            release.destination,
        )
        now = self.clock()
        remaining = (release.expires_at - now).total_seconds() if release.expires_at.tzinfo else -1
        if terms_version != REVIEW_CONSENT_TERMS or not 0 < remaining <= MAX_GRANT_SECONDS:
            raise ValueError("review terms or grant expiry invalid")
        expires = release.expires_at.timestamp()
        issued = now.timestamp()
        with self.ledger._txn() as db:
            if key != base:
                parent = db.execute(
                    "SELECT expires FROM content_grant WHERE k=? AND expires>? AND revoked IS NULL AND terms=?",
                    (base, issued, terms_version),
                ).fetchone()
                if parent is None:
                    raise ValueError("active draft authorization required")
                expires = min(expires, float(parent[0]))
            prior = db.execute(
                "SELECT token,expires FROM content_grant WHERE k=? AND expires>? AND revoked IS NULL AND terms=?",
                (key, issued, terms_version),
            ).fetchone()
            if prior is not None:
                # Duplicate/click retries must not stretch the original authorization.
                return self._release(release, str(prior[0]), float(prior[1]))
            # All provider runs already use typed, hashed immutable revision/selection keys.
            # Persist that non-secret binding so a broad revoke can erase cached responses
            # without knowing or retaining a raw reference or re-allowing a billed attempt.
            parent_key = (release.case_id, release.brief_id, release.snapshot_hash)
            if release.reference_id is None:
                run_key = digest_key(*parent_key)
            else:
                run_key = digest_key("selected-decision-v1", *parent_key, release.reference_id)
            grant_id = uuid4().hex
            db.execute("DELETE FROM content_grant_event WHERE observed < ?", (issued - _AUDIT_RETENTION,))
            db.execute("DELETE FROM content_grant WHERE expires < ?", (issued - _AUDIT_RETENTION,))
            db.execute(
                "INSERT INTO content_grant VALUES(?,?,?,?,NULL,?,?,?) ON CONFLICT(k) DO UPDATE SET "
                "issued=excluded.issued,expires=excluded.expires,terms=excluded.terms,revoked=NULL,token=excluded.token,run_key=excluded.run_key",
                (key, scope, issued, expires, terms_version, grant_id, run_key),
            )
            db.execute(
                "INSERT INTO content_grant_event VALUES(?,?,?,?)", (key, issued, "grant", terms_version)
            )
        return self._release(release, grant_id, expires)

    def revoke_grant(
        self, case: str, brief: str, snapshot: str, bearer: str, reference: str | None, destination: str
    ) -> None:
        if self.fixture_scope is not None and self.fixture_scope != (case, brief):
            raise ValueError("review is not enabled for this fixture")
        caller = hashlib.sha256(bearer.encode()).hexdigest()
        scope, _, key = _grant_keys(case, brief, snapshot, caller, reference, destination)
        now = self.clock().timestamp()
        with self.ledger._txn() as db:
            column, value = ("scope", scope) if reference is None else ("k", key)
            db.execute(
                f"INSERT INTO content_grant_event SELECT k,?,'revoke',terms FROM content_grant "
                f"WHERE {column}=? AND revoked IS NULL AND expires>?",
                (now, value, now),
            )
            db.execute(
                f"UPDATE review_run SET body=NULL,status=CASE WHEN status='running' "
                f"THEN 'outcome_unknown' ELSE 'result_expired' END "
                f"WHERE owner=? AND status IN ('running','done') AND k IN "
                f"(SELECT run_key FROM content_grant WHERE {column}=?)",
                (caller, value),
            )
            db.execute(
                f"UPDATE content_grant SET revoked=? WHERE {column}=? AND revoked IS NULL", (now, value)
            )

    def lookup(
        self, bearer: str, case: str, brief: str, snapshot: str, reference: str | None, destination: str
    ) -> ContentRelease | None:
        if not self.allows_native_scope(case, brief):
            return None
        caller = hashlib.sha256(bearer.encode()).hexdigest()
        try:
            _, base, key = _grant_keys(case, brief, snapshot, caller, reference, destination)
        except (TypeError, ValueError):
            return None
        now = self.clock()
        with self.ledger._txn() as db:
            rows = dict(
                (k, (str(grant_id), float(expires)))
                for k, grant_id, expires in db.execute(
                    "SELECT k,token,expires FROM content_grant WHERE k IN (?,?) AND terms=? "
                    "AND expires>? AND revoked IS NULL",
                    (base, key, REVIEW_CONSENT_TERMS, now.timestamp()),
                )
            )
        if key not in rows or base not in rows:
            return None
        grant_id, expires = rows[key]
        return self._release(
            ContentRelease(case, brief, snapshot, destination, caller, now, reference), grant_id, expires
        )
