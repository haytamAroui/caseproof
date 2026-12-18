"""A plain-text bordereau is a proposal. Nothing is confirmed without the reviewer."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from application.litigation.exhibit_coverage import load_exhibit_set
from application.litigation.text_bordereau import (
    NOTE_NO_CANDIDATE,
    NOTE_SEVERAL,
    confirmations_needed,
    confirmed_bordereau_toml,
    parse_text_bordereau,
)

FR = "Pièce 1 : décompte / afrekening\nPièce 2 : scan\n"
NL = "Stuk 1 : décompte / afrekening\nStuk 2 : scan\n"


def test_reads_both_language_forms_without_binding_a_file():
    for text in (FR, NL):
        bordereau = parse_text_bordereau(text, ["Piece-01.pdf", "Piece-02.pdf"])
        assert [p.number for p in bordereau.pieces] == ["1", "2"]
        assert bordereau.pieces[0].label == "décompte / afrekening"
        assert bordereau.pieces[0].candidates == ("Piece-01.pdf",)
        assert not bordereau.unresolved


def test_zero_padded_candidate_is_only_a_hint_and_ambiguity_is_reported():
    bordereau = parse_text_bordereau("Pièce 1 : décompte\n", ["Piece-01.pdf", "Piece-1-bis.pdf"])
    assert bordereau.pieces[0].note == NOTE_SEVERAL
    assert len(bordereau.pieces[0].candidates) == 2
    assert parse_text_bordereau("Pièce 9 : autre\n", ["Piece-01.pdf"]).pieces[0].note == NOTE_NO_CANDIDATE


def test_unparsed_line_is_unresolved_and_blocks_confirmation():
    bordereau = parse_text_bordereau("Pièce 1 : décompte\nvoir aussi le dossier\n", ["Piece-01.pdf"])
    assert bordereau.unresolved == ("voir aussi le dossier",)
    with pytest.raises(ValueError, match="unresolved"):
        confirmed_bordereau_toml(bordereau, {"1": "Piece-01.pdf"}, language="fr")


def test_nothing_is_written_without_every_confirmation():
    bordereau = parse_text_bordereau(FR, ["Piece-01.pdf", "Piece-02.pdf"])
    assert confirmations_needed(bordereau, {}) == ("1", "2")
    assert confirmations_needed(bordereau, {"1": "Piece-01.pdf"}) == ("2",)
    with pytest.raises(ValueError, match="unconfirmed"):
        confirmed_bordereau_toml(bordereau, {"1": "Piece-01.pdf"}, language="fr")


def test_confirmed_inventory_round_trips_through_the_exhibit_loader(tmp_path: Path):
    for name in ("Piece-01.pdf", "Piece-02.pdf"):
        (tmp_path / name).write_bytes(b"%PDF-1.4\n% test\n")
    bordereau = parse_text_bordereau(FR, ["Piece-01.pdf", "Piece-02.pdf"])
    body = confirmed_bordereau_toml(
        bordereau, {"1": "Piece-01.pdf", "2": "Piece-02.pdf"}, language="fr",
        files=["Piece-01.pdf", "Piece-02.pdf"],
    )
    (tmp_path / "bordereau.toml").write_text(body, encoding="utf-8")
    loaded = load_exhibit_set(tmp_path)
    assert [p["number"] for p in loaded["pieces"]] == ["1", "2"]
    assert loaded["pieces"][0]["sha256"] == hashlib.sha256((tmp_path / "Piece-01.pdf").read_bytes()).hexdigest()


def test_a_confirmed_file_outside_the_supplied_set_is_refused():
    bordereau = parse_text_bordereau("Pièce 1 : décompte\n", ["Piece-01.pdf"])
    with pytest.raises(ValueError, match="not among the supplied files"):
        confirmed_bordereau_toml(bordereau, {"1": "other.pdf"}, language="fr", files=["Piece-01.pdf"])
