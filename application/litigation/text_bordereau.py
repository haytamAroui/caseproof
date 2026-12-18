"""Propose an inventory from a plain-text bordereau. Never confirm it.

A firm hands over a list ("Pièce 1 : décompte / afrekening"), not a machine manifest.
Reading that list is a proposal, not a confirmation: this module never binds a file to
a piece on its own, never normalizes a number ("03" stays "03"), never guesses a label,
and never claims the list is complete. Only the reviewer's explicit choice turns a
proposal into the bordereau.toml the checker consumes.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

_LINE = re.compile(
    r"(?i)^\s*(?:pi[èe]ces?|stuk(?:ken)?)\s+"
    r"(?P<number>\d{1,4}(?:\s?(?:bis|ter))?)\s*[:\-\u2013]\s*(?P<label>\S.*?)\s*$"
)
_BORDEREAU_FORMAT = "caseproof-bordereau-v1"

NOTE_NONE = ""
NOTE_NO_CANDIDATE = "no_candidate_file"
NOTE_SEVERAL = "several_candidate_files"


@dataclass(frozen=True, slots=True)
class ProposedPiece:
    number: str
    label: str
    line_number: int
    candidates: tuple[str, ...]
    note: str


@dataclass(frozen=True, slots=True)
class TextBordereau:
    source_sha256: str
    pieces: tuple[ProposedPiece, ...]
    unresolved: tuple[str, ...]


def _candidates(number: str, files: Sequence[str]) -> tuple[str, ...]:
    """Files whose name carries the piece number, plain or zero-padded.

    A proposal only: the padded form ("Piece-01") is a hint for the reviewer, never a
    binding, and an ambiguous hint is reported as such instead of picked.
    """
    digits = number.split()[0]
    forms = {digits, digits.zfill(2), digits.zfill(3)}
    found = []
    for name in files:
        stem = name.rsplit("/", 1)[-1]
        for form in forms:
            if re.search(rf"(?<!\d){re.escape(form)}(?!\d)", stem):
                found.append(name)
                break
    return tuple(sorted(set(found)))


def parse_text_bordereau(text: str, files: Sequence[str] = ()) -> TextBordereau:
    """Read the reviewer's list into proposals. Nothing here is confirmed."""
    pieces: list[ProposedPiece] = []
    unresolved: list[str] = []
    seen: set[str] = set()
    for index, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        match = _LINE.match(line)
        if match is None:
            unresolved.append(line)
            continue
        number = match.group("number").strip()
        if number in seen:
            unresolved.append(line)
            continue
        seen.add(number)
        candidates = _candidates(number, files)
        note = NOTE_NONE
        if not candidates:
            note = NOTE_NO_CANDIDATE
        elif len(candidates) > 1:
            note = NOTE_SEVERAL
        pieces.append(ProposedPiece(number, match.group("label").strip(), index, candidates, note))
    return TextBordereau(hashlib.sha256(text.encode("utf-8")).hexdigest(), tuple(pieces), tuple(unresolved))


def confirmations_needed(bordereau: TextBordereau, choices: Mapping[str, str]) -> tuple[str, ...]:
    """Every piece must be chosen explicitly, including the ambiguous ones."""
    return tuple(piece.number for piece in bordereau.pieces if piece.number not in choices)


def confirmed_bordereau_toml(
    bordereau: TextBordereau,
    choices: Mapping[str, str],
    *,
    language: str,
    files: Sequence[str] = (),
) -> str:
    """Render the confirmed inventory. Refuses an incomplete confirmation."""
    missing = confirmations_needed(bordereau, choices)
    if missing:
        raise ValueError("unconfirmed pieces: " + ", ".join(missing))
    if bordereau.unresolved:
        raise ValueError("unresolved bordereau lines: " + " | ".join(bordereau.unresolved))
    allowed = set(files)
    lines = [f'format = "{_BORDEREAU_FORMAT}"', ""]
    for piece in bordereau.pieces:
        name = choices[piece.number]
        if allowed and name not in allowed:
            raise ValueError(f"confirmed file is not among the supplied files: {name}")
        lines += [
            "[[piece]]",
            f'number = "{piece.number}"',
            f'label = "{piece.label}"',
            f'file = "{name}"',
            f'language = "{language}"',
            "",
        ]
    return "\n".join(lines)
