"""Explicit signed-app research composition, independent of corpus authority."""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SOURCE
from application.litigation.legal_discovery_catalog import CatalogDocument, CatalogIndex, CatalogQuery
from application.litigation.legal_discovery_history import HistoricalResearchResult, ReviewedHistoricalBinding
from application.litigation.legal_discovery_locators import (
    ResearchLocatorIndex,
    ResearchLocatorLink,
    ResearchLocatorRecord,
)
from infrastructure.legal_sources.discovery_lexifina import LEXIFINA_PIN
from infrastructure.legal_sources.discovery_research_locators import load_research_locators
from infrastructure.legal_sources.reviewed_discovery_history import ReviewedHistoricalResearch

_PREFIX = "CASEPROOF_LEGAL_DISCOVERY_"
_CATALOG = ("CATALOG_PATH", "CATALOG_SHA256", "DISPLAY_POLICY_PATH", "DISPLAY_POLICY_SHA256")
_HISTORY = ("HISTORY_PATH", "HISTORY_SHA256", "MAPPING_PATH", "MAPPING_SHA256")
_LOCATORS = ("RESEARCH_LOCATORS_PATH", "RESEARCH_LOCATORS_SHA256", "LOCATOR_POLICY_PATH", "LOCATOR_POLICY_SHA256")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NUMAC = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}\Z")
_REVIEW = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}\Z")
_MAX_POLICY_BYTES = 16 * 1024**2
_MAX_ROWS = 50_000


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate discovery display policy key")
        value[key] = item
    return value


def _digest(value: object) -> bool:
    return type(value) is str and _SHA.fullmatch(value) is not None


def _day(value: object) -> date:
    if type(value) is not str:
        raise ValueError("invalid discovery display policy date")
    out = date.fromisoformat(value)
    if value != out.isoformat():
        raise ValueError("invalid discovery display policy date")
    return out


def _today() -> date:
    return datetime.now(UTC).date()


def _path(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError("invalid protected discovery artifact path")
    return p


def _fingerprint(path: Path) -> tuple[int, int, int, int, int]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("untrusted discovery display policy path")
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _pinned_policy(path: Path, sha: str) -> tuple[Any, tuple[int, int, int, int, int]]:
    if not _digest(sha):
        raise ValueError("discovery display policy pin required")
    try:
        before = _fingerprint(path)
        if not 0 < before[2] <= _MAX_POLICY_BYTES:
            raise ValueError("invalid discovery display policy size")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as f:
            info = os.fstat(f.fileno())
            if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != before:
                raise ValueError("discovery display policy changed while opening")
            data = f.read(before[2] + 1)
        if _fingerprint(path) != before:
            raise ValueError("discovery display policy changed while reading")
        if len(data) != before[2] or hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("invalid discovery display policy pin")
        v = json.loads(data, object_pairs_hook=_pairs)
    except (OSError, UnicodeError, RecursionError, TypeError, ValueError):
        raise ValueError("discovery display policy unavailable") from None
    return v, before


class DiscoveryDisplayPolicy:
    """Independent, pinned record-specific authorization to show metadata."""

    def __init__(
        self, path: Path, sha: str, *, catalog_sha: str,
        history_sha: str | None, mapping_sha: str | None,
    ) -> None:
        if not _digest(sha) or not _digest(catalog_sha):
            raise ValueError("discovery display policy pin required")
        v, before = _pinned_policy(path, sha)
        if not isinstance(v, dict) or set(v) != {
            "schema", "scope", "catalog_sha256", "history_sha256", "mapping_sha256",
            "expires_on", "records", "history_mappings",
        }:
            raise ValueError("invalid discovery display policy fields")
        if (v["schema"] != "caseproof-discovery-display-policy-v1"
                or v["scope"] != "reviewed_metadata_display_only"
                or v["catalog_sha256"] != catalog_sha or v["history_sha256"] != history_sha
                or v["mapping_sha256"] != mapping_sha):
            raise ValueError("discovery display policy artifact mismatch")
        self._expires = _day(v["expires_on"])
        if self._expires < _today():
            raise ValueError("discovery display policy expired")
        records, history = v["records"], v["history_mappings"]
        if (not isinstance(records, list) or not 1 <= len(records) <= _MAX_ROWS
                or not isinstance(history, list) or len(history) > _MAX_ROWS
                or (history_sha is None and history)):
            raise ValueError("invalid discovery display policy rows")
        approved_records: set[tuple[str, str, str]] = set()
        for row in records:
            if (not isinstance(row, dict) or set(row) != {"numac", "language", "blob_sha256", "review_id"}
                    or not isinstance(row["numac"], str) or not _NUMAC.fullmatch(row["numac"])
                    or row["language"] not in ("fr", "nl") or not _digest(row["blob_sha256"])
                    or not isinstance(row["review_id"], str) or not _REVIEW.fullmatch(row["review_id"])):
                raise ValueError("invalid discovery display record")
            key = row["numac"], row["language"], row["blob_sha256"]
            if key in approved_records:
                raise ValueError("duplicate discovery display record")
            approved_records.add(key)
        approved_history: set[tuple[str, str]] = set()
        for row in history:
            if (not isinstance(row, dict) or set(row) != {"review_id", "evidence_sha256"}
                    or not isinstance(row["review_id"], str) or not _REVIEW.fullmatch(row["review_id"])
                    or not _digest(row["evidence_sha256"])):
                raise ValueError("invalid historical display mapping")
            history_key = row["review_id"], row["evidence_sha256"]
            if history_key in approved_history:
                raise ValueError("duplicate historical display mapping")
            approved_history.add(history_key)
        self._records = frozenset(approved_records)
        self._history = frozenset(approved_history)
        self._path = path
        self._fingerprint = before

    def is_active(self) -> bool:
        try:
            return _today() <= self._expires and _fingerprint(self._path) == self._fingerprint
        except (OSError, ValueError):
            return False

    def may_display_catalog(self, record: CatalogDocument) -> bool:
        return bool(self.is_active() and not record.synthetic
                    and record.source == LAWCODEX_SOURCE and record.commit == LAWCODEX_COMMIT
                    and (record.numac, record.language, record.blob_sha256) in self._records)

    def may_display_history(self, binding: ReviewedHistoricalBinding, result: HistoricalResearchResult) -> bool:
        return bool(self.is_active()
                    and (binding.identity.numac, binding.identity.language, binding.catalog_blob_sha256) in self._records
                    and (binding.review_id, binding.evidence_sha256) in self._history
                    and result.mapping is not None
                    and (result.mapping.review_id, result.mapping.evidence_sha256)
                    == (binding.review_id, binding.evidence_sha256)
                    and result.pinned_commit == LEXIFINA_PIN and result.source_act == binding.source_act
                    and result.source_article == binding.source_article and result.language == binding.identity.language
                    and result.numac is None
                    and result.verified is False and result.edition == "NOT_ESTABLISHED"
                    and result.research_only is True)


class ResearchLocatorDisplayPolicy:
    """Independent host-controlled authorization for an exact research link; never a source release."""

    def __init__(
        self, path: Path, sha: str, *, catalog_sha: str, locator_sha: str,
        catalog_policy_active: Callable[[], bool], locators: ResearchLocatorIndex, locator_path: Path,
        locator_fingerprint: tuple[int, int, int, int, int],
    ) -> None:
        v, before = _pinned_policy(path, sha)
        if (not _digest(catalog_sha) or not _digest(locator_sha) or not isinstance(v, dict)
                or set(v) != {"schema", "scope", "catalog_sha256", "locator_sha256",
                              "valid_from", "expires_on", "grants"}
                or v["schema"] != "caseproof-discovery-locator-display-policy-v1"
                or v["scope"] != "reviewed_locator_links_only" or v["catalog_sha256"] != catalog_sha
                or v["locator_sha256"] != locator_sha):
            raise ValueError("invalid research locator display policy")
        self._start, self._end = _day(v["valid_from"]), _day(v["expires_on"])
        if not self._start <= _today() <= self._end or (self._end - self._start).days > 366:
            raise ValueError("research locator display policy outside validity window")
        grants = v["grants"]
        if not isinstance(grants, list) or len(grants) > 4096:
            raise ValueError("invalid research locator grants")
        # A stale review receipt, misspelling or wildcard must not mount silently.
        manifest_keys = {(r.digest, link.role, link.url) for r in locators.records for link in r.links}
        allowed: set[tuple[str, str, str]] = set()
        for row in grants:
            if (not isinstance(row, dict) or set(row) != {"record_sha256", "role", "url", "review_id"}
                    or not _digest(row["record_sha256"]) or not isinstance(row["role"], str)
                    or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", row["role"])
                    or not isinstance(row["url"], str) or not 1 <= len(row["url"]) <= 2048
                    or not row["url"].startswith("https://")
                    or any(ord(char) <= 32 or ord(char) >= 127 for char in row["url"])
                    or not isinstance(row["review_id"], str) or not _REVIEW.fullmatch(row["review_id"])):
                raise ValueError("invalid research locator grant")
            key = row["record_sha256"], row["role"], row["url"]
            if key in allowed or key not in manifest_keys:
                raise ValueError("unbound or duplicate research locator grant")
            allowed.add(key)
        self._allowed = frozenset(allowed)
        self._policy = path, before
        self._locator = locator_path, locator_fingerprint
        self._catalog_policy_active = catalog_policy_active

    def may_display(self, record: ResearchLocatorRecord, link: ResearchLocatorLink) -> bool:
        # A request supplies neither the artifacts nor their pins. Revoke a
        # whole bundle by removing/replacing either policy or its manifest.
        try:
            return (self._start <= _today() <= self._end and self._catalog_policy_active()
                    and all(_fingerprint(p) == fp for p, fp in (self._policy, self._locator))
                    and link in record.links and (record.digest, link.role, link.url) in self._allowed)
        except (OSError, ValueError):
            return False


def legal_discovery_research_ports(env: Mapping[str, str]) -> dict[str, Any]:
    """Build only fully configured protected research ports; missing pairs fail closed."""
    known = {_PREFIX + k for k in _CATALOG + _HISTORY + _LOCATORS}
    if any(key.startswith(_PREFIX) and key not in known for key in env):
        raise ValueError("unrecognized discovery research configuration")
    selected = {k: env.get(_PREFIX + k, "") for k in _CATALOG + _HISTORY + _LOCATORS}
    if not any(selected.values()):
        return {}
    if not all(selected[k] for k in _CATALOG):
        raise ValueError("incomplete discovery catalog/display policy configuration")
    locator_selected = any(selected[k] for k in _LOCATORS)
    if locator_selected and not all(selected[k] for k in _LOCATORS):
        raise ValueError("incomplete discovery locator configuration")
    if locator_selected and any(not _digest(selected[k]) for k in ("RESEARCH_LOCATORS_SHA256", "LOCATOR_POLICY_SHA256")):
        raise ValueError("invalid discovery locator digest pin")
    history_selected = any(selected[k] for k in _HISTORY)
    if history_selected and not all(selected[k] for k in _HISTORY):
        raise ValueError("incomplete discovery history/mapping configuration")
    if any(not _digest(selected[k]) for k in ("CATALOG_SHA256", "DISPLAY_POLICY_SHA256")):
        raise ValueError("invalid discovery digest pin")
    if history_selected and any(not _digest(selected[k]) for k in ("HISTORY_SHA256", "MAPPING_SHA256")):
        raise ValueError("invalid discovery history digest pin")
    catalog = CatalogIndex(_path(selected["CATALOG_PATH"]), expected_sha256=selected["CATALOG_SHA256"])
    if catalog.resolve(CatalogQuery(language="fr", article="1", numac="0000000000")).reason == "index_unavailable":
        raise ValueError("discovery catalog unavailable")
    policy = DiscoveryDisplayPolicy(
        _path(selected["DISPLAY_POLICY_PATH"]), selected["DISPLAY_POLICY_SHA256"],
        catalog_sha=selected["CATALOG_SHA256"],
        history_sha=selected["HISTORY_SHA256"] if history_selected else None,
        mapping_sha=selected["MAPPING_SHA256"] if history_selected else None,
    )
    ports: dict[str, Any] = {
        "legal_discovery_catalog": catalog,
        "legal_discovery_catalog_may_display": policy.may_display_catalog,
    }
    if history_selected:
        history = ReviewedHistoricalResearch(
            mapping_path=_path(selected["MAPPING_PATH"]),
            expected_mapping_sha256=selected["MAPPING_SHA256"],
            catalog_sha256=selected["CATALOG_SHA256"],
            history_path=_path(selected["HISTORY_PATH"]),
            expected_history_sha256=selected["HISTORY_SHA256"],
        )
        ports.update(legal_discovery_history=history,
                     legal_discovery_history_may_display=policy.may_display_history)
    if locator_selected:
        locator_path = _path(selected["RESEARCH_LOCATORS_PATH"])
        locator_policy_path = _path(selected["LOCATOR_POLICY_PATH"])
        # Repository docs, test fixtures and application assets are not protected
        # operator inputs. Use independent read-only deployment mounts instead.
        project = Path(__file__).resolve().parents[2]
        if any(p.resolve().is_relative_to(project) for p in (locator_path, locator_policy_path)):
            raise ValueError("research locator artifacts require external protected storage")
        locator_sha = selected["RESEARCH_LOCATORS_SHA256"]
        before = _fingerprint(locator_path)
        locators = load_research_locators(locator_path, expected_sha256=locator_sha)
        if _fingerprint(locator_path) != before or locators.catalog_sha256 != selected["CATALOG_SHA256"]:
            raise ValueError("research locator artifact mismatch")
        locator_policy = ResearchLocatorDisplayPolicy(
            locator_policy_path, selected["LOCATOR_POLICY_SHA256"],
            catalog_sha=selected["CATALOG_SHA256"], locator_sha=locator_sha,
            catalog_policy_active=policy.is_active, locators=locators, locator_path=locator_path, locator_fingerprint=before,
        )
        ports.update(legal_discovery_locators=locators, legal_discovery_locator_may_display=locator_policy.may_display)
    return ports
