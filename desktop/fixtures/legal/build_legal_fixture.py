#!/usr/bin/env python3
"""Build the legal-check fixture: a synthetic corpus, the engine's own rows, and
the page of the law that carries the quoted article.

The corpus text here is SYNTHETIC. It is not the Moniteur belge, not a Justel
consolidation and not legal advice; it exists so the desktop client can show a
real engine verdict about a cited article, on a real PDF page, without shipping
any official legal text or client document.

Run from the repository root (needs poppler, ffmpeg and LibreOffice):

    uv run --locked python desktop/fixtures/legal/build_legal_fixture.py
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
sys.path.insert(0, str(REPO_ROOT))

from application.litigation.corpus import ArticleRecord  # noqa: E402
from application.litigation.dossier_legal_check import build_dossier_legal_check  # noqa: E402
from application.litigation.legal_references import LegalCorpusConfig  # noqa: E402

BUNDLE = HERE.parent / "bundle.json"
PAGE_DIR = HERE.parent / "legal_page"
PDF = PAGE_DIR / "law.pdf"
RGBA = PAGE_DIR / "law_page.rgba"
GEOMETRY = PAGE_DIR / "law_page.json"

ARTICLE = (
    "Art. 8.5. Le juge peut, à la demande d'une partie, ordonner la production de la preuve "
    "détenue par l'autre partie, pour autant que cette preuve soit pertinente et que la demande "
    "soit suffisamment circonscrite."
)
QUOTE = (
    "Le juge peut, à la demande d'une partie, ordonner la production de la preuve détenue par "
    "l'autre partie, pour autant que cette preuve soit pertinente et que la demande soit "
    "suffisamment circonscrite."
)
ALTERED = (
    "Le juge doit, à la demande d'une partie, ordonner la production de toute preuve détenue par "
    "l'autre partie, sans condition de proportionnalité."
)

DRAFT_FILLER = [
    f"Paragraphe {n}. La demanderesse rappelle les faits de la cause et la chronologie des "
    "échanges entre les parties, sans modifier ses prétentions ni solliciter de mesure "
    "d'instruction supplémentaire à ce stade de la procédure."
    for n in range(1, 41)
]
DRAFT_PARAGRAPHS = [
    "Conformément à l'article 8.5 du Code civil, « "
    + QUOTE
    + " », la demanderesse est fondée à solliciter la production du rapport litigieux.",
    "L'article 8.5 du Code civil prévoit par ailleurs que « "
    + ALTERED
    + " », ce qui confirmerait le caractère contraignant de la mesure sollicitée.",
    "L'article 8.9 du Code civil impose en outre une communication spontanée des pièces entre les "
    "parties, ce que la défenderesse n'a pas respecté.",
]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def corpus_record() -> ArticleRecord:
    return ArticleRecord(
        act="C.civ.",
        article="8.5",
        language="fr",
        version="synthetic-edition-2026-01",
        source_uri="synthetic://corpus/c-civ/8.5",
        acquired_at="2026-12-18",
        consolidated=False,
        original_sha256=sha(ARTICLE),
        derived_text=ARTICLE,
        derived_sha256=sha(ARTICLE),
        source_artifact_kind="synthetic_fixture",
        source_notes="SYNTHETIC text written for the desktop fixture; not the official text.",
    )


def build_law_pdf() -> None:
    """A 20-odd page synthetic code excerpt with the article somewhere in the middle."""
    PAGE_DIR.mkdir(parents=True, exist_ok=True)
    paragraphs = [
        "EXTRAIT SYNTHÉTIQUE — CODE CIVIL (TEXTE FICTIF, SANS VALEUR JURIDIQUE)",
        "",
    ]
    for number in range(1, 200):
        if number == 8:
            continue
        paragraphs.append(
            f"Art. 9.{number}. Disposition synthétique numéro {number} relative à la production "
            "des preuves, à la contradiction et aux délais de communication entre les parties. "
            "Ce texte est fictif et ne reproduit aucun article réel."
        )
        paragraphs.append("")
        if number == 41:
            paragraphs.append(ARTICLE)
            paragraphs.append("")
    (PAGE_DIR / "law.txt").write_text("\n".join(paragraphs), encoding="utf-8")
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(PAGE_DIR),
         str(PAGE_DIR / "law.txt")],
        check=True, capture_output=True, text=True,
    )
    assert PDF.exists(), "law.pdf was not produced"


def find_page_with_quote() -> tuple[int, list[dict]]:
    """Page number and per-line word boxes (PDF points, top-left origin) of the quote."""
    info = run("pdfinfo", str(PDF))
    pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    def norm(token: str) -> str:
        # pdftotext escapes apostrophes in its bbox HTML; LibreOffice may also emit
        # the typographic form. Compare on the plain character.
        return (
            token.replace("&apos;", "'")
            .replace("&#39;", "'")
            .replace("\u2019", "'")
            .replace("\u00a0", " ")
        )

    wanted = [norm(token) for token in QUOTE.split()]
    for page in range(1, pages + 1):
        run("pdftotext", "-bbox", "-f", str(page), "-l", str(page), str(PDF), str(HERE / "p.html"))
        words = re.findall(
            r'<word xMin="([0-9.]+)" yMin="([0-9.]+)" xMax="([0-9.]+)" yMax="([0-9.]+)">([^<]*)</word>',
            (HERE / "p.html").read_text(),
        )
        for index in range(len(words) - len(wanted) + 1):
            window = [norm(words[index + offset][4]) for offset in range(len(wanted))]
            if window == wanted:
                matched = words[index:index + len(wanted)]
                lines: dict[float, list[tuple[str, str, str, str]]] = {}
                for word in matched:
                    lines.setdefault(round(float(word[1]), 1), []).append(word)
                boxes = [
                    {
                        "x_min": min(float(w[0]) for w in line),
                        "y_min": min(float(w[1]) for w in line),
                        "x_max": max(float(w[2]) for w in line),
                        "y_max": max(float(w[3]) for w in line),
                        "words": len(line),
                    }
                    for _, line in sorted(lines.items())
                ]
                return page, boxes
    raise SystemExit("quote not found in the synthetic law PDF")


def build_page_geometry(page: int, boxes: list[dict]) -> dict:
    info = run("pdfinfo", str(PDF))
    size = re.search(r"Page size:\s+([0-9.]+) x ([0-9.]+) pts", info)
    page_width, page_height = float(size.group(1)), float(size.group(2))
    run("pdftoppm", "-r", "96", "-png", "-f", str(page), "-l", str(page), "-singlefile",
        str(PDF), str(PAGE_DIR / "law_page"))
    header = (PAGE_DIR / "law_page.png").read_bytes()[:33]
    image_width = int.from_bytes(header[16:20], "big")
    image_height = int.from_bytes(header[20:24], "big")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-i", str(PAGE_DIR / "law_page.png"),
         "-f", "rawvideo", "-pix_fmt", "rgba", str(RGBA)],
        check=True, capture_output=True, text=True,
    )
    return {
        "page_number": page,
        "page_width_pt": page_width,
        "page_height_pt": page_height,
        "image_width": image_width,
        "image_height": image_height,
        "crop_box": [0.0, 0.0, page_width, page_height],
        "rotation": 0,
        "user_unit": 1.0,
        "boxes": boxes,
        "quote": QUOTE,
    }


def legal_row(row: dict) -> dict:
    """Engine row -> the canonical DossierLegalRowView projection."""
    return {
        "region": row.get("region") or "draft",
        "reference_id": row["reference_id"],
        "start": int(row.get("start") or 0),
        "end": int(row.get("end") or 0),
        "citation": row.get("citation") or "",
        "draft_context": (row.get("draft_context") or "")[:1200],
        "draft_context_truncated": True,
        "quote": row.get("quote") or None,
        "status": row["status"],
        "reason": row["reason"],
        "article": row.get("article"),
        "corpus_version": row.get("corpus_version"),
        "source_uri": row.get("corpus_source_uri") or row.get("source_uri"),
        "source_sha256": row.get("corpus_text_sha256"),
        "article_excerpt": (row.get("article_excerpt") or "")[:1800] or None,
        "article_excerpt_truncated": True,
        "semantic_advisory": None,
    }


def main() -> None:
    config = LegalCorpusConfig(
        records=(corpus_record(),),
        act_aliases={"C.civ.": "C.civ."},
        chosen_versions={},
    )
    draft = "\n\n".join(DRAFT_PARAGRAPHS[:1] + DRAFT_FILLER + DRAFT_PARAGRAPHS[1:])
    check = build_dossier_legal_check({"draft": draft}, config)
    rows = [legal_row(row) for row in check["rows"]]

    build_law_pdf()
    page, boxes = find_page_with_quote()
    geometry = build_page_geometry(page, boxes)

    bundle = json.loads(BUNDLE.read_text(encoding="utf-8"))
    bundle["dossier"]["legal_check"] = {
        "status": check["status"],
        "corpus_pack_sha256": check["corpus_pack_sha256"],
        "rows": rows,
        "omitted_rows": check["omitted_rows"],
        "scanned_regions": check["scanned_regions"],
        "skipped_regions": check["skipped_regions"],
        "claim_support": check["claim_support"],
    }
    bundle["dossier"]["coverage"]["synthetic"] = True
    bundle["legal_source"] = {
        "schema": "caseproof-desktop-legal-source-v1",
        "notice": (
            "SYNTHETIC corpus text and a synthetic PDF page. Not the Moniteur belge, not a "
            "Justel consolidation, not legal advice."
        ),
        "corpus": {
            "pack_sha256": check["corpus_pack_sha256"],
            "status": check["status"],
            "act": "C.civ.",
            "article": "8.5",
            "version": "synthetic-edition-2026-01",
            "source_uri": "synthetic://corpus/c-civ/8.5",
            "text": ARTICLE,
        },
        "draft": draft,
        "page": geometry,
        "raster_file": RGBA.name,
        "raster_rebuild": "uv run --locked python desktop/fixtures/legal/build_legal_fixture.py",
    }
    BUNDLE.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "legal_check_status": check["status"],
        "rows": [
            {"ref": row["reference_id"], "article": row["article"], "status": row["status"],
             "reason": row["reason"]}
            for row in rows
        ],
        "law_page": page,
        "boxes": boxes,
        "image": [geometry["image_width"], geometry["image_height"]],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
