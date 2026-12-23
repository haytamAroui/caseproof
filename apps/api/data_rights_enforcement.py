"""PR 2: explicit, fail-closed signed rights gate for protected operations.

A policy is never authorization by itself: callers MUST first resolve the exact
matter/source through the existing signed server authority. No bearer, matter,
policy authorization reference, or source bytes are logged.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from application.capacity_envelope import MAX_SOURCE_COUNT
from application.data_rights import Action, Decision, Evaluation, RightsPolicy, evaluate_detail
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.data_rights_signed import ShadowLookupUnavailable

LOGGER = logging.getLogger("caseproof.rights.enforcement")
MAX_BUNDLE_SOURCES = MAX_SOURCE_COUNT


class RightsPolicyReader(Protocol):
    def read(
        self, *, bearer: str, case_id: str, document_id: str, version_id: str,
    ) -> RightsPolicy | None: ...


@runtime_checkable
class BundleRightsPolicyReader(RightsPolicyReader, Protocol):
    def read_bundle(
        self, *, bearer: str, case_id: str, sources: Sequence[tuple[str, str]],
    ) -> tuple[RightsPolicy | None, ...]: ...


def _require_allow(result: Evaluation, action: Action) -> Evaluation:
    LOGGER.info(
        "rights_enforce action=%s decision=%s reason=%s policy_version=%s",
        action.value, result.decision.value, result.reason, result.policy_version,
    )
    if result.decision != Decision.ALLOW:
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)
    return result


@dataclass(frozen=True, slots=True)
class SignedRightsGate:
    reader: RightsPolicyReader

    def require(
        self, *, bearer: str, case_id: str, document_id: str,
        version_id: str, action: Action, same_matter: bool = True,
    ) -> Evaluation:
        """Require an explicit ALLOW; UNKNOWN, DENY and lookup errors never authorize."""
        if not isinstance(action, Action) or type(same_matter) is not bool:
            raise ValueError("A typed action and explicit scope are mandatory")
        try:
            policy = self.reader.read(
                bearer=bearer, case_id=case_id,
                document_id=document_id, version_id=version_id,
            )
            result = evaluate_detail(policy, action.value, same_matter=same_matter)
        except ShadowLookupUnavailable:
            LOGGER.warning("rights_enforce action=%s decision=unavailable", action.value)
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        except Exception:
            # An adapter bug must never silently allow processing or release.
            LOGGER.warning("rights_enforce action=%s decision=unavailable", action.value)
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
        return _require_allow(result, action)

    def require_bundle(
        self, *, bearer: str, case_id: str,
        sources: Sequence[Mapping[str, object]], action: Action,
        same_matter: bool = True,
    ) -> tuple[Evaluation, ...]:
        """The caller supplies SERVER-RESOLVED source identities, never client metadata."""
        if not isinstance(action, Action) or type(same_matter) is not bool:
            raise ValueError("A typed action and explicit scope are mandatory")
        if not sources or len(sources) > MAX_BUNDLE_SOURCES:
            raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
        found: set[str] = set()
        validated: list[tuple[str, str]] = []
        for row in sources:
            if not isinstance(row, Mapping):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            document_id, version_id = row.get("document_id"), row.get("version_id")
            if (
                not isinstance(document_id, str)
                or not isinstance(version_id, str)
                or not document_id or not version_id
                or version_id in found
            ):
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE)
            found.add(version_id)
            validated.append((document_id, version_id))
        if len(validated) == 1:
            document_id, version_id = validated[0]
            return (self.require(
                bearer=bearer, case_id=case_id, document_id=document_id,
                version_id=version_id, action=action, same_matter=same_matter,
            ),)

        if isinstance(self.reader, BundleRightsPolicyReader):
            # The signed deployment reader evaluates one authenticated DB
            # snapshot, preserving all fresh per-source decisions. A failed
            # batch must never trigger the legacy per-source path below.
            try:
                policies = self.reader.read_bundle(bearer=bearer, case_id=case_id, sources=validated)
                if len(policies) != len(validated):
                    raise ShadowLookupUnavailable("Incomplete rights bundle")
                evaluations = tuple(
                    evaluate_detail(policy, action.value, same_matter=same_matter)
                    for policy in policies
                )
            except Exception:
                LOGGER.warning("rights_enforce action=%s decision=unavailable batch_size=%d",
                               action.value, len(validated))
                raise AccessRejected(AccessFailure.SERVICE_UNAVAILABLE) from None
            return tuple(_require_allow(result, action) for result in evaluations)

        # Compatibility for explicitly injected single-source adapters (e.g.
        # deterministic fixtures). Actual signed deployment readers always
        # implement read_bundle above; never fall back following a read error.
        def _check(item: tuple[str, str]) -> tuple[Evaluation | None, BaseException | None]:
            doc_id, ver_id = item
            try:
                return (
                    self.require(
                        bearer=bearer, case_id=case_id, document_id=doc_id,
                        version_id=ver_id, action=action, same_matter=same_matter,
                    ),
                    None,
                )
            except BaseException as exc:
                return (None, exc)

        with ThreadPoolExecutor(max_workers=min(8, len(validated))) as pool:
            outcomes = list(pool.map(_check, validated))
        results: list[Evaluation] = []
        for evaluation, exc in outcomes:
            if exc is not None:
                raise exc
            assert evaluation is not None
            results.append(evaluation)
        return tuple(results)
