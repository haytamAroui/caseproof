#!/usr/bin/env python3
"""Build the synthetic desktop bundle used by the Rust locator and the Rune client.

Everything in this fixture is synthetic: no client document, no real exhibit, no
real PDF bytes. What is *not* synthetic is the engine code that produces
`engine_bindings`: this script calls the real read-only projection
`application.litigation.review_source_bindings.project_review_source_bindings`
so the Rust locator is checked against the engine's own uniqueness rule instead
of against a copy of it.

Run from the repository root:

    python3 desktop/fixtures/build_fixture.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from application.litigation.review_source_binding import (  # noqa: E402
    project_review_source_bindings,
)

FIXTURE_DIR = Path(__file__).resolve().parent
BUNDLE_PATH = FIXTURE_DIR / "bundle.json"

PAGE_SEPARATOR = "\n\n\u000c\n\n"

PAGE_1 = """CONTRAT DE BAIL COMMERCIAL

Entre les soussignés :

La SRL BRASSERIE DU CANAL, dont le siège est établi à 1000 Bruxelles, rue du Canal 14,
ci-après « le bailleur »,

et

La SRL ATELIER MAROLLES, dont le siège est établi à 1060 Saint-Gilles, chaussée de Waterloo 221,
ci-après « la preneuse ».

Il a été convenu ce qui suit :

Article 1. Le bailleur donne en location à la preneuse les locaux commerciaux situés
rue du Canal 14 à 1000 Bruxelles, d'une superficie de 180 mètres carrés.

Article 2. Le bail est conclu pour une durée de neuf ans à compter du 1er janvier 2026.

Article 3. Le loyer annuel est fixé à 42.000 euros, payable mensuellement à terme échu.
"""

PAGE_2 = """Article 4. La preneuse s'engage à exploiter les lieux en bon père de famille et à
supporter les réparations locatives.

Article 5. Toute cession du bail est soumise à l'accord écrit préalable du bailleur.

Article 5. Toute cession du bail est soumise à l'accord écrit préalable du bailleur.

Fait à Bruxelles, le 12 décembre 2025, en deux exemplaires originaux.
"""

QUOTE_LOCATED = (
    "Le loyer annuel est fixé à 42.000 euros, payable mensuellement à terme échu."
)
CONTEXT_LOCATED = (
    "Article 2. Le bail est conclu pour une durée de neuf ans à compter du 1er janvier 2026.\n"
    "\n"
    "Article 3. Le loyer annuel est fixé à 42.000 euros, payable mensuellement à terme échu."
)

QUOTE_ABSENT = (
    "Le bailleur s'engage à réaliser les travaux de mise en conformité avant l'entrée en jouissance."
)
CONTEXT_ABSENT = CONTEXT_LOCATED

QUOTE_REPEATED = (
    "Article 5. Toute cession du bail est soumise à l'accord écrit préalable du bailleur."
)
CONTEXT_REPEATED = (
    "Article 4. La preneuse s'engage à exploiter les lieux en bon père de famille et à\n"
    "supporter les réparations locatives.\n"
    "\n"
    "Article 5. Toute cession du bail est soumise à l'accord écrit préalable du bailleur.\n"
    "\n"
    "Article 5. Toute cession du bail est soumise à l'accord écrit préalable du bailleur."
)

QUOTE_PARTIAL = "Article 2. Le bail est conclu pour une durée de neuf ans à compter du 1er janvier 2026."

VERSION_ID = "ver-stuk-3-v1"
DOCUMENT_ID = "doc-stuk-3"


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def region_id(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def build() -> dict:
    pages = [
        {"pdf_page": 1, "label": "p. 1", "text": PAGE_1},
        {"pdf_page": 2, "label": "p. 2", "text": PAGE_2},
    ]
    joined = PAGE_SEPARATOR.join(page["text"] for page in pages)
    # Stands in for the digest of the original PDF bytes the engine pins. There is
    # no real PDF in a synthetic fixture, so the stand-in is derived from the same
    # synthetic text and is documented as such.
    original_standin = sha256_text("SYNTHETIC-PDF-STANDIN\n" + joined)

    regions = {
        "page-1": region_id("page-1"),
        "page-2": region_id("page-2"),
    }

    def finding(
        reference_id: str,
        literal: str,
        *,
        quoted_text: str | None,
        context: str | None,
        state: str,
        identity: str = "resolved",
        page_mapping: str = "mapped",
        fidelity: str | None = None,
        pdf_page: int | None = 1,
        partial: bool = False,
        region: str | None = "page-1",
        support: str = "not_assessed",
    ) -> dict:
        return {
            "reference_id": reference_id,
            "literal": literal,
            "version_id": VERSION_ID if pdf_page is not None else None,
            "source_sha256": original_standin if pdf_page is not None else None,
            "pdf_page": pdf_page,
            "quoted_text": quoted_text,
            "source_text_context": context,
            "source_text_context_partial": partial,
            "literal_assessment": {"state": state},
            "fidelity": fidelity if fidelity is not None else state,
            "identity": identity,
            "page_mapping": page_mapping,
            "support": support,
            "visual_assessment": {
                "regions": [{"region_id": regions[region]}] if region else []
            },
        }

    frozen = [
        finding(
            "ref-0000",
            "pièce 3, p. 1",
            quoted_text=QUOTE_LOCATED,
            context=CONTEXT_LOCATED,
            state="exact_match",
            fidelity="exact_match",
        ),
        finding(
            "ref-0001",
            "pièce 3, p. 1",
            quoted_text=QUOTE_ABSENT,
            context=CONTEXT_ABSENT,
            state="quote_not_found",
            fidelity="quote_not_found",
        ),
        finding(
            "ref-0002",
            "pièce 3, p. 2",
            quoted_text=QUOTE_REPEATED,
            context=CONTEXT_REPEATED,
            state="multiple_matches",
            fidelity="multiple_matches",
            pdf_page=2,
            region="page-2",
        ),
        finding(
            "ref-0003",
            "pièce 3, p. 1",
            quoted_text=QUOTE_PARTIAL,
            context=CONTEXT_LOCATED,
            state="exact_match",
            fidelity="exact_match",
            partial=True,
        ),
        finding(
            "ref-0004",
            "pièce 3, p. 1",
            quoted_text=None,
            context=None,
            state="not_assessed",
            identity="source_missing",
            page_mapping="unmapped",
            fidelity="not_assessed",
            pdf_page=None,
            region=None,
        ),
    ]

    dossier_findings = [
        {
            "reference_id": row["reference_id"],
            "literal": row["literal"],
            "identity": row["identity"],
            "page_mapping": row["page_mapping"],
            "fidelity": row["fidelity"],
            "support": row["support"],
            "page_spaces": {
                "pdf": {
                    "state": "mapped" if row["page_mapping"] == "mapped" else "unmapped",
                    "value": row["pdf_page"] if row["page_mapping"] == "mapped" else None,
                },
                "printed": {"state": "unmapped", "value": None},
                "bundle": {"state": "unmapped", "value": None},
            },
        }
        for row in frozen
    ]

    dossier = {
        "schema": "caseproof-dossier-v1",
        "case_id": "case-synthetic-bail-commercial",
        "brief_id": "brief-synthetic-conclusions",
        "snapshot_hash": sha256_text("synthetic-snapshot"),
        "findings": dossier_findings,
        "coverage": {
            "algorithm": "caseproof-dossier-v4",
            "detected": len(frozen),
            "checked": 4,
            "unresolved": 1,
            "unprocessed_regions": 0,
            "text_coverage_complete": True,
            "reference_recall_measured": False,
            "fully_checked": False,
            "inventory_confirmed_complete": True,
            "synthetic": True,
        },
        "legal_check": None,
    }

    report = {
        "snapshot_hash": dossier["snapshot_hash"],
        "findings": frozen,
        "sources": [
            {
                "version_id": VERSION_ID,
                "document_id": DOCUMENT_ID,
                "sha256": original_standin,
                "page_count": len(pages),
            }
        ],
    }
    rows = [
        {
            "reference_id": row["reference_id"],
            "request_id": f"req-{row['reference_id']}",
            "snapshot_hash": dossier["snapshot_hash"],
            "reviewer_id": "reviewer-synthetic",
            "decision": "confirmed",
            "timestamp": "2026-12-18T02:00:00Z",
            "reviewed_region_ids": [
                r["region_id"] for r in row["visual_assessment"]["regions"]
            ],
            "rationale": f"Revue synthétique de {row['reference_id']}.",
        }
        for row in frozen
    ]
    engine_bindings = project_review_source_bindings(report, rows)

    bundle = {
        "schema": "caseproof-desktop-bundle-v1",
        "generated_by": (
            "desktop/fixtures/build_fixture.py — synthetic dossier; engine_bindings "
            "from application.litigation.review_source_binding.project_review_source_bindings"
        ),
        "dossier": dossier,
        "sources": [
            {
                "version_id": VERSION_ID,
                "reference_label": "Pièce 3",
                "document_id": DOCUMENT_ID,
                "sha256": original_standin,
                "page_count": len(pages),
                "pages": pages,
                "representation": {
                    "basis": "unicode_codepoint_zero_based_half_open",
                    "text_sha256": sha256_text(joined),
                    "page_separator": PAGE_SEPARATOR,
                },
            }
        ],
        "findings": frozen,
        "engine_bindings": engine_bindings,
    }
    return bundle


def main() -> None:
    bundle = build()
    BUNDLE_PATH.write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    page_1 = bundle["sources"][0]["pages"][0]["text"]
    for row in bundle["findings"]:
        quote = row["quoted_text"]
        binding = next(
            b
            for b in bundle["engine_bindings"]
            if b["reference_id"] == row["reference_id"]
        )
        start = page_1.find(quote) if quote else -1
        print(
            f"{row['reference_id']}: page={row['pdf_page']} "
            f"engine_state={row['literal_assessment']['state']} "
            f"page1_char_start={len(page_1[:start]) if start >= 0 else None} "
            f"binding={binding['binding_state']} "
            f"digest={binding['derived_quote_sha256']}"
        )
    print(f"wrote {BUNDLE_PATH.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
