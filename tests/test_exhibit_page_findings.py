"""The location check must never turn a wrong page into a pass."""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from application.litigation import exhibit_page_findings as module
from application.litigation.exhibit_page_location import R_OTHER_PAGE

QUOTE = "Total dû : 1.200,00 EUR."
REGION = f'Pièce 1, PDF p. 1 : « {QUOTE} »'


@dataclass
class _Reference:
    label: str
    number: str
    raw: str
    start: int
    end: int
    region: str = "word/document.xml"


@pytest.fixture()
def pages(monkeypatch):
    def _pages(raw: bytes):
        if raw == b"two-pages":
            return ("Commande\n", f"Total dû : 1.200,00 EUR.\n")
        if raw == b"empty-scan":
            return ("",)
        return ("",)
    monkeypatch.setattr(module, "pdf_page_texts", _pages)


def _reference(raw: str) -> _Reference:
    end = REGION.index(raw) + len(raw)
    return _Reference("Pièce", "1", raw, 0, end)


def test_a_quotation_on_another_page_is_never_a_pass(pages):
    findings = module.page_findings(
        references=[_reference("Pièce 1, PDF p. 1")],
        region_text=REGION,
        exhibit_sources={("piece", "1"): b"two-pages"},
    )
    assert findings == [{
        "reference": "Pièce 1",
        "cited_page": 1,
        "actual_page": 2,
        "reason": R_OTHER_PAGE,
        "location_only": True,
        "is_pass": False,
    }]


def test_the_cited_page_passes_location_only(pages):
    region = f'Pièce 1, PDF p. 2 : « {QUOTE} »'
    reference = _Reference("Pièce", "1", "Pièce 1, PDF p. 2", 0, len(region) - len(QUOTE) - 4)
    findings = module.page_findings(
        references=[reference], region_text=region,
        exhibit_sources={("piece", "1"): b"two-pages"},
    )
    assert findings[0]["is_pass"] is True
    assert findings[0]["location_only"] is True


def test_an_unreadable_exhibit_is_not_a_pass(pages):
    findings = module.page_findings(
        references=[_reference("Pièce 1, PDF p. 1")],
        region_text=REGION,
        exhibit_sources={("piece", "1"): b"empty-scan"},
    )
    assert findings[0]["is_pass"] is False
    assert findings[0]["actual_page"] is None


def test_no_explicit_page_means_no_finding(pages):
    assert module.page_findings(
        references=[_reference("Pièce 1")],
        region_text=REGION,
        exhibit_sources={("piece", "1"): b"two-pages"},
    ) == []


def test_a_missing_exhibit_means_no_finding(pages):
    assert module.page_findings(
        references=[_reference("Pièce 1, PDF p. 1")],
        region_text=REGION,
        exhibit_sources={},
    ) == []


def test_an_exhibit_with_no_text_at_all_is_unreadable_not_not_found():
    from application.litigation.exhibit_page_location import (
        R_NOT_FOUND,
        R_UNREADABLE,
        cited_page_result,
    )

    assert cited_page_result(1, QUOTE, ("",))["reason"] == R_UNREADABLE
    assert cited_page_result(1, QUOTE, ("", "  \n "))["reason"] == R_UNREADABLE
    # A page with text that simply lacks the quotation stays "not found".
    assert cited_page_result(1, QUOTE, ("Commande\n",))["reason"] == R_NOT_FOUND
