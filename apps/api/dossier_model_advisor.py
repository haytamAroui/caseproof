"""Injectable, read-only model advice. Public composition does not enable this port."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_pipeline import CallStage, Payload, ProviderCall, run_legal_review
from application.litigation.legal_model_review import prepare_legal_review_input
from apps.api.access_control import AccessFailure, AccessRejected

# Host must retrieve fresh consent for the authenticated actor, the current
# matter, the destination, the snapshot and the selected reference.
ReleaseIssuer = Callable[[str, str, str, str, str, str], ContentRelease | None]
CallReservation = Callable[[ContentRelease, CallStage], bool]


@dataclass(frozen=True, slots=True)
class DossierModelAdvisor:
    destination: str
    issue_release: ReleaseIssuer
    extract: ProviderCall
    decide: ProviderCall
    reserve_call: CallReservation | None = None
    # Only the actual provider factory sets this; a custom injected port is not attested.
    decision_rubric: str | None = None

    def _authorize(
        self,
        report: dict[str, Any],
        bearer: str,
        reference_id: str,
    ) -> ContentRelease:
        case, brief, snapshot = (report[key] for key in ("case_id", "brief_id", "snapshot_hash"))
        try:
            release = self.issue_release(bearer, case, brief, snapshot, reference_id, self.destination)
            if release is not None and release.reference_id == reference_id and release.permits(
                bearer=bearer,
                case_id=case,
                brief_id=brief,
                snapshot_hash=snapshot,
                reference_id=reference_id,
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
        require_current_scope: Callable[[], None],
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

        def before_call(stage: CallStage) -> None:
            release = authorize()
            if self.reserve_call is not None:
                # Never refund a reservation for an uncertain provider outcome.
                if self.reserve_call(release, stage) is not True:
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            require_current_scope()
            # The signed scope check may take time. Consult destination consent again.
            authorize()

        result = run_legal_review(context, extract=self.extract, decide=self.decide, before_call=before_call)
        # Discard results if authorization was revoked during either call.
        authorize()
        return {**result, "decision_rubric": self.decision_rubric} if self.decision_rubric else result
