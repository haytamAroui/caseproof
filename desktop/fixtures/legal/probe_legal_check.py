#!/usr/bin/env python3
"""Probe: can the real engine's legal check produce rows for a synthetic corpus?

Run from the repository root:

    python3 desktop/fixtures/legal/probe_legal_check.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from application.litigation.corpus import ArticleRecord  # noqa: E402
from application.litigation.dossier_legal_check import build_dossier_legal_check  # noqa: E402
from application.litigation.legal_references import LegalCorpusConfig  # noqa: E402

ARTICLE_TEXT = (
    "Art. 8.5. Le juge peut, à la demande d'une partie, ordonner la production "
    "de la preuve détenue par l'autre partie, pour autant que cette preuve soit "
    "pertinente et que la demande soit suffisamment circonscrite."
)
QUOTE = (
    "Le juge peut, à la demande d'une partie, ordonner la production de la preuve "
    "détenue par l'autre partie, pour autant que cette preuve soit pertinente et que "
    "la demande soit suffisamment circonscrite."
)
ALTERED = (
    "Le juge doit, à la demande d'une partie, ordonner la production de toute preuve "
    "détenue par l'autre partie"
)

DRAFT = (
    "Conformément à l'article 8.5 du Code civil, « "
    + QUOTE
    + " », la demanderesse est fondée à solliciter la production du rapport litigieux.\n\n"
    "L'article 8.5 du Code civil prévoit par ailleurs que « "
    + ALTERED
    + " », ce qui confirme le caractère contraignant de la mesure.\n\n"
    "L'article 8.9 du Code civil impose en outre une communication spontanée "
    "de pièces entre les parties.\n"
)


def record() -> ArticleRecord:
    derived = ARTICLE_TEXT
    return ArticleRecord(
        act="C.civ.",
        article="8.5",
        language="fr",
        version="synthetic-edition-2026-01",
        source_uri="synthetic://corpus/livre8/8.5",
        acquired_at="2026-12-18",
        consolidated=False,
        original_sha256=hashlib.sha256(derived.encode("utf-8")).hexdigest(),
        derived_text=derived,
        derived_sha256=hashlib.sha256(derived.encode("utf-8")).hexdigest(),
        source_artifact_kind="synthetic_fixture",
        source_notes="SYNTHETIC text written for the desktop fixture; not the official text.",
    )


def main() -> None:
    config = LegalCorpusConfig(
        records=(record(),),
        act_aliases={"C.civ.": "C.civ."},
        chosen_versions={},
    )
    result = build_dossier_legal_check({"draft": DRAFT}, config)
    print("status:", result["status"])
    print("pack:", result["corpus_pack_sha256"][:12] if result["corpus_pack_sha256"] else None)
    for row in result["rows"]:
        print(
            f"- {row.get('reference_id')} article={row.get('article')} "
            f"status={row.get('status')} reason={row.get('reason')} "
            f"quote={(row.get('quote') or '')[:60]!r}"
        )


if __name__ == "__main__":
    main()
