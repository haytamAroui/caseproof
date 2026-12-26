"""Load a digest-pinned, closed, bounded locator manifest from operator storage.

This is not a grant. No remote fetch, legal text, CMS signature, legal
edition, or outcome is produced. Caller owns the independent display policy.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Any

from application.litigation.legal_discovery_locators import (
    ResearchLocatorIndex,
    ResearchLocatorLink,
    ResearchLocatorRecord,
    ResearchScope,
    ResearchSelector,
)

_MAX_BYTES = 2 * 1024 * 1024


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("ambiguous metadata")
    return obj


def _signature(info: os.stat_result) -> tuple[int, int, int, int, int]:
    if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= _MAX_BYTES:
        raise ValueError("invalid locator file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def load_research_locators(path: Path, *, expected_sha256: str) -> ResearchLocatorIndex:
    """Open one installed local file, rejecting changed, extra or duplicate data."""
    try:
        if not re.fullmatch("[0-9a-f]{64}", expected_sha256):
            raise ValueError("pin required")
        before = _signature(path.lstat())
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if _signature(os.fstat(stream.fileno())) != before:
                raise ValueError("artifact replaced")
            data = stream.read(_MAX_BYTES + 1)
            if _signature(os.fstat(stream.fileno())) != before or _signature(path.lstat()) != before:
                raise ValueError("artifact changed")
        if len(data) != before[2] or hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ValueError("invalid digest")
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs)
        if (type(obj) is not dict or set(obj) != {"schema", "catalog_sha256", "records"}
                or obj["schema"] != "caseproof-research-locators-v1" or type(obj["records"]) is not list
                or not 1 <= len(obj["records"]) <= 500):
            raise ValueError("invalid manifest")
        records = []
        for row in obj["records"]:
            if (type(row) is not dict or type(row.get("links")) is not list or not 1 <= len(row["links"]) <= 2):
                raise ValueError("invalid record")
            records.append(ResearchLocatorRecord(**{
                **row, "selector": ResearchSelector(**row["selector"]), "scope": ResearchScope(**row["scope"]),
                "links": tuple(ResearchLocatorLink(**link) for link in row["links"]),
            }))
        return ResearchLocatorIndex(obj["catalog_sha256"], tuple(records))
    except (OSError, KeyError, ValueError, UnicodeError, RecursionError, TypeError):
        raise ValueError("research locator manifest unavailable or invalid") from None
