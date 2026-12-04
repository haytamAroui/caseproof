"""Injectable, read-only model advice. Public composition does not enable this port."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_pipeline import Payload, ProviderCall, run_legal_review
from application.litigation.legal_model_review import prepare_legal_review_input
from apps.api.access_control import AccessFailure, AccessRejected

# Host must retrieve fresh consent for the authenticated actor, the current
# matter, the destination, the snapshot and the selected reference.
ReleaseIssuer = Callable[[str, str, str, str, str, str], ContentRelease | None]


@dataclass(frozen=True, slots=True)
class DossierModelAdvisor:
    destination: str
    issue_release: ReleaseIssuer
    extract: ProviderCall
    decide: ProviderCall

    def _authorize(
        self,
        report: dict[str, Any],
        bearer: str,
        reference_id: str,
    ) -> ContentRelease:
        case, brief, snapshot = (report[key] for key in ("case_id", "brief_id", "snapshot_hash"))
        try:
            release = self.issue_release(bearer, case, brief, snapshot, reference_id, self.destination)
            if release is not None and release.permits(
                bearer=bearer,
                case_id=case,
                brief_id=brief,
                snapshot_hash=snapshot,
                destination=self.destination,
                now=datetime.now(UTC),
            ):
                return release
        except Exception:
            pass
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    def capability(
        self,
        *,
        report: dict[str, Any],
        bearer: str,
        reference_id: str,
    ) -> Payload:
        release = self._authorize(report, bearer, reference_id)
        try:
            prepare_legal_review_input(
                report=report,
                reference_id=reference_id,
                bearer=bearer,
                release=release,
                destination=self.destination,
                now=datetime.now(UTC),
            )
        except ValueError:
            return {"available": False}
        # Only expose the approved destination, not credentials or document text.
        return {"available": True, "destination": self.destination}

    def review(
        self,
        *,
        report: dict[str, Any],
        bearer: str,
        reference_id: str,
    ) -> Payload:
        def authorize() -> ContentRelease:
            return self._authorize(report, bearer, reference_id)

        initial = authorize()
        try:
            context = prepare_legal_review_input(
                report=report,
                reference_id=reference_id,
                bearer=bearer,
                release=initial,
                destination=self.destination,
                now=datetime.now(UTC),
            )
        except ValueError:
            return {"state": "not_evaluated", "reason": "unavailable_pinned_source"}

        def gated_extractor(payload: Payload) -> Payload:
            authorize()
            return self.extract(payload)

        def gated_verifier(payload: Payload) -> Payload:
            authorize()
            return self.decide(payload)

        result = run_legal_review(context, extract=gated_extractor, decide=gated_verifier)
        # Discard results if authorization was revoked during either call.
        authorize()
        return result
