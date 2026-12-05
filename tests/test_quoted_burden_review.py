"""A correct quotation and a possible overstatement coexist in the Word review."""

import hashlib

import pytest

from application.litigation.corpus import ArticleRecord
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.frontend_contract import DossierLegalCheckView
from application.litigation.legal_references import LegalCorpusConfig
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from tests.signed_composed_rig import docx_without_custom_xml


@pytest.mark.parametrize(
    ("lang", "citation", "source", "wrong", "faithful", "unlinked", "negated"),
    [
        (
            "fr", "Article 8.101 du Code civil",
            "Le juge peut, dans des circonstances exceptionnelles, désigner la partie qui supporte "
            "la charge de prouver, après examen des conditions.",
            "Il en résulte que le défaut renverse automatiquement la charge de la preuve.",
            "Il en résulte que le juge peut aménager la charge de la preuve dans des cas exceptionnels.",
            "Le défaut renverse automatiquement la charge de la preuve.",
            "Il en résulte que le défaut ne renverse pas automatiquement la charge de la preuve.",
        ),
        (
            "nl", "Artikel 8.101 van het Burgerlijk Wetboek",
            "De rechter kan in uitzonderlijke omstandigheden bepalen wie de bewijslast draagt, "
            "nadat de toepasselijke voorwaarden zijn onderzocht.",
            "Daaruit volgt dat de bewijslast automatisch omgekeerd wordt.",
            "Daaruit volgt dat de rechter de bewijslast in uitzonderlijke omstandigheden kan verschuiven.",
            "De bewijslast wordt automatisch omgekeerd.",
            "Daaruit volgt dat de bewijslast niet automatisch verschuift.",
        ),
    ],
)
def test_word_to_review_preserves_two_independent_states(
    lang: str, citation: str, source: str, wrong: str, faithful: str,
    unlinked: str, negated: str,
) -> None:
    digest = hashlib.sha256(source.encode()).hexdigest()
    cfg = LegalCorpusConfig(
        (ArticleRecord(
            act="be-civ", article="8.101", language=lang, version="synthetic-1",
            source_uri="urn:caseproof:test:fictional", acquired_at="2026-12-05",
            consolidated=True, original_sha256=digest, derived_sha256=digest, derived_text=source,
        ),),
        {"C.civ.": "be-civ"}, {"be-civ": "synthetic-1"},
    )
    quoted = f"{citation} : « {source} »"
    for quote_line, claim, expected in (
        (quoted, wrong, True),
        (quoted, faithful, False),
        (quoted, unlinked, False),
        (quoted, negated, False),
        (quoted, wrong[:-1] + (" après la décision du juge." if lang == "fr" else " na de beslissing."), False),
        (f"{quoted} Extra commentary.", wrong, False),
    ):
        data = docx_without_custom_xml([quote_line, claim])
        regions = {item.part: item.text for item in extract_docx_text_regions(data).regions}
        report = build_dossier_legal_check(regions, cfg)
        findings = reviewable_legal_findings(report, regions)
        row, = DossierLegalCheckView.model_validate(report).rows
        assert row.status == "PASS", (row.reason, row.citation)
        assert row.reason == "quotation_found_verbatim_in_corpus_article"
        assert report["claim_support"] == "not_assessed"
        assert len(findings) == 1 and findings[0]["support"] == "not_assessed"
        lead = row.semantic_advisory
        assert (lead is not None) is expected
        if lead:
            assert lead.disposition == "possible_overstatement"
            assert regions[row.region][lead.draft_start:lead.draft_end] == lead.draft_passage == claim
            assert source[lead.source_start:lead.source_end] == lead.source_passage == source
            assert findings[0]["legal_semantic_advisory"] == lead.model_dump()
