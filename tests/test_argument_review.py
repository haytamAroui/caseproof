"""Synthetic Word fixture through the authenticated argument-candidate adapter."""
from hashlib import sha256

import pytest

from application.litigation.corpus import ArticleRecord
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.legal_references import LegalCorpusConfig
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from tests.test_docx_claim_candidates import _client, _docx, _headers, _SignedFakeStore, _url


@pytest.mark.parametrize(
    ("language", "premise", "join", "conclusion", "cite", "source", "exhibit"),
    [
        ("fr", "La notification a été envoyée", ", donc ",
         "le contrat peut être résilié immédiatement", "article 8.101 du Code civil",
         "Le contrat ne peut être résilié qu’après un préavis de 30 jours.", "pièce 3"),
        ("nl", "De kennisgeving is verzonden", ", dus ",
         "de overeenkomst kan onmiddellijk worden beëindigd", "artikel 8.101 van het Burgerlijk Wetboek",
         "De overeenkomst kan pas worden beëindigd na een opzegtermijn van 30 dagen.", "stuk 3"),
    ],
)
def test_word_distinguishes_factual_reference_from_legal_condition(
    language: str, premise: str, join: str, conclusion: str, cite: str, source: str, exhibit: str,
) -> None:
    digest = sha256(source.encode()).hexdigest()
    cfg = LegalCorpusConfig(
        (ArticleRecord(
            act="be-civ", article="8.101", language=language, version="synthetic-1",
            source_uri="urn:caseproof:test:fictional", acquired_at="2026-12-05", consolidated=True,
            original_sha256=digest, derived_sha256=digest, derived_text=source,
        ),),
        {"C.civ.": "be-civ"}, {"be-civ": "synthetic-1"},
    )

    class Store(_SignedFakeStore):
        broken_source_hash = False

        def _report(self, case: str, brief: str) -> dict:
            regions = {item.part: item.text for item in extract_docx_text_regions(self.original).regions}
            legal = build_dossier_legal_check(regions, cfg)
            reviewable_legal_findings(legal, regions)
            if self.broken_source_hash:
                legal["rows"][0]["source_sha256"] = "0" * 64
            return {**super()._report(case, brief), "legal_check": legal}

    def get_pairs(original: bytes, *, bad_source: bool = False) -> tuple[dict, list[dict]]:
        store = Store(original)
        store.broken_source_hash = bad_source
        response = _client(store).get(_url(), headers=_headers())
        assert response.status_code == 200 and store.writes == 0
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        return data, data["argument_pairs"]

    linked = f"{premise}{join}{conclusion} ({cite})."
    data, (pair,) = get_pairs(_docx(linked))
    candidate, = data["candidates"]
    assert pair["candidate_id"] == candidate["claim_id"]
    assert linked[:pair["premise_end"]] == premise
    assert linked[pair["conclusion_start"]:] == f"{conclusion} ({cite})."
    assert pair["factual_reference_detected"] is False
    assert pair["legal_reference_detected"] is True
    assert pair["possible_condition_conflict"]["source_text"] == source
    assert pair["possible_condition_conflict"]["source_sha256"] == digest
    assert data["coverage"]["claim_semantics_assessed"] is False
    _, (unlinked,) = get_pairs(_docx(f"{premise}{join}{conclusion}."))
    assert not unlinked["legal_reference_detected"] and unlinked["possible_condition_conflict"] is None
    _, (damaged,) = get_pairs(_docx(linked), bad_source=True)
    assert damaged["possible_condition_conflict"] is None
    _, (exhibit_pair,) = get_pairs(_docx(f"{premise} ({exhibit}){join}{conclusion} ({cite})."))
    assert exhibit_pair["factual_reference_detected"] is True
    assert get_pairs(_docx(f"« {linked} »"))[1] == []
    assert get_pairs(_docx(f"{premise}{join}{conclusion} demain ({cite})."))[1] == []
