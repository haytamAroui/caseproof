"""Research metadata about a *mirror*, never an applicable legal edition or a verdict."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import Literal, Protocol, get_args

from application.litigation.legal_discovery_catalog import CatalogResult, normalize_article_identifier

Lang = Literal["fr", "nl"]
HistoryStatus = Literal["NOT_CONFIGURED", "NO_LEAD", "HISTORICAL_LEAD", "UNAVAILABLE"]
HistoryReason = Literal[
    "not_configured", "primary_unresolved", "historical_date_required", "historical_binding_missing",
    "historical_binding_stale", "history_artifact_unavailable", "mirror_history_only",
    "source_act_not_indexed", "historical_language_unavailable", "mirror_span_unknown",
    "outside_reported_mirror_span", "source_article_not_indexed", "history_unresolved",
    "documented_retroactive_window", "before_first_recorded_version", "mirror_placeholder",
    "mirror_repeal_marker", "mirror_deleted",
]
DateRole = Literal["first_recorded_baseline_or_initial_act", "recorded_later_change"]
HISTORY_REASONS = frozenset(get_args(HistoryReason))
HISTORY_SOURCE_COMMIT = "7023dea256288742b76655079a4c4722555975d4"
MAX_TIMING_NOTICES = 64
TOKEN = r"[a-z][a-z0-9:-]{0,95}"
NATIVE_ACT = r"[a-z0-9][a-z0-9-]{0,159}"
NATIVE_ARTICLE = r"art-[0-9]{1,10}"
SHA256 = r"[a-f0-9]{64}"
OID = r"[a-f0-9]{40}"
REVIEW_ID = r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,95}"
ISSUES = frozenset({
    "documented_history_gap", "invalid_retroactive_note", "raw_history_gap",
    "ambiguous_source_paths", "missing_in_force_trailer", "non_unique_mirror_dates",
    "history_identity_gap", "pinned_tree_mismatch", "retroactive_note_without_recorded_event",
})


def valid_token(value: object, pattern: str) -> bool:
    return type(value) is str and re.fullmatch(pattern, value, re.ASCII) is not None


def is_iso_day(value: object) -> bool:
    if type(value) is not str or not valid_token(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}"):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def safe_label(value: object) -> bool:
    return type(value) is str and len(value) <= 120 and re.fullmatch(r"[\w .,/()'’°§-]+", value) is not None


def safe_path(value: object) -> bool:
    if type(value) is not str or len(value) > 1024:
        return False
    # Native paths are public, relative, POSIX paths. Never pass them to file I/O.
    path = PurePosixPath(value)
    return (
        len(path.parts) >= 2 and path.as_posix() == value and ".." not in path.parts
        and not path.is_absolute() and all(valid_token(p, r"[a-z0-9][a-z0-9.-]{0,180}") for p in path.parts)
        and valid_token(path.name, r"art-[a-z0-9-]{1,120}\.md")
    )


@dataclass(frozen=True, slots=True)
class HistoricalIdentity:
    act: str
    numac: str
    subdivision: str | None
    language: Lang
    article: str

    def __post_init__(self) -> None:
        if not (valid_token(self.act, TOKEN) and self.act.startswith("belgium:")
                and valid_token(self.numac, r"[0-9]{4}[0-9A-Z][0-9]{5}")
                and (self.subdivision is None or valid_token(self.subdivision, TOKEN))
                and self.language in ("fr", "nl") and valid_token(self.article, r"[1-9][0-9]{0,5}")
                and normalize_article_identifier(self.article) == self.article):
            raise ValueError("invalid_historical_catalog_identity")


@dataclass(frozen=True, slots=True)
class HistoricalMappingReceipt:
    review_id: str
    evidence_sha256: str

    def __post_init__(self) -> None:
        if not (valid_token(self.review_id, REVIEW_ID) and valid_token(self.evidence_sha256, SHA256)):
            raise ValueError("invalid_historical_mapping_receipt")


@dataclass(frozen=True, slots=True)
class ReviewedHistoricalBinding:
    identity: HistoricalIdentity
    catalog_blob_sha256: str
    source_act: str
    source_article: str
    review_id: str
    evidence_sha256: str

    def __post_init__(self) -> None:
        HistoricalMappingReceipt(self.review_id, self.evidence_sha256)
        if not (isinstance(self.identity, HistoricalIdentity) and valid_token(self.catalog_blob_sha256, SHA256)
                and valid_token(self.source_act, NATIVE_ACT) and valid_token(self.source_article, NATIVE_ARTICLE)
                and int(self.source_article[4:]) == int(self.identity.article)):
            raise ValueError("invalid_reviewed_historical_binding")


@dataclass(frozen=True, slots=True)
class HistoricalVersionLead:
    commit: str
    path: str
    git_blob_sha: str
    raw_sha256: str
    kind: Literal["text"]
    mirror_in_force: str
    reported_publication: str | None
    amending_act_label: str | None
    date_role: DateRole

    def __post_init__(self) -> None:
        if not (valid_token(self.commit, OID) and safe_path(self.path)
                and valid_token(self.git_blob_sha, OID) and valid_token(self.raw_sha256, SHA256)
                and self.kind == "text" and is_iso_day(self.mirror_in_force)
                and (self.reported_publication is None or is_iso_day(self.reported_publication))
                and (self.amending_act_label is None or safe_label(self.amending_act_label))
                and self.date_role in get_args(DateRole)):
            raise ValueError("invalid_historical_version_lead")


@dataclass(frozen=True, slots=True)
class HistoricalTimingNotice:
    effective: str
    publication: str
    amending_act_label: str

    def __post_init__(self) -> None:
        if not (is_iso_day(self.effective) and is_iso_day(self.publication)
                and self.effective < self.publication and safe_label(self.amending_act_label)):
            raise ValueError("invalid_historical_timing_notice")


@dataclass(frozen=True, slots=True)
class HistoricalResearchResult:
    status: HistoryStatus
    reason: HistoryReason
    requested_date: str | None = None
    mapping: HistoricalMappingReceipt | None = None
    source: Literal["lexifina/belgium-law"] | None = None
    pinned_commit: str | None = None
    source_act: str | None = None
    source_article: str | None = None
    language: Lang | None = None
    lead: HistoricalVersionLead | None = None
    timing: tuple[HistoricalTimingNotice, ...] = ()
    details: tuple[str, ...] = ()
    numac: None = None
    edition: Literal["NOT_ESTABLISHED"] = "NOT_ESTABLISHED"
    research_only: Literal[True] = True
    verified: Literal[False] = False

    def __post_init__(self) -> None:
        if not (self.verified is False and self.research_only is True and self.numac is None
                and self.edition == "NOT_ESTABLISHED" and self.status in get_args(HistoryStatus)
                and self.reason in HISTORY_REASONS and (self.requested_date is None or is_iso_day(self.requested_date))):
            raise ValueError("invalid_historical_research_result")
        for state, reason in (("NOT_CONFIGURED", "not_configured"), ("UNAVAILABLE", "history_artifact_unavailable"),
                              ("HISTORICAL_LEAD", "mirror_history_only")):
            if (self.status == state) != (self.reason == reason):
                raise ValueError("inconsistent_history_status")
        if ((self.status == "HISTORICAL_LEAD") != (self.lead is not None)
                or (self.lead is not None and not isinstance(self.lead, HistoricalVersionLead))):
            raise ValueError("inconsistent_history_lead")
        if (type(self.timing) is not tuple or len(self.timing) > MAX_TIMING_NOTICES
                or not all(isinstance(t, HistoricalTimingNotice) for t in self.timing)
                or type(self.details) is not tuple or len(self.details) > len(ISSUES)
                or not all(type(d) is str and d in ISSUES for d in self.details)
                or len(set(self.details)) != len(self.details)):
            raise ValueError("invalid_historical_diagnostics")
        unmapped = self.reason in {
            "not_configured", "primary_unresolved", "historical_date_required",
            "historical_binding_missing", "historical_binding_stale", "history_artifact_unavailable",
        }
        if unmapped:
            if any(x is not None for x in (self.mapping, self.source, self.pinned_commit, self.source_act,
                                            self.source_article, self.language, self.lead)) or self.timing or self.details:
                raise ValueError("unmapped_history_cannot_disclose_native_data")
        elif not (isinstance(self.mapping, HistoricalMappingReceipt) and self.source == "lexifina/belgium-law"
                  and self.pinned_commit == HISTORY_SOURCE_COMMIT and valid_token(self.source_act, NATIVE_ACT)
                  and valid_token(self.source_article, NATIVE_ARTICLE) and self.language in ("fr", "nl")
                  and self.requested_date is not None):
            raise ValueError("unbound_historical_research")
        if self.lead is not None and (
            self.requested_date is None or self.lead.mirror_in_force > self.requested_date
            or PurePosixPath(self.lead.path).stem != self.source_article
        ):
            raise ValueError("lead_does_not_bind_requested_article_and_date")
        if bool(self.details) != (self.reason == "history_unresolved"):
            raise ValueError("unexpected_historical_diagnostics")
        if self.timing and self.reason not in ("documented_retroactive_window", "mirror_history_only"):
            raise ValueError("unexpected_historical_timing")
        if self.reason == "documented_retroactive_window" and (
            not self.timing or self.requested_date is None
            or any(not t.effective <= self.requested_date < t.publication for t in self.timing)
        ):
            raise ValueError("retroactive_notice_does_not_bind_requested_date")
        if self.lead and any(t.publication != self.lead.mirror_in_force for t in self.timing):
            raise ValueError("timing_notice_does_not_bind_mirror_lead")

    @classmethod
    def not_configured(cls, requested_date: str | None = None) -> HistoricalResearchResult:
        return cls("NOT_CONFIGURED", "not_configured", requested_date if is_iso_day(requested_date) else None)


class HistoricalDisplayDenied(PermissionError):
    """The reviewed mapping does not grant permission to display a research lead."""


HistoryDisplayPolicy = Callable[[ReviewedHistoricalBinding, HistoricalResearchResult], bool]


class HistoricalResearchPort(Protocol):
    def lookup(self, primary: CatalogResult, requested_date: str | None, *,
               may_display: HistoryDisplayPolicy) -> HistoricalResearchResult: ...
