"""Read-only, offline diagnosis of an operator-supplied Vlaamse Codex version listing.

Not a publisher verification service. No text, fetcher, rights decision or edition
promotion. A detached digest alone cannot bind a listing to its parent article:
the publisher's /Versies payload does not contain its parent ID. For now only
accept the independently observed URL + digest + existing pilot identity.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Any

from application.litigation.issuing_authorities import ACT, ARTICLE, BASE_ID

API = "https://codex.opendata.api.vlaanderen.be/api"
SOURCE_URL = f"{API}/WetgevingArtikel/1249132/Versies"
OBSERVED_SHA256 = "ea86fd90733f735945150b797bcef1caf6b36e3029e25e065f8bbde0bee5b549"
OBSERVED_ON = date(2026, 12, 25)


@dataclass(frozen=True, slots=True)
class VersionListingIdentity:
    """Registered operator research identity, not an author's or rights grant."""
    registered_resource_id: str
    act: str
    article: str
    language: str
    publisher_article_id: int
    listing_sha256: str
    observed_on: date

    @property
    def source_url(self) -> str:
        return f"{API}/WetgevingArtikel/{self.publisher_article_id}/Versies"


_HELD = VersionListingIdentity(BASE_ID, ACT, ARTICLE, "nl", 1249132, OBSERVED_SHA256, OBSERVED_ON)
# A different listing must be bound to the exact registered document and article;
# the command line cannot register a URL, a parent identity, or a new digest.
_REGISTERED = MappingProxyType({_HELD.source_url: _HELD})


def _na(reason: str) -> dict[str, object]:
    return {"status": "NOT_EXAMINED", "reason": reason, "verified": False,
            "edition": "NOT_ESTABLISHED", "article_version_id": None}


def _day(value: object, *, stamp: bool) -> date:
    if not isinstance(value, str) or (stamp and not value.endswith("T00:00:00")):
        raise ValueError
    s = value[:-9] if stamp else value
    d = date.fromisoformat(s)
    if d.isoformat() != s:
        raise ValueError
    return d


def _select(payload: Any, on: date, binding: VersionListingIdentity) -> dict[str, object]:
    if not isinstance(payload, dict) or set(payload) != {"TotaalAantal", "ResultatenLijst"}:
        return _na("version_list_schema_unrecognized")
    rows = payload["ResultatenLijst"]
    if (not isinstance(rows, list) or type(payload["TotaalAantal"]) is not int
            or payload["TotaalAantal"] != len(rows) or not 1 <= len(rows) <= 1024):
        return _na("incomplete_version_inventory")
    intervals: list[tuple[date, date | None, int]] = []
    ids: set[int] = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("ArtikelType") != "ART" or row.get("ArtikelNummer") != binding.article + ".":
            return _na("article_identity_mismatch")
        ident = row.get("Id")
        if type(ident) is not int or ident <= 0 or ident in ids or row.get("Link") != {
            "Rel": "self", "Href": f"{API}/WetgevingArtikelVersie/{ident}"
        }:
            return _na("version_identity_mismatch")
        ids.add(ident)
        if any(row.get(k) != "SpecifiedDate" for k in ("StartDatumConditie", "EindDatumConditie")):
            return _na("conditional_date_unresolved")
        try:
            start = _day(row["StartDatum"], stamp=True)
            end = _day(row["EindDatum"], stamp=True) if row["EindDatum"] is not None else None
        except (KeyError, ValueError):
            return _na("version_interval_invalid")
        if end is not None and end < start:
            return _na("version_interval_invalid")
        intervals.append((start, end, ident))
    intervals.sort(key=lambda i: i[0])
    for (_, previous_end, _), (next_start, _, _) in zip(intervals, intervals[1:], strict=False):
        if previous_end is None or next_start <= previous_end:
            return _na("overlapping_version_intervals")
    for start, end, ident in intervals:
        if start <= on and (end is None or on <= end):
            return {"status": "RESEARCH_LEAD", "reason": "publisher_version_metadata_in_interval",
                    "verified": False, "edition": "NOT_ESTABLISHED", "article_version_id": ident,
                    "registered_resource_id": binding.registered_resource_id, "act": binding.act,
                    "article": binding.article, "language": binding.language,
                    "source_url": binding.source_url, "source_sha256": binding.listing_sha256,
                    "requested_date": on.isoformat(), "publisher_start": start.isoformat(),
                    "publisher_end_inclusive": end.isoformat() if end is not None else None,
                    "snapshot_observed_on": binding.observed_on.isoformat()}
    return _na("outside_recorded_article_intervals")


def inspect_versions(raw: bytes, *, source_url: str, expected_sha256: str, requested_date: str) -> dict[str, object]:
    """Return a version *lead*, never wording or the law applicable to a matter.

    Refuse unrecognised snapshots instead of following the publisher's possible
    latest-version fallback. Future/modifier-dependent cases require fresh evidence.
    """
    binding = _REGISTERED.get(source_url) if isinstance(source_url, str) else None
    if binding is None:
        return _na("source_url_or_article_not_bound")
    if not isinstance(raw, bytes) or len(raw) > 1024 * 1024:
        return _na("payload_invalid")
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        return _na("detached_digest_mismatch")
    if expected_sha256 != binding.listing_sha256:
        return _na("snapshot_not_bound_to_article")
    try:
        when = _day(requested_date, stamp=False)
    except ValueError:
        return _na("explicit_iso_date_required")
    if when > binding.observed_on:
        return _na("requested_date_after_observation")
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        return _na("version_list_schema_unrecognized")
    return _select(obj, when, binding)
