"""Explicit signed-app research composition, independent of corpus authority."""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from application.litigation.legal_discovery import LAWCODEX_COMMIT, LAWCODEX_SOURCE
from application.litigation.legal_discovery_catalog import CatalogDocument, CatalogIndex, CatalogQuery
from application.litigation.legal_discovery_history import HistoricalResearchResult, ReviewedHistoricalBinding
from infrastructure.legal_sources.discovery_lexifina import LEXIFINA_PIN
from infrastructure.legal_sources.reviewed_discovery_history import ReviewedHistoricalResearch

_PREFIX = "CASEPROOF_LEGAL_DISCOVERY_"
_CATALOG = ("CATALOG_PATH", "CATALOG_SHA256", "DISPLAY_POLICY_PATH", "DISPLAY_POLICY_SHA256")
_HISTORY = ("HISTORY_PATH", "HISTORY_SHA256", "MAPPING_PATH", "MAPPING_SHA256")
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


class DiscoveryDisplayPolicy:
    """Independent, pinned record-specific authorization to show metadata."""

    def __init__(
        self, path: Path, sha: str, *, catalog_sha: str,
        history_sha: str | None, mapping_sha: str | None,
    ) -> None:
        if not _digest(sha) or not _digest(catalog_sha):
            raise ValueError("discovery display policy pin required")
        try:
            before = _fingerprint(path)
            with path.open("rb") as f:
                info = os.fstat(f.fileno())
                if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != before:
                    raise ValueError("discovery display policy changed while opening")
                data = f.read(_MAX_POLICY_BYTES + 1)
            if _fingerprint(path) != before:
                raise ValueError("discovery display policy changed while reading")
            if len(data) > _MAX_POLICY_BYTES or hashlib.sha256(data).hexdigest() != sha:
                raise ValueError("invalid discovery display policy pin")
            v = json.loads(data, object_pairs_hook=_pairs)
        except (OSError, UnicodeError, RecursionError, TypeError, ValueError):
            raise ValueError("discovery display policy unavailable") from None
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

    def _active(self) -> bool:
        try:
            return _today() <= self._expires and _fingerprint(self._path) == self._fingerprint
        except (OSError, ValueError):
            return False

    def may_display_catalog(self, record: CatalogDocument) -> bool:
        return bool(self._active() and not record.synthetic
                    and record.source == LAWCODEX_SOURCE and record.commit == LAWCODEX_COMMIT
                    and (record.numac, record.language, record.blob_sha256) in self._records)

    def may_display_history(self, binding: ReviewedHistoricalBinding, result: HistoricalResearchResult) -> bool:
        return bool(self._active()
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


def legal_discovery_research_ports(env: Mapping[str, str]) -> dict[str, Any]:
    """Build only fully configured protected research ports; missing pairs fail closed."""
    known = {_PREFIX + k for k in _CATALOG + _HISTORY}
    if any(key.startswith(_PREFIX) and key not in known for key in env):
        raise ValueError("unrecognized discovery research configuration")
    selected = {k: env.get(_PREFIX + k, "") for k in _CATALOG + _HISTORY}
    if not any(selected.values()):
        return {}
    if not all(selected[k] for k in _CATALOG):
        raise ValueError("incomplete discovery catalog/display policy configuration")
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
    return ports
