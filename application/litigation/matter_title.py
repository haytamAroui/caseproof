"""Canonical validation for the new matter title (Unicode scalar values).

Trim the explicit set of Unicode space separators, retaining internal spaces.
Reject line breaks, control ranges and common invisible directional controls.
Keep the SQL and frontend character sets identical; do not strip invalid input.
"""
from __future__ import annotations

import re

TRIM_SPACES = " \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000"
FORBIDDEN_TITLE = re.compile(r"[\x00-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ud800-\udfff]")


def normalize_matter_title(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or FORBIDDEN_TITLE.search(value):
        raise ValueError("invalid matter title")
    normalized = value.strip(TRIM_SPACES)
    if not normalized:
        raise ValueError("invalid matter title")
    return normalized


def require_canonical_matter_title(value: str) -> str:
    if normalize_matter_title(value) != value:
        raise ValueError("noncanonical matter title")
    return value
