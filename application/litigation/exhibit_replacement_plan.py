"""Pure replacement planning for an already authorized, verified PDF version.

No storage, transaction, authorization, idempotency, or alternate active state.
The future signed action must read authoritative inputs under the matter lock,
validate private readback, commit the effect and audit atomically, and derive
both manifest and signature from that single committed active set.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from application.capacity_envelope import MAX_INTAKE_BYTES, MAX_SOURCE_BYTES

_DIGEST = re.compile(r"[a-f0-9]{64}")
_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
_MAX_SOURCES = 512


@dataclass(frozen=True, slots=True)
class SourceVersion:
    document_id: str
    version_id: str
    role: Literal["draft", "inventory", "exhibit"]
    sha256: str
    byte_length: int
    media_type: str


@dataclass(frozen=True, slots=True)
class ActiveBundle:
    org_id: str
    matter_id: str
    confirmation_id: str
    sources: tuple[SourceVersion, ...]


@dataclass(frozen=True, slots=True)
class ReservedExhibit:
    org_id: str
    matter_id: str
    source: SourceVersion


@dataclass(frozen=True, slots=True)
class ReplacementPlan:
    previous: SourceVersion
    replacement: SourceVersion
    next_active_sources: tuple[SourceVersion, ...]
    requires_inventory_confirmation: Literal[True] = True
    transfers_prior_reviews: Literal[False] = False


def _version_identity_valid(source: SourceVersion) -> bool:
    return (
        _ID.fullmatch(source.document_id) is not None
        and _ID.fullmatch(source.version_id) is not None
        and _DIGEST.fullmatch(source.sha256) is not None
        and type(source.byte_length) is int and source.byte_length > 0
        and source.role in ("draft", "inventory", "exhibit")
    )


def plan_exhibit_replacement(
    *,
    expected: ActiveBundle,
    locked_current: ActiveBundle,
    previous_version_id: str,
    reservation: ReservedExhibit,
    activated_version_ids: Collection[str],
    signed_readback: bytes,
) -> ReplacementPlan:
    """Compare exact inputs, preserve old version and prepare one activation.

    Callers must supply the complete activated-version catalogue (including
    historical versions) and authorized PDF readback. This is not a PDF format
    validator; neither well-formed content nor upload authorization follows
    from a digest. A new version always needs a new review, even for equal bytes.
    """
    sources = locked_current.sources
    scope = locked_current.org_id, locked_current.matter_id
    if (
        not all(_ID.fullmatch(identity) for identity in (*scope, locked_current.confirmation_id))
        or scope != (reservation.org_id, reservation.matter_id)
        or expected != locked_current
    ):
        raise ValueError("replacement scope or confirmed bundle is stale")
    if (
        not 0 < len(sources) <= _MAX_SOURCES
        or not all(_version_identity_valid(source) for source in sources)
        or len({source.document_id for source in sources}) != len(sources)
        or len({source.version_id for source in sources}) != len(sources)
        or not all(source.version_id in activated_version_ids for source in sources)
    ):
        raise ValueError("active source catalogue is incomplete or ambiguous")
    previous = next((source for source in sources if source.version_id == previous_version_id), None)
    if previous is None or previous.role != "exhibit" or previous.media_type != "application/pdf":
        raise ValueError("active PDF exhibit required")
    replacement = reservation.source
    if (
        not _version_identity_valid(replacement)
        or replacement.document_id != previous.document_id
        or replacement.version_id in activated_version_ids
        or replacement.role != "exhibit"
        or replacement.media_type != "application/pdf"
    ):
        raise ValueError("reservation does not designate a new version of this PDF exhibit")
    if (
        not 0 < replacement.byte_length <= MAX_SOURCE_BYTES
        or replacement.byte_length != len(signed_readback)
        or replacement.sha256 != hashlib.sha256(signed_readback).hexdigest()
    ):
        raise ValueError("reserved original differs from private readback")
    next_sources = tuple(
        replacement if source.version_id == previous_version_id else source for source in sources
    )
    if sum(source.byte_length for source in next_sources if source.role != "inventory") > MAX_INTAKE_BYTES:
        raise ValueError("replacement exceeds the bundle capacity")
    # Keep every other pin verbatim. Return the existing immutable prior row so
    # a commit need never overwrite its bytes, locator, or historical identity.
    return ReplacementPlan(previous, replacement, next_sources)
