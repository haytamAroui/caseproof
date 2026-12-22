"""Versioned conservative development envelope; NOT a pilot capacity approval.

Supports 1-50 PDF exhibits (3-52 sources total: draft, inventory and exhibits)
up to 300 pages per PDF, 1,000 total dossier pages, 50 MiB per file and
500 MB combined intake. Do not infer signed full-journey pilot approval from
development bounds alone.
"""

from __future__ import annotations

from typing import Final

MIN_EXHIBITS: Final[int] = 1
MAX_EXHIBITS: Final[int] = 50
MIN_SOURCE_COUNT: Final[int] = 3
MAX_SOURCE_COUNT: Final[int] = 52
MAX_SOURCE_BYTES: Final[int] = 52_428_800
MAX_INTAKE_BYTES: Final[int] = 500_000_000
MAX_INVENTORY_BYTES: Final[int] = 1_048_576
MAX_PDF_PAGES: Final[int] = 300
MAX_TOTAL_DOSSIER_PAGES: Final[int] = 1_000
MAX_INVENTORY_IDENTITIES: Final[int] = 512
MAX_BASE64_CHARS: Final[int] = 4 * ((MAX_SOURCE_BYTES + 2) // 3)
VISUAL_BATCH_SIZE: Final[int] = 16
MAX_VISUAL_WORKERS: Final[int] = 4
MAX_SNAPSHOT_VISUAL_CROP_BYTES: Final[int] = 4_500_000

CAPACITY_POLICY: Final[dict[str, int | str]] = {
    "schema": "caseproof-capacity-envelope-v2",
    "approval": "development_only_not_pilot_approved",
    "min_exhibits": MIN_EXHIBITS,
    "max_exhibits": MAX_EXHIBITS,
    "min_source_count": MIN_SOURCE_COUNT,
    "max_source_count": MAX_SOURCE_COUNT,
    "max_source_bytes": MAX_SOURCE_BYTES,
    "max_intake_bytes": MAX_INTAKE_BYTES,
    "max_inventory_bytes": MAX_INVENTORY_BYTES,
    "max_inventory_identities": MAX_INVENTORY_IDENTITIES,
    "max_pdf_pages_per_source": MAX_PDF_PAGES,
    "max_total_dossier_pages": MAX_TOTAL_DOSSIER_PAGES,
    "max_ocr_original_bytes": MAX_SOURCE_BYTES,
    "max_ocr_words_per_page": 20_000,
    "max_ocr_tsv_bytes": 1_048_576,
    "max_visual_original_bytes": MAX_SOURCE_BYTES,
    "max_visual_pages_per_snapshot": MAX_TOTAL_DOSSIER_PAGES,
    "visual_batch_size": VISUAL_BATCH_SIZE,
    "max_visual_workers": MAX_VISUAL_WORKERS,
    "max_snapshot_visual_crop_bytes": MAX_SNAPSHOT_VISUAL_CROP_BYTES,
    "max_visual_regions_per_page": 96,
    "max_visual_crop_bytes": 200_000,
    "max_export_json_bytes": 2_000_000,
    "max_export_markdown_bytes": 2_000_000,
    "max_export_docx_bytes": 5_242_880,
}


def refusal_reason(
    *,
    source_count: int,
    byte_lengths: list[int],
    inventory_bytes: int,
    pdf_page_counts: list[int],
) -> str | None:
    """Typed refusal independent of file content; never grants authorization."""
    if (
        type(source_count) is not int
        or not MIN_SOURCE_COUNT <= source_count <= MAX_SOURCE_COUNT
        or len(byte_lengths) != source_count
    ):
        return "CAPACITY_SOURCE_COUNT"
    if any(type(n) is not int or n < 1 or n > MAX_SOURCE_BYTES for n in byte_lengths):
        return "CAPACITY_SOURCE_BYTES"
    if sum(byte_lengths) > MAX_INTAKE_BYTES:
        return "CAPACITY_INTAKE_BYTES"
    if type(inventory_bytes) is not int or not 0 < inventory_bytes <= MAX_INVENTORY_BYTES:
        return "CAPACITY_INVENTORY_BYTES"
    if any(type(p) is not int or not 1 <= p <= MAX_PDF_PAGES for p in pdf_page_counts):
        return "CAPACITY_PDF_PAGES"
    if sum(pdf_page_counts) > MAX_TOTAL_DOSSIER_PAGES:
        return "CAPACITY_TOTAL_DOSSIER_PAGES"
    return None
