"""WCAG 2.2 AA contrast audit for CaseProof design tokens.

Usage:
    python scripts/contrast_audit.py frontend/src/app/contrast-pairs.v1.json

Exits non-zero if any declared pair fails its threshold:
    text  >= 4.5:1
    large >= 3.0:1
    ui    >= 3.0:1 (WCAG 1.4.11 non-text contrast)
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

THRESHOLDS = {"text": 4.5, "large": 3.0, "ui": 3.0}


def _linearize(channel: int) -> float:
    norm = channel / 255.0
    if norm <= 0.04045:
        return norm / 12.92
    return float(((norm + 0.055) / 1.055) ** 2.4)


def relative_luminance(hex_color: str) -> float:
    cleaned = hex_color.lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"Expected 3- or 6-digit hex color, got: {hex_color!r}")
    red, green, blue = (int(cleaned[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _linearize(red) + 0.7152 * _linearize(green) + 0.0722 * _linearize(blue)


def contrast_ratio(fg: str, bg: str) -> float:
    lum_a = relative_luminance(fg)
    lum_b = relative_luminance(bg)
    if lum_a < lum_b:
        lum_a, lum_b = lum_b, lum_a
    return (lum_a + 0.05) / (lum_b + 0.05)


def palette_tokens(css: str) -> dict[str, str]:
    # The canonical root stores opaque color values. Reject duplicate root
    # declarations instead of silently choosing a second visual system.
    result: dict[str, str] = {}
    for root in re.findall(r":root\s*\{([^}]+)\}", css):
        for name, value in re.findall(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);", root):
            if not (value.strip().startswith("#") or value.strip().startswith("var(")):
                continue
            if name in result:
                raise ValueError(f"Duplicate root token {name}")
            result[name] = value.strip()
    return result


def resolve_color(token: str, tokens: dict[str, str]) -> str:
    visited: set[str] = set()
    while token.startswith("--"):
        if token in visited or token not in tokens:
            raise ValueError(f"Missing or cyclic palette token {token}")
        visited.add(token)
        token = tokens[token]
        alias = re.fullmatch(r"var\((--[a-zA-Z0-9_-]+)\)", token)
        if alias:
            token = alias.group(1)
    if not re.fullmatch(r"#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?", token):
        raise ValueError(f"Palette check requires an opaque color: {token}")
    return token


def audit_pairs(pairs: list[dict[str, str]], tokens: dict[str, str]) -> int:
    failures = 0
    for pair in pairs:
        kind = pair["kind"]
        if kind not in THRESHOLDS:
            raise ValueError(f"Unknown pair kind {kind!r} for {pair['name']!r}")
        if not pair["fg"].startswith("--") or not pair["bg"].startswith("--"):
            raise ValueError(f"Contrast pairs must reference CSS tokens: {pair['name']}")
        fg = resolve_color(pair["fg"], tokens)
        bg = resolve_color(pair["bg"], tokens)
        ratio = contrast_ratio(fg, bg)
        ok = ratio >= THRESHOLDS[kind]
        if not ok:
            failures += 1
        status = "PASS" if ok else "FAIL"
        print(
            f"{status}  {ratio:5.2f}  {kind:5s}  {pair['name']}  {pair['fg']} ({fg}) on {pair['bg']} ({bg})"
        )
    return failures


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Usage: python scripts/contrast_audit.py <pairs.json>", file=sys.stderr)
        return 2
    pairs_path = Path(argv[1])
    pairs = json.loads(pairs_path.read_text(encoding="utf-8"))
    if not isinstance(pairs, list) or not pairs:
        print("Contrast pairs file must be a non-empty JSON array", file=sys.stderr)
        return 2
    tokens = palette_tokens(pairs_path.with_name("theme.css").read_text(encoding="utf-8"))
    failures = audit_pairs(pairs, tokens)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
