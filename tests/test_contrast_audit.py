"""The palette gate must fail if real CSS regresses, not only if JSON changes."""

import json
from pathlib import Path

import pytest

from scripts.contrast_audit import audit_pairs, palette_tokens

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "frontend/src/app/theme.css"
PAIRS = ROOT / "frontend/src/app/contrast-pairs.v1.json"


def test_css_color_drift_fails_actual_palette_gate() -> None:
    css = CSS.read_text(encoding="utf-8")
    pairs = json.loads(PAIRS.read_text(encoding="utf-8"))
    assert audit_pairs(pairs, palette_tokens(css)) == 0
    # Prior boundary passed a narrow white/paper test but failed on the
    # elevated, active and hover surfaces actually used by CaseProof.
    old = css.replace("--control-line: #737982", "--control-line: #8a8f96")
    assert old != css
    assert audit_pairs(pairs, palette_tokens(old)) > 0


def test_literal_json_pair_cannot_bypass_css_drift() -> None:
    with pytest.raises(ValueError, match="must reference CSS tokens"):
        audit_pairs(
            [{"name": "bypass", "fg": "#000000", "bg": "#ffffff", "kind": "ui"}],
            {},
        )


def test_duplicate_palette_token_denied() -> None:
    with pytest.raises(ValueError, match="Duplicate root token"):
        palette_tokens(":root { --ink: #000000; } :root { --ink: #ffffff; }")
