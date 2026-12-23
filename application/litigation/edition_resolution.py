"""Resolve the text of one provision at a date; never determine legal applicability.

The catalogue is a reviewed *knowledge snapshot*, separate from legal time. A
later-discovered correction creates a different pinned catalogue, never an edit
to past results. Trust comes from an out-of-band approval of these exact bytes,
not a digest copied from the catalogue itself. This module has no network I/O.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from application.litigation.corpus import ArticleRecord, CorpusError

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", strict=True)]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}$", strict=True)]
Language = Literal["fr", "nl"]
Basis = Literal["draft_stated_date", "lawyer_selected_date", "unspecified"]
Reason = Literal[
    "dated_text_pinned", "date_required", "invalid_requested_date", "outside_reviewed_coverage",
    "provision_or_language_not_reviewed", "ambiguous_subdivision", "edition_gap", "edition_overlap",
    "unknown_interval", "transition_review_required", "edition_choice_required", "source_binding_mismatch",
]
Flag = Literal["transition", "deferred_commencement", "retroactivity", "uncertain_repeal", "correction_pending", "conflict"]
MAX_CATALOG_BYTES = 4 * 1024 * 1024


def _day(value: str) -> str:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("use ISO YYYY-MM-DD")
    date.fromisoformat(value)
    return value


Day = Annotated[str, AfterValidator(_day)]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class EditionInterval(_Frozen):
    edition_id: Identifier  # Publisher/source edition; not necessarily the composite pack version.
    pack_version: Identifier
    source_sha256: Digest
    article_sha256: Digest
    source_evidence_sha256: Digest  # Reviewed publication/commencement evidence receipt.
    effective_from: Day | None
    effective_to_exclusive: Day | None
    reviewed_open_end: bool = False
    review_flags: tuple[Flag, ...] = Field(default=(), max_length=6)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.effective_to_exclusive and (
            self.reviewed_open_end or self.effective_from and self.effective_from >= self.effective_to_exclusive
        ):
            raise ValueError("invalid or empty effective interval")
        return self


class ProvisionHistory(_Frozen):
    act: Identifier
    subdivision: Identifier
    article: Identifier
    language: Language
    coverage_from: Day
    coverage_until_exclusive: Day
    intervals: tuple[EditionInterval, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.coverage_from >= self.coverage_until_exclusive:
            raise ValueError("empty coverage")
        if len({r.edition_id for r in self.intervals}) != len(self.intervals):
            raise ValueError("duplicate source edition for a provision")
        return self


class _CatalogDocument(_Frozen):
    schema_version: Literal[1]
    purpose: Literal["reviewed_publication_history"]
    corpus_pack_sha256: Digest
    reviewed_as_of: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
    histories: tuple[ProvisionHistory, ...] = Field(min_length=1, max_length=4096)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        datetime.fromisoformat(self.reviewed_as_of)
        if len({(h.act, h.subdivision, h.article, h.language) for h in self.histories}) != len(self.histories):
            raise ValueError("duplicate provision history")
        return self


class EditionResolutionView(_Frozen):
    schema_version: Literal[1] = 1
    state: Literal["pinned_text", "unresolved"]
    reason: Reason
    requested_date: str | None
    date_basis: Basis
    applicability: Literal["human_review_required"] = "human_review_required"
    catalog_sha256: Digest
    catalog_reviewed_as_of: str
    act: str
    article: str
    language: str
    subdivision: str | None
    candidate_ids: list[str] = Field(max_length=64)
    selected_edition_id: str | None = None
    selected_version: str | None = None
    source_evidence_sha256: Digest | None = None
    coverage_until_exclusive: str | None = None


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate catalogue property")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class ReviewedEditionCatalog:
    sha256: str
    corpus_pack_sha256: str
    reviewed_as_of: str
    histories: Mapping[tuple[str, str, str], tuple[ProvisionHistory, ...]]


def decode_reviewed_editions(raw: bytes, *, expected_sha256: str, corpus_pack_sha256: str) -> ReviewedEditionCatalog:
    """Only decode an exact, bounded artifact with an independent, case-selected pin."""
    if not 0 < len(raw) <= MAX_CATALOG_BYTES or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise CorpusError("reviewed edition catalogue bytes do not match pin")
    try:
        # Reject ambiguous JSON (Pydantic's JSON mode otherwise accepts duplicate keys).
        json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
        doc = _CatalogDocument.model_validate_json(raw)
    except (ValueError, RecursionError) as exc:
        raise CorpusError("invalid reviewed edition catalogue") from exc
    if doc.corpus_pack_sha256 != corpus_pack_sha256:
        raise CorpusError("edition catalogue belongs to a different corpus selection")
    index: dict[tuple[str, str, str], list[ProvisionHistory]] = {}
    for h in doc.histories:
        index.setdefault((h.act, h.article, h.language), []).append(h)
    return ReviewedEditionCatalog(expected_sha256, doc.corpus_pack_sha256, doc.reviewed_as_of,
                                MappingProxyType({k: tuple(v) for k, v in index.items()}))


def _archive_path(directory: Path, pin: str) -> Path:
    if re.fullmatch(r"[a-f0-9]{64}", pin) is None:
        raise CorpusError("full approved edition digest required")
    archive = directory / "reviewed-editions"
    if archive.is_symlink() or archive.resolve().parent != directory.resolve():
        raise CorpusError("edition archive path refused")
    return archive / f"{pin}.json"


def install_reviewed_editions(
    directory: Path, raw: bytes, *, expected_sha256: str, corpus_pack_sha256: str,
) -> ReviewedEditionCatalog:
    """Operator-only local install; append atomically and leave older reviewed bytes addressable."""
    catalog = decode_reviewed_editions(raw, expected_sha256=expected_sha256, corpus_pack_sha256=corpus_pack_sha256)
    target = _archive_path(directory, expected_sha256)
    target.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".edition-", delete=False) as handle:
        staging = Path(handle.name)
        handle.write(raw)
    try:
        try:
            os.link(staging, target)
        except FileExistsError:
            return load_reviewed_editions(directory, expected_sha256=expected_sha256, corpus_pack_sha256=corpus_pack_sha256)
    finally:
        staging.unlink()
    return catalog


def load_reviewed_editions(directory: Path, *, expected_sha256: str, corpus_pack_sha256: str) -> ReviewedEditionCatalog:
    """Read the exact immutable edition; never consult a latest pointer or an applicant-supplied path."""
    path = _archive_path(directory, expected_sha256)
    if path.is_symlink() or path.resolve().parent != path.parent.resolve() or not path.is_file():
        raise CorpusError("pinned edition catalogue unavailable")
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_CATALOG_BYTES + 1)
    except OSError as exc:
        raise CorpusError("pinned edition catalogue unreadable") from exc
    return decode_reviewed_editions(raw, expected_sha256=expected_sha256, corpus_pack_sha256=corpus_pack_sha256)


def resolve_edition(
    catalog: ReviewedEditionCatalog, *, act: str, article: str, language: str, requested_date: str | None,
    date_basis: Basis, selected_record: ArticleRecord | None,
) -> EditionResolutionView:
    """Check, never override, the edition actually checked by the existing deterministic engine.

    Unknown boundaries, outside coverage, untimed transitions and conflicting
    records cannot select an edition. A unique *different* version is offered
    only as a candidate; selecting it requires changing the matter's pin.
    """
    hist = catalog.histories.get((act, article, language), ())
    h = hist[0] if len(hist) == 1 else None
    ids: list[str] = []

    def result(reason: Reason, winner: EditionInterval | None = None) -> EditionResolutionView:
        return EditionResolutionView(
            state="pinned_text" if winner else "unresolved", reason=reason, requested_date=requested_date,
            date_basis=date_basis, catalog_sha256=catalog.sha256, catalog_reviewed_as_of=catalog.reviewed_as_of,
            act=act, article=article, language=language, subdivision=h.subdivision if h else None,
            candidate_ids=sorted(ids), selected_edition_id=winner.edition_id if winner else None,
            selected_version=winner.pack_version if winner else None,
            source_evidence_sha256=winner.source_evidence_sha256 if winner else None,
            coverage_until_exclusive=h.coverage_until_exclusive if h else None,
        )

    if requested_date is None or date_basis == "unspecified":
        return result("date_required")
    try:
        _day(requested_date)
    except ValueError:
        return result("invalid_requested_date")
    if not hist:
        return result("provision_or_language_not_reviewed")
    if h is None:
        return result("ambiguous_subdivision")
    if not h.coverage_from <= requested_date < h.coverage_until_exclusive or requested_date > catalog.reviewed_as_of[:10]:
        return result("outside_reviewed_coverage")
    possible = [r for r in h.intervals if (r.effective_from is None or r.effective_from <= requested_date)
                and (r.effective_to_exclusive is None or requested_date < r.effective_to_exclusive)]
    ids.extend(r.edition_id for r in possible)
    if any(r.effective_from is None or r.effective_to_exclusive is None and not r.reviewed_open_end for r in possible):
        return result("unknown_interval")
    if not possible:
        return result("edition_gap")
    if len(possible) != 1:
        return result("edition_overlap")
    candidate = possible[0]
    if candidate.review_flags:
        return result("transition_review_required")
    if selected_record is None or selected_record.version != candidate.pack_version:
        return result("edition_choice_required")
    if ((selected_record.act, selected_record.article, selected_record.language) != (act, article, language)
            or selected_record.original_sha256 != candidate.source_sha256
            or selected_record.derived_sha256 != candidate.article_sha256 or selected_record.source_artifact_kind == "synthetic"
            or selected_record.source_uri.lower().startswith("urn:synthetic:")
            or "offline verification fixture" in selected_record.source_notes.lower()):
        return result("source_binding_mismatch")
    return result("dated_text_pinned", candidate)
