"""Turn a local review run into a desktop bundle the Rune client can import.

The bundle carries only what the engine produced: the exhibit references it resolved,
the legal rows it computed, and the source page text it read. The client locates the
quotes itself, so nothing here pre-computes an offset or a highlight.

Usage:
  uv run --locked python desktop/fixtures/blind/from_review.py \
      --review review.json --exhibits DIR --out bundle.json \
      --case case-blind-fr --brief brief-blind-fr
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from application.litigation.dossier_legal_check import build_dossier_legal_check  # noqa: E402
from application.litigation.exhibit_page_location import quote_after  # noqa: E402
from apps.api.offline_docx_check import load_corpus_config  # noqa: E402

QUOTE = re.compile(r"«\s*([^«»\n]{4,400}?)\s*»|\"\s*([^\"\n]{4,400}?)\s*\"")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", required=True)
    parser.add_argument("--exhibits", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--brief", required=True)
    parser.add_argument("--language", default="fr")
    parser.add_argument("--legal-source-from", default=str(ROOT / "desktop/fixtures/bundle.json"))
    args = parser.parse_args()

    review = json.loads(Path(args.review).read_text(encoding="utf-8"))
    text = review["brief_text"]
    pieces = {str(p["number"]).lower(): p for p in review["exhibits"]["pieces"]}

    sources = []
    for number, piece in pieces.items():
        pages = piece.get("page_texts") or []
        if not pages:
            continue
        joined = "\n\n\f\n\n".join(pages)
        sources.append({
            "version_id": f"ver-stuk-{number}-v1",
            "reference_label": piece["label"],
            "document_id": f"doc-stuk-{number}",
            "sha256": piece["sha256"],
            "page_count": len(pages),
            "pages": [{"pdf_page": i + 1, "label": f"p. {i + 1}", "text": page} for i, page in enumerate(pages)],
            "representation": {
                "basis": "unicode_codepoint_zero_based_half_open",
                "text_sha256": hashlib.sha256(joined.encode()).hexdigest(),
                "page_separator": "\n\n\f\n\n",
            },
        })

    frozen, views = [], []
    for observation in review["references"]:
        raw = observation.get("raw_text") or ""
        match = re.match(r"(?i)^(pi[èe]ce|stuk)\s+(\d+)", raw)
        if match is None:
            continue
        number = match.group(2)
        piece = pieces.get(number)
        if piece is None:
            continue
        quote = quote_after(text, observation["end"])
        note = observation.get("quote") or ""
        found = re.search(r"page trouvée (\d+)", note)
        cited = re.search(r"page citée (\d+)", note)
        pdf_page = int(found.group(1)) if found else (int(cited.group(1)) if cited else 1)
        pages = piece.get("page_texts") or []
        context = pages[pdf_page - 1] if 0 < pdf_page <= len(pages) else ""
        kind = {
            "exhibit_quotation_absent_on_cited_pdf_page_located_on_other_page": "page_mismatch",
            "exhibit_file_has_no_readable_text_check_impossible": "no_readable_text",
            "exhibit_quotation_located_on_cited_pdf_page": "located_on_cited_page",
        }.get(observation["reason"], "unresolved")
        frozen.append({
            "reference_id": observation["reference_id"],
            "version_id": f"ver-stuk-{number}-v1",
            "source_sha256": piece["sha256"],
            "pdf_page": pdf_page,
            "quoted_text": quote,
            "source_text_context": context,
            "source_text_context_partial": False,
            "literal_assessment": {"state": "exact_match" if quote and quote in context else "not_assessed"},
            "fidelity": "not_assessed",
            # The client renders this verdict in plain language; it never re-derives it.
            "exhibit": {
                "kind": kind,
                "cited_page": int(cited.group(1)) if cited else None,
                "found_page": int(found.group(1)) if found else None,
                "reason": observation["reason"],
            },
        })
        views.append({
            "reference_id": observation["reference_id"],
            "literal": f"{raw}, PDF p. {cited.group(1) if cited else pdf_page}",
            "identity": "resolved" if piece.get("present") else "unresolved",
            "page_mapping": observation["reason"],
            "fidelity": "not_assessed",
            "support": "not_assessed",
        })

    corpus = load_corpus_config(Path(args.corpus))
    legal = build_dossier_legal_check({"draft": text}, corpus)
    legal_source = json.loads(Path(args.legal_source_from).read_text(encoding="utf-8"))["legal_source"]
    legal_source["draft"] = text
    legal_source["notice"] = (
        "Texte de loi officiel capturé (Justel, numac 2019A12168) · page affichée = rendu local, "
        "pas le PDF du Moniteur · conclusion = brouillon du test à l'aveugle"
    )

    bundle = {
        "schema": "caseproof-desktop-bundle-v1",
        "generated_by": "desktop/fixtures/blind/from_review.py",
        "dossier": {
            "schema": "caseproof-dossier-v1",
            "case_id": args.case,
            "brief_id": args.brief,
            "snapshot_hash": review.get("snapshot_hash", ""),
            "findings": views,
            "coverage": review.get("review", {}),
            "legal_check": legal,
        },
        "sources": sources,
        "findings": frozen,
        "engine_bindings": [],
        # No page raster travels with an imported bundle: drawing the embedded
        # fixture's page would show a page this dossier never contained.
        "facsimile": False,
        "legal_source": legal_source,
    }
    Path(args.out).write_text(json.dumps(bundle, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"out": args.out, "sources": len(sources), "findings": len(views),
                      "legal_rows": len(legal.get("rows", [])), "status": legal.get("status")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
