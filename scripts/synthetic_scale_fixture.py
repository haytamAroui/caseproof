"""Owned, bounded FR/NL scale fixtures. No credentials, uploaded files or network."""

from __future__ import annotations

import io
from dataclasses import replace
from typing import Any

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from tests.fixtures.dossier_journey import dossier_bundle
from tests.fixtures.factory import SyntheticSource
from tests.fixtures.luna_languages import FixtureLanguage, fixture_language

# The maximum admitted envelope is separate from the representative 300-page case.
SIZES = {"representative": (10, 30), "limit": (50, 20)}


def make_bundle(language: str, scale: str) -> tuple[FixtureLanguage, list[SyntheticSource]]:
    shape = SIZES[scale]
    count, pages = shape
    original = fixture_language(language)
    label, intro, title = (("Pièce", "Voir", "Bordereau fictif") if language == "fr"
                           else ("Stuk", "Zie", "Fictief overzicht"))
    # IDs 3/4/9 are planted negative controls. Never overwrite them.
    numbers = [1, 2, *range(11, 11 + count - 2)]
    paragraphs = tuple(f"{intro} {label} {n}, PDF p. {pages}." for n in numbers)
    fixture = replace(original, paragraphs=original.paragraphs + paragraphs,
                      inventory=original.inventory + "".join(f"{label} {n} - {title} {n}\n" for n in numbers[2:]))
    base = dossier_bundle(fixture=fixture)
    bundle = list(base[:2])
    for i, n in enumerate(numbers):
        stream = io.BytesIO()
        pdf = Canvas(stream, pagesize=(595, 842), invariant=1)
        for p in range(2 if i < 2 else 1, pages + 1):
            pdf.drawString(60, 760, f"{title} - {language.upper()} - {n}/{p}")
            pdf.showPage()
        pdf.save()
        writer = PdfWriter()
        if i < 2:
            writer.add_page(PdfReader(io.BytesIO(base[i + 2].content)).pages[0])
        writer.append(PdfReader(io.BytesIO(stream.getvalue())))
        out = io.BytesIO()
        writer.write(out)
        bundle.append(SyntheticSource(f"{language}-{n}.pdf", "exhibit", "application/pdf", out.getvalue()))
    return fixture, bundle


def complete_bindings(body: dict[str, Any], rows: list[dict], fixture: FixtureLanguage) -> dict[str, Any]:
    for i, row in enumerate(rows[4:], 11):
        body["entries"].append({"label": fixture.inventory_label, "number": str(i),
                                "source_version_id": row["version_id"], "pages": []})
    return body


def check_scale_report(report: dict, rows: list[dict], scale: str) -> None:
    count, pages = SIZES[scale]
    mapped = {(r.get("version_id"), r.get("pdf_page")) for r in report["findings"]
              if r.get("technical_check") == "checked"}
    sources = {s["version_id"]: s["page_count"] for s in report["sources"] if s["role"] == "exhibit"}
    expected = {r["version_id"]: pages for r in rows[2:]}
    progress = report["coverage"]["processing_progress"]
    if (len(expected) != count or sources != expected or progress["total_dossier_pages"] != count * pages
            or not all((s, pages) in mapped for s in expected)
            or progress["coverage_complete"] or report["coverage"]["fully_checked"]):
        raise RuntimeError("DEV_SCALE_SOURCE_PAGE_OR_COVERAGE_SCOPE_MISMATCH")
