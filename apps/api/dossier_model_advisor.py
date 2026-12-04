"""Injectable, read-only model advice. Public composition does not enable this port."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_pipeline import Payload, ProviderCall, run_legal_review
from application.litigation.legal_model_review import prepare_legal_review_input
from apps.api.access_control import AccessFailure, AccessRejected

# Host must retrieve fresh consent for the authenticated actor, the current
# matter, the destination, the snapshot and the selected reference.
ReleaseIssuer = Callable[[str, str, str, str, str, str], ContentRelease | None]
CallStage = Literal["extraction", "verification"]
CallReservation = Callable[[ContentRelease, CallStage], bool]


@dataclass(frozen=True, slots=True)
class DossierModelAdvisor:
    destination: str
    issue_release: ReleaseIssuer
    extract: ProviderCall
    decide: ProviderCall
    reserve_call: CallReservation | None = None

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

        def dispatch(stage: CallStage, provider: ProviderCall, payload: Payload) -> Payload:
            release = authorize()
            if self.reserve_call is not None:
                # The host owns atomic budgets across requests and workers. A reservation
                # is never refunded for an unknown provider outcome.
                if self.reserve_call(release, stage) is not True:
                    raise AccessRejected(AccessFailure.RESOURCE_MASKED)
                authorize()
            return provider(payload)

        def gated_extractor(payload: Payload) -> Payload:
            return dispatch("extraction", self.extract, payload)

        def gated_verifier(payload: Payload) -> Payload:
            return dispatch("verification", self.decide, payload)

        result = run_legal_review(context, extract=gated_extractor, decide=gated_verifier)
        # Discard results if authorization was revoked during either call.
        authorize()
        return result
