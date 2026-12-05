"""Synthetic FR/NL tests. No filenames or PDF content are used to bind exhibits."""
from __future__ import annotations

from typing import Any

from application.litigation.exhibit_reconciliation import MAX_ROWS, build_exhibit_reconciliation
from domains.disputes.reference_detection import detect_exhibit_references


def _entry(label: str, number: str, version: str | None) -> dict[str, Any]:
    return {"label": label, "number": number, "source_version_id": version}


def test_three_way_reconciliation_keeps_different_gaps_distinct() -> None:
    refs = detect_exhibit_references(
        "Pièce 1 et pièce 1. Stuk 2. Pièce 03. Pièce 4. Stuk 99.", region="word/document.xml",
    )
    result = build_exhibit_reconciliation(
        refs,
        inventory_identities={("stuk", n) for n in ("1", "2", "7", "8")} |
        {("piece", n) for n in ("1", "3", "5", "6")},
        inventory_readable=True,
        main_body_scanned=True,
        confirmed_entries=[
            _entry("piece", "1", "cited"), _entry("stuk", "2", "also-cited"),
            _entry("piece", "3", "uncited"), _entry("piece", "5", None),
            _entry("piece", "6", "missing"), _entry("stuk", "7", "old"), _entry("stuk", "7", "extra"),
        ],
        sources=[{"role": "exhibit", "version_id": v}
                 for v in ("cited", "also-cited", "uncited", "extra", "unlabelled")]
        + [{"role": "draft", "version_id": "missing"}],
    )
    assert result["detected_labels"] == 5
    assert result["detected_inventory_entries"] == 8
    assert result["uploaded_exhibits"] == 5
    assert result["rows"] == [
        {"kind": "notation_differs", "label": "piece", "number": "03",
         "listed_label": "piece", "listed_number": "3"},
        {"kind": "cited_not_listed", "label": "piece", "number": "4"},
        {"kind": "cited_not_listed", "label": "stuk", "number": "99"},
        {"kind": "listed_without_confirmed_upload", "label": "piece", "number": "5"},
        {"kind": "listed_upload_missing", "label": "piece", "number": "6"},
        {"kind": "listed_without_confirmed_upload", "label": "stuk", "number": "1"},
        {"kind": "binding_ambiguous", "label": "stuk", "number": "7"},
        {"kind": "listed_without_confirmed_upload", "label": "stuk", "number": "8"},
        {"kind": "upload_not_detected_in_pleading", "source_version_id": "uncited"},
        {"kind": "upload_without_confirmed_label", "source_version_id": "unlabelled"},
    ]


def test_unconfirmed_or_unreadable_inputs_never_infer_missing_uploads() -> None:
    refs = detect_exhibit_references("Stuk 2; Pièce 9", region="word/document.xml")
    for readable in (True, False):
        result = build_exhibit_reconciliation(
            refs, inventory_identities={("piece", "2")}, inventory_readable=readable,
            main_body_scanned=True, confirmed_entries=None,
            sources=[{"role": "exhibit", "version_id": "anything"}],
        )
        assert not result["bindings_available"]
        kinds = [row["kind"] for row in result["rows"]]
        assert kinds == (["cited_not_listed", "label_differs"] if readable else [])
        assert result["detected_inventory_entries"] == (1 if readable else None)


def test_repeated_references_count_once_and_truncation_is_visible() -> None:
    text = " ".join(f"Pièce {n}. Pièce {n}." for n in range(1, MAX_ROWS + 4))
    result = build_exhibit_reconciliation(
        detect_exhibit_references(text, region="word/document.xml"),
        inventory_identities=(), inventory_readable=True, main_body_scanned=True,
        confirmed_entries=None, sources=[],
    )
    assert result["detected_labels"] == MAX_ROWS + 3
    assert len(result["rows"]) == MAX_ROWS
    assert result["omitted_rows"] == 3


def test_unscanned_main_body_does_not_report_uploads_as_not_detected() -> None:
    result = build_exhibit_reconciliation(
        (), inventory_identities={("stuk", "2")}, inventory_readable=True, main_body_scanned=False,
        confirmed_entries=[_entry("stuk", "2", "bound")],
        sources=[{"role": "exhibit", "version_id": "bound"}],
    )
    assert result["rows"] == [] and result["main_body_scanned"] is False
