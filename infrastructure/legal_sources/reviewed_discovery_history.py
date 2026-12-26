"""Read-only adapter: reviewed crosswalk -> exact, pinned, source-native mirror history.

Both digests are operator configuration, never accepted from a draft. The local
acceptance fixture is deliberately not a legal review or a production grant.
No network call, article body, released edition, or verdict enters this port.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SOURCE
from application.litigation.legal_discovery_catalog import CatalogResult
from application.litigation.legal_discovery_history import (
    HISTORY_REASONS,
    ISSUES,
    MAX_TIMING_NOTICES,
    NATIVE_ACT,
    OID,
    SHA256,
    HistoricalDisplayDenied,
    HistoricalIdentity,
    HistoricalMappingReceipt,
    HistoricalResearchResult,
    HistoricalTimingNotice,
    HistoricalVersionLead,
    HistoryDisplayPolicy,
    HistoryReason,
    Lang,
    ReviewedHistoricalBinding,
    is_iso_day,
    safe_label,
    safe_path,
    valid_token,
)
from infrastructure.legal_sources.discovery_lexifina import (
    LEXIFINA_PIN,
    MAX_EVENTS,
    MAX_RECORDS,
    Act,
    Event,
    NativeHistoryIndex,
    Provision,
    Timing,
)

MAPPING_SCHEMA = "caseproof-reviewed-historical-research-mapping-v1"
PRODUCTION_SCOPE = "reviewed_research_identity_only"
FIXTURE_SCOPE = "local_acceptance_only"
_MAX_HISTORY_BYTES = 64 * 1024 * 1024
_MAX_MAPPING_BYTES = 16 * 1024 * 1024
_MAX_MAPPINGS = 50_000
_KINDS = ("text", "placeholder", "repeal_marker", "deleted")
_NATIVE_SOURCE: Literal["lexifina/belgium-law"] = "lexifina/belgium-law"


class HistoricalResearchConfigurationError(ValueError):
    """Fixed diagnostic only; a bad local file must not echo any of its content."""


def _check(condition: bool) -> None:
    if not condition:
        raise HistoricalResearchConfigurationError("invalid_historical_research_configuration")


def _row(obj: Any, keys: str) -> dict[str, Any]:
    _check(type(obj) is dict and obj.keys() == set(keys.split()))
    return cast(dict[str, Any], obj)


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _check(key not in result)
        result[key] = value
    return result


def _read_pin(path: Path, expected_digest: str, limit: int) -> dict[str, Any]:
    _check(valid_token(expected_digest, SHA256))
    try:
        with path.open("rb") as file:
            raw = file.read(limit + 1)
        _check(len(raw) <= limit and hashlib.sha256(raw).hexdigest() == expected_digest)
        obj = json.loads(raw, object_pairs_hook=_unique_pairs)
        _check(type(obj) is dict)
        return cast(dict[str, Any], obj)
    except (OSError, ValueError, UnicodeError, RecursionError, OverflowError):
        raise HistoricalResearchConfigurationError("historical_artifact_unavailable_or_invalid") from None


def _bindings(value: dict[str, Any], catalog_sha256: str, history_sha256: str,
              fixture_opt_in: bool) -> dict[HistoricalIdentity, ReviewedHistoricalBinding]:
    _row(value, "schema scope catalog_sha256 history_sha256 catalog_commit history_commit entries")
    _check(value["schema"] == MAPPING_SCHEMA and type(fixture_opt_in) is bool
           and (value["scope"] == PRODUCTION_SCOPE or (fixture_opt_in and value["scope"] == FIXTURE_SCOPE))
           and valid_token(catalog_sha256, SHA256) and value["catalog_sha256"] == catalog_sha256
           and value["history_sha256"] == history_sha256 and value["catalog_commit"] == LAWCODEX_COMMIT
           and value["history_commit"] == LEXIFINA_PIN)
    entries = value["entries"]
    _check(type(entries) is list and 0 < len(entries) <= _MAX_MAPPINGS)
    bindings: dict[HistoricalIdentity, ReviewedHistoricalBinding] = {}
    native: set[tuple[str, str, str]] = set()
    reviews: set[str] = set()
    for entry in entries:
        base = _row(entry, "identity catalog_blob_sha256 source_act source_article review_id evidence_sha256")
        ident = HistoricalIdentity(**_row(base["identity"], "act numac subdivision language article"))
        row = ReviewedHistoricalBinding(**{**base, "identity": ident})
        key = (row.source_act, row.source_article, ident.language)
        _check(ident not in bindings and key not in native and row.review_id not in reviews)
        bindings[ident] = row
        native.add(key)
        reviews.add(row.review_id)
    return bindings


def _checked_act(obj: Any) -> Act:
    a = Act(**_row(obj, "source_act root language reported_first reported_last"))
    _check(valid_token(a.source_act, NATIVE_ACT) and valid_token(a.root, r"[a-z0-9][a-z0-9/-]{0,159}")
           and all(valid_token(p, NATIVE_ACT) for p in a.root.split("/"))
           and a.language in ("fr", "nl"))
    _check((a.reported_first is None and a.reported_last is None)
           or (a.reported_first is not None and a.reported_last is not None
               and is_iso_day(a.reported_first) and is_iso_day(a.reported_last)
               and a.reported_first <= a.reported_last))
    return a


def _checked_record(obj: Any, act: Act, article: str) -> Provision:
    row = _row(obj, "source_act source_article language numac current_path current_kind events unresolved timing")
    _check(row["source_act"] == act.source_act and row["source_article"] == article
           and row["language"] == act.language and row["numac"] is None)
    roots = (act.root + "/", act.source_act + "/")

    def expected_path(path: Any) -> bool:
        return (safe_path(path) and str(path).startswith(roots)
                and PurePosixPath(path).name == article + ".md")

    _check((row["current_path"] is None and row["current_kind"] is None)
           or (expected_path(row["current_path"]) and row["current_kind"] in _KINDS[:-1]))
    issues = row["unresolved"]
    _check(type(issues) is list and len(issues) <= len(ISSUES)
           and all(type(x) is str and x in ISSUES for x in issues) and len(issues) == len(set(issues)))
    _check(type(row["timing"]) is list and len(row["timing"]) <= MAX_TIMING_NOTICES
           and type(row["events"]) is list and len(row["events"]) <= MAX_EVENTS)
    timing: list[Timing] = []
    for obj_time in row["timing"]:
        t = HistoricalTimingNotice(**_row(obj_time, "effective publication amending_act_label"))
        timing.append(Timing(t.effective, t.publication, t.amending_act_label))
    events: list[Event] = []
    commits: set[str] = set()
    for obj_event in row["events"]:
        e = Event(**_row(
            obj_event, "commit path git_blob_sha raw_sha256 kind mirror_in_force reported_publication amending_act_label",
        ))
        _check(valid_token(e.commit, OID) and e.commit not in commits and expected_path(e.path)
               and e.kind in _KINDS and (e.reported_publication is None or is_iso_day(e.reported_publication))
               and (e.amending_act_label is None or safe_label(e.amending_act_label)))
        _check((e.kind == "deleted" and e.git_blob_sha is None and e.raw_sha256 is None) or (
            e.kind != "deleted" and valid_token(e.git_blob_sha, OID) and valid_token(e.raw_sha256, SHA256)))
        _check(is_iso_day(e.mirror_in_force)
               or (e.mirror_in_force is None and "missing_in_force_trailer" in issues))
        if events:
            prev = events[-1].mirror_in_force
            _check((isinstance(prev, str) and isinstance(e.mirror_in_force, str) and prev < e.mirror_in_force)
                   or "non_unique_mirror_dates" in issues)
        events.append(e)
        commits.add(e.commit)
    return Provision(act.source_act, article, act.language, None, row["current_path"], row["current_kind"],
                     events, set(issues), timing)


def _history_index(value: dict[str, Any], bindings: dict[HistoricalIdentity, ReviewedHistoricalBinding]
                   ) -> NativeHistoryIndex:
    _row(value, "schema source pinned_commit synthetic research_only edition observation_day paths_sha256 "
                "reproduction_sha256 license_sha256 acts records summary")
    _check(value["schema"] == "caseproof-lexifina-native-history-research-v1"
           and value["research_only"] is True and value["edition"] == "NOT_ESTABLISHED"
           and value["source"] == _NATIVE_SOURCE and value["synthetic"] is False
           and value["pinned_commit"] == LEXIFINA_PIN and is_iso_day(value["observation_day"])
           and all(valid_token(value[k], SHA256) for k in ("paths_sha256", "reproduction_sha256", "license_sha256"))
           and type(value["acts"]) is list and len(value["acts"]) <= 202
           and type(value["records"]) is list and len(value["records"]) <= MAX_RECORDS
           and type(value["summary"]) is dict)
    acts: dict[str, Act] = {}
    for raw in value["acts"]:
        a = _checked_act(raw)
        _check(a.source_act not in acts)
        acts[a.source_act] = a
    wanted = {(b.source_act, b.source_article) for b in bindings.values()}
    records: dict[tuple[str, str], Provision] = {}
    for row in value["records"]:
        key = (row["source_act"], row["source_article"])
        if key in wanted:
            _check(key not in records and key[0] in acts)
            records[key] = _checked_record(row, acts[key[0]], key[1])
    return NativeHistoryIndex(LEXIFINA_PIN, _NATIVE_SOURCE, False, value["observation_day"],
                              value["paths_sha256"], value["reproduction_sha256"], value["license_sha256"],
                              acts, records, {})


class ReviewedHistoricalResearch:
    """Immutable, local research port. A missing map or ambiguous identity never guesses."""

    def __init__(self, *, mapping_path: Path, expected_mapping_sha256: str, catalog_sha256: str,
                 history_path: Path, expected_history_sha256: str, allow_local_acceptance_fixture: bool = False):
        try:
            self._bindings = _bindings(_read_pin(mapping_path, expected_mapping_sha256, _MAX_MAPPING_BYTES),
                                       catalog_sha256, expected_history_sha256, allow_local_acceptance_fixture)
            self._index = _history_index(_read_pin(history_path, expected_history_sha256, _MAX_HISTORY_BYTES),
                                        self._bindings)
        except (ValueError, KeyError, TypeError, RecursionError):
            raise HistoricalResearchConfigurationError("invalid_historical_research_configuration") from None

    def lookup(self, primary: CatalogResult, requested_date: str | None, *,
               may_display: HistoryDisplayPolicy) -> HistoricalResearchResult:
        day = requested_date if is_iso_day(requested_date) else None
        if not isinstance(primary, CatalogResult) or primary.status != "CANDIDATE" or len(primary.candidates) != 1:
            return HistoricalResearchResult("NO_LEAD", "primary_unresolved", day)
        if day is None:
            return HistoricalResearchResult("NO_LEAD", "historical_date_required", day)
        doc = primary.candidates[0]
        if doc.act is None or primary.article is None or doc.source != LAWCODEX_SOURCE or doc.commit != LAWCODEX_COMMIT:
            return HistoricalResearchResult("NO_LEAD", "historical_binding_missing", day)
        try:
            identity = HistoricalIdentity(doc.act, doc.numac, doc.subdivision, cast(Lang, doc.language),
                                          primary.article)
        except ValueError:
            return HistoricalResearchResult("NO_LEAD", "historical_binding_missing", day)
        binding = self._bindings.get(identity)
        if binding is None:
            return HistoricalResearchResult("NO_LEAD", "historical_binding_missing", day)
        if binding.catalog_blob_sha256 != doc.blob_sha256:
            return HistoricalResearchResult("NO_LEAD", "historical_binding_stale", day)
        try:
            result = self._lookup_bound(binding, day)
        except (KeyError, TypeError, ValueError, IndexError):
            return HistoricalResearchResult("UNAVAILABLE", "history_artifact_unavailable", day)
        try:
            allowed = may_display(binding, result)
        except Exception:
            raise HistoricalDisplayDenied("historical_research_display_denied") from None
        if allowed is not True:
            raise HistoricalDisplayDenied("historical_research_display_denied")
        return result

    def _lookup_bound(self, binding: ReviewedHistoricalBinding, day: str) -> HistoricalResearchResult:
        act, art, lang = binding.source_act, binding.source_article, binding.identity.language
        data = self._index.lookup(act, art, lang, day)
        _check(data["pinned_commit"] == LEXIFINA_PIN and data["source"] == _NATIVE_SOURCE
               and data["numac"] is None and data["edition"] == "NOT_ESTABLISHED" and data["research_only"] is True
               and (data["source_act"], data["source_article"], data["language"], data["requested_date"])
               == (act, art, lang, day) and data["reason"] in HISTORY_REASONS
               and data["status"] in ("HISTORICAL_LEAD", "NO_LEAD"))
        status = cast(Literal["HISTORICAL_LEAD", "NO_LEAD"], data["status"])
        lead = None
        if status == "HISTORICAL_LEAD":
            raw = _row(data["lead"], "commit path git_blob_sha raw_sha256 kind mirror_in_force "
                                     "reported_publication amending_act_label")
            seq = self._index.records[(act, art)].events
            lead = HistoricalVersionLead(
                **raw, date_role=("first_recorded_baseline_or_initial_act"
                                  if seq[0].commit == raw["commit"] else "recorded_later_change"),
            )
        else:
            _check(data["lead"] is None)
        notices = cast(list[dict[str, Any]], data.get("timing", []))
        details = cast(list[str], data.get("details", []))
        return HistoricalResearchResult(
            status, cast(HistoryReason, data["reason"]), day,
            HistoricalMappingReceipt(binding.review_id, binding.evidence_sha256),
            _NATIVE_SOURCE, LEXIFINA_PIN, act, art, lang, lead,
            tuple(HistoricalTimingNotice(**o) for o in notices), tuple(details),
        )
