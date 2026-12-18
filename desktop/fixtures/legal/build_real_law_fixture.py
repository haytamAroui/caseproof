#!/usr/bin/env python3
"""Build the review demo around a REAL, versioned Belgian law article.

Source of the law text: the official Justel database page for the Code civil,
Livre 8 « La preuve » (numac 2019A12168), published 14 May 2019, in force
1 November 2020, page updated by Justel on 29 March 2024. The text below was
captured from that page on 18 December 2026 and is quoted verbatim.

What is real: the article text, its identity and its version.
What is generated: the PDF page that shows it (a rendering of the capture, not
the official Moniteur PDF) and the brief, which is synthetic.

Run from the repository root:

    uv run --locked python desktop/fixtures/legal/build_real_law_fixture.py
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

JUSTEL_URL = "https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel"
CAPTURED_AT = "2026-12-18"
VERSION = "justel-2019A12168-maj-2024-03-29"

ARTICLE_8_5 = (
    "Art. 8.5. Règle générale - preuve certaine\n"
    "Hormis les cas où la loi en dispose autrement, la preuve doit être rapportée avec un "
    "degré raisonnable de certitude."
)
ARTICLE_8_6 = (
    "Art. 8.6. Preuve par vraisemblance\n"
    "Sans préjudice de l'obligation de toutes les parties de collaborer à l'administration de la "
    "preuve, celui qui supporte la charge de la preuve d'un fait négatif peut se contenter "
    "d'établir la vraisemblance de ce fait. La même règle vaut pour les faits positifs dont, par "
    "la nature même du fait à prouver, il n'est pas possible ou pas raisonnable d'exiger une "
    "preuve certaine."
)

# The engine only passes a quote that begins at a sentence boundary and ends the
# sentence. Article 8.6's second sentence satisfies that; 8.5's single sentence
# follows a heading without a full stop, so quoting it alone is a partial excerpt
# and the engine says so (UNDETERMINED), which is its correct behaviour.
QUOTE = (
    "La même règle vaut pour les faits positifs dont, par la nature même du fait à prouver, il "
    "n'est pas possible ou pas raisonnable d'exiger une preuve certaine."
)
ALTERED = (
    "Hormis les cas où la loi en dispose autrement, la preuve doit être rapportée avec un degré "
    "de certitude absolu."
)

# Synthetic brief. It is not a client document; the screen says so.
DRAFT = (
    "III. Discussion\n\n"
    "L'article 8.6 du Code civil dispose que « "
    + QUOTE
    + " » ; la demanderesse peut donc se contenter de la vraisemblance pour le fait négatif "
    "qu'elle invoque.\n\n"
    "L'article 8.5 du Code civil précise en outre que « "
    + ALTERED
    + " », ce qui exclurait toute preuve par vraisemblance dans le chef de la défenderesse.\n\n"
    "L'article 8.7 du Code civil confirme, quant à lui, l'effet des présomptions légales, ce que "
    "la défenderesse n'a pas contesté.\n"
)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def record_8_6() -> ArticleRecord:
    return ArticleRecord(
        act="C.civ.",
        article="8.6",
        language="fr",
        version=VERSION,
        source_uri=JUSTEL_URL,
        acquired_at=CAPTURED_AT,
        consolidated=True,
        original_sha256=sha(ARTICLE_8_6),
        derived_text=ARTICLE_8_6,
        derived_sha256=sha(ARTICLE_8_6),
        source_artifact_kind="justel_html_capture",
        source_notes=(
            "Official Justel page (numac 2019A12168), captured 2026-12-18; page states "
            "publication 2019-05-14, entry into force 2020-11-01, update 2024-03-29. "
            "Not the Moniteur PDF."
        ),
    )


def corpus_record() -> ArticleRecord:
    return ArticleRecord(
        act="C.civ.",
        article="8.5",
        language="fr",
        version=VERSION,
        source_uri=JUSTEL_URL,
        acquired_at=CAPTURED_AT,
        consolidated=True,
        original_sha256=sha(ARTICLE_8_5),
        derived_text=ARTICLE_8_5,
        derived_sha256=sha(ARTICLE_8_5),
        source_artifact_kind="justel_html_capture",
        source_notes=(
            "Official Justel page (numac 2019A12168), captured 2026-12-18; page states "
            "publication 2019-05-14, entry into force 2020-11-01, update 2024-03-29. "
            "Not the Moniteur PDF."
        ),
    )


def build_law_page() -> None:
    PAGE_DIR.mkdir(parents=True, exist_ok=True)
    text = "\n".join([
        "CODE CIVIL — LIVRE 8 : LA PREUVE",
        "Rendu de la capture Justel · numac 2019A12168 · mise à jour 29-03-2024",
        "Publication 14-05-2019 · entrée en vigueur 01-11-2020",
        "CE RENDU N'EST PAS LE PDF OFFICIEL DU MONITEUR BELGE",
        "",
        "Section 5. Degré de preuve",
        "",
        ARTICLE_8_5,
        "",
        ARTICLE_8_6,
    ])
    (PAGE_DIR / "law.txt").write_text(text, encoding="utf-8")
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(PAGE_DIR),
         str(PAGE_DIR / "law.txt")],
        check=True, capture_output=True, text=True,
    )


def find_quote_boxes() -> tuple[int, list[dict]]:
    info = run("pdfinfo", str(PDF))
    pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    def norm(token: str) -> str:
        # pdftotext escapes apostrophes in its bbox HTML; LibreOffice may emit the
        # typographic form. Compare on the plain character.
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
            if [norm(words[index + k][4]) for k in range(len(wanted))] == wanted:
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
    raise SystemExit("quote not found in the rendered law page")


def build_geometry(page: int, boxes: list[dict]) -> dict:
    info = run("pdfinfo", str(PDF))
    size = re.search(r"Page size:\s+([0-9.]+) x ([0-9.]+) pts", info)
    width, height = float(size.group(1)), float(size.group(2))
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
        "page_width_pt": width,
        "page_height_pt": height,
        "image_width": image_width,
        "image_height": image_height,
        "crop_box": [0.0, 0.0, width, height],
        "rotation": 0,
        "user_unit": 1.0,
        "boxes": boxes,
        "quote": QUOTE,
    }


def legal_row(row: dict) -> dict:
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
        records=(corpus_record(), record_8_6()),
        act_aliases={"C.civ.": "C.civ."},
        chosen_versions={},
    )
    check = build_dossier_legal_check({"draft": DRAFT}, config)
    rows = [legal_row(row) for row in check["rows"]]

    build_law_page()
    page, boxes = find_quote_boxes()
    geometry = build_geometry(page, boxes)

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
    bundle["dossier"]["case_id"] = "case-demo-2026-0147"
    bundle["dossier"]["brief_id"] = "brief-demo-v3"
    bundle["legal_source"] = {
        "schema": "caseproof-desktop-legal-source-v1",
        "notice": (
            "Texte de loi réel : capture Justel du 18-12-2026, numac 2019A12168, mise à jour "
            "29-03-2024. La page affichée est un rendu de cette capture, pas le PDF officiel du "
            "Moniteur. La conclusion est synthétique."
        ),
        "corpus": {
            "pack_sha256": check["corpus_pack_sha256"],
            "status": check["status"],
            "act": "C.civ.",
            "article": "8.5 / 8.6",
            "version": VERSION,
            "source_uri": JUSTEL_URL,
            "text": ARTICLE_8_5,
            "captured_at": CAPTURED_AT,
            "publication": "2019-05-14",
            "entry_into_force": "2020-11-01",
            "justel_updated": "2024-03-29",
            "text_sha256": sha(ARTICLE_8_5),
        },
        "draft": DRAFT,
        "page": geometry,
        "raster_file": RGBA.name,
        "raster_rebuild": "uv run --locked python desktop/fixtures/legal/build_real_law_fixture.py",
    }
    BUNDLE.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "legal_check_status": check["status"],
        "rows": [
            {"ref": row["reference_id"], "article": row["article"], "status": row["status"],
             "reason": row["reason"], "quote": (row["quote"] or "")[:70]}
            for row in rows
        ],
        "law_page": page,
        "boxes": boxes,
        "article_text_sha256": sha(ARTICLE_8_5),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
