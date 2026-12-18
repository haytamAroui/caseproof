#!/usr/bin/env python3
"""Build the page-pane fixture: a synthetic PDF, its page raster, and its geometry.

The PDF is committed (it is a few kilobytes and it is the authentic page this
fixture is about). The raster is not committed: it is regenerated here, so the
repository does not carry a multi-megabyte raw buffer.

Requires poppler (`pdftoppm`, `pdftotext`, `pdfinfo`) and ffmpeg, both present on
the build box. Run from the repository root:

    python3 desktop/fixtures/page/build_page.py
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PDF = HERE / "page.pdf"
PNG = HERE / "page.png"
RGBA = HERE / "page.rgba"
GEOMETRY = HERE / "geometry.json"
HTML = HERE / "page.html"

DPI = 96
# The quote whose anchor this fixture proves: the words of Article 3.
QUOTE = "Le loyer annuel est fixé à 42.000 euros, payable mensuellement à terme échu."


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def main() -> None:
    info = run("pdfinfo", str(PDF))
    size = re.search(r"Page size:\s+([0-9.]+) x ([0-9.]+) pts", info)
    if not size:
        raise SystemExit("page size not found in pdfinfo output")
    page_width, page_height = float(size.group(1)), float(size.group(2))

    run("pdftoppm", "-r", str(DPI), "-png", "-singlefile", str(PDF), str(PNG.with_suffix("")))
    png_header = PNG.read_bytes()[:33]
    image_width = int.from_bytes(png_header[16:20], "big")
    image_height = int.from_bytes(png_header[20:24], "big")

    run("ffmpeg", "-loglevel", "error", "-y", "-i", str(PNG), "-f", "rawvideo",
        "-pix_fmt", "rgba", str(RGBA))

    # Word boxes in PDF points, top-left origin.
    run("pdftotext", "-bbox", str(PDF), str(HTML))
    words = re.findall(
        r'<word xMin="([0-9.]+)" yMin="([0-9.]+)" xMax="([0-9.]+)" yMax="([0-9.]+)">([^<]*)</word>',
        HTML.read_text(),
    )
    wanted = [token.replace("'", "&#39;").replace("&apos;", "&#39;") for token in QUOTE.split()]
    matched = None
    for index in range(len(words) - len(wanted) + 1):
        window = [words[index + offset][4] for offset in range(len(wanted))]
        if [token.replace("&#39;", "'") for token in window] == [token.replace("&#39;", "'") for token in wanted]:
            matched = words[index:index + len(wanted)]
            break
    if matched is None:
        raise SystemExit("quote not found in the page's word boxes")

    # One box per rendered line, so a wrapped quote is covered by its own boxes
    # instead of one box stretched across the wrap.
    lines: dict[float, list[tuple[str, str, str, str]]] = {}
    for word in matched:
        key = round(float(word[1]), 1)
        lines.setdefault(key, []).append(word)
    boxes = []
    for key in sorted(lines):
        line = lines[key]
        boxes.append({
            "x_min": min(float(w[0]) for w in line),
            "y_min": min(float(w[1]) for w in line),
            "x_max": max(float(w[2]) for w in line),
            "y_max": max(float(w[3]) for w in line),
            "words": len(line),
        })
    anchor = {"quote": QUOTE, "lines": len(boxes), "boxes": boxes}

    geometry = {
        "schema": "caseproof-desktop-page-v1",
        "note": (
            "Synthetic A4 page built by desktop/fixtures/page/build_page.py from page.pdf. "
            "Word boxes are pdftotext -bbox output in PDF points with a top-left origin; "
            "the engine's own basis is pdf_points_unrotated_bottom_left, so the client flips y."
        ),
        "page": {
            "page_number": 1,
            "page_width_pt": page_width,
            "page_height_pt": page_height,
            "image_width": image_width,
            "image_height": image_height,
            "dpi": DPI,
            "crop_box": [0.0, 0.0, page_width, page_height],
            "rotation": 0,
            "user_unit": 1.0,
        },
        "anchor": anchor,
        "raster_file": RGBA.name,
        "raster_committed": False,
        "raster_rebuild": "python3 desktop/fixtures/page/build_page.py",
    }
    GEOMETRY.write_text(json.dumps(geometry, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"page": geometry["page"], "anchor": anchor}, indent=2))


if __name__ == "__main__":
    main()
