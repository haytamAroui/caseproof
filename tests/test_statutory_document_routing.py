"""Source scoping must preserve other sources, ambiguity, and every genuine statutory occurrence."""
from __future__ import annotations

from dataclasses import replace

import pytest

from application.litigation.belgian_corpus_reference import build_belgian_reference_pack
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.frontend_contract import DossierLegalCheckView
from application.litigation.legal_references import check_legal_references
from application.litigation.statutory_release import statutory_evidence
from domains.disputes.document_article_scope import explicit_document_articles

REGION = "word/document.xml"


@pytest.mark.parametrize("private,cite,kind", [
    ("Ce bail renvoie à son article 41 sur les réparations", "Article 8.5 du Code civil", "contract"),
    ("Deze overeenkomst verwijst naar haar eigen artikel 39 over dieren", "Artikel 8.5 BW", "contract"),
    ("En vertu de l’article 25 du règlement de travail", "Article 8.5 du Code civil", "internal_rules"),
    ("Krachtens artikel 30 van het arbeidsreglement", "Artikel 8.5 BW", "internal_rules"),
])
@pytest.mark.parametrize("swap", [False, True])
def test_explicit_document_route_remains_visible_and_other_statute_in_the_same_paragraph_survives(private, cite, kind, swap):
    draft = "; ".join([cite, private] if swap else [private, cite]) + "."
    case = {REGION: draft}
    cfg = build_belgian_reference_pack().config
    report = build_dossier_legal_check(case, cfg)
    structured = DossierLegalCheckView.model_validate(report)
    routes = structured.document_article_routes
    assert routes and routes.check == "compare_with_named_document"
    assert len(routes.locations) == 1 and routes.locations[0].instrument == kind
    assert len(structured.rows) == 1 and structured.rows[0].article == "8.5"
    findings = reviewable_legal_findings(report, case)
    frozen = statutory_evidence({"legal_check": report, "findings": findings})
    assert len(frozen["rows"]) == 1 and frozen["document_article_routes"] == report["document_article_routes"]
    assert private not in str(frozen) and "exhibit_id" not in str(frozen["document_article_routes"])
    for unavailable in [None, replace(cfg, failures=("quarantined",))]:
        no_source = build_dossier_legal_check(case, unavailable)
        assert not no_source["rows"] and no_source["document_article_routes"] == report["document_article_routes"]
        assert [x["article"] for x in no_source["unassessed_article_inventory"]["locations"]] == ["8.5"]


@pytest.mark.parametrize("draft", [
    "Ce bail renvoie à l'article 38 pour les frais.",
    "Het contract verwijst naar artikel 37 over schade.",
    "Le contrat cite son article 12 de la directive sur les marchés.",
    "Artikel 22 van een onbekend reglement.",
    "Le contrat est signé. Son article 12 semble pertinent.",
])
def test_uncertain_attachment_stays_reviewable(draft):
    assert not explicit_document_articles(draft)
    checked = build_dossier_legal_check({REGION: draft}, build_belgian_reference_pack().config)
    assert "document_article_routes" not in checked
    assert any(r["reason"] == "article_mention_not_readable_by_level1_parser" and r["status"] == "UNDETERMINED"
               for r in checked["rows"])


@pytest.mark.parametrize("cite,owner,label,other", [
    ("Article 8.5 du Code civil", "Ce bail cite son ", "Art.", "Article 8.4 du Code civil"),
    ("Artikel 8.5 BW", "Dit contract vermeldt zijn ", "Artikel", "Artikel 8.4 BW"),
])
def test_only_unique_bound_same_article_heading_skips_fallback(cite, owner, label, other):
    cfg = build_belgian_reference_pack().config
    def rows(draft):
        return build_dossier_legal_check({REGION: draft}, cfg)["rows"]
    def fallback(rs):
        return [r for r in rs if r["reason"] == "article_mention_not_readable_by_level1_parser"]
    # A fully identified statute always wins over a nearby document subject/possessive.
    assert not explicit_document_articles(owner + cite)
    assert [r["article"] for r in rows(owner + cite)] == ["8.5"]
    # Wrong text remains FAIL; only the double-counted identical header is removed.
    bound = f"{cite} : «{label} 8.5. Fictitious text for the proof»"
    checked = rows(bound)
    assert len(checked) == 1 and checked[0]["status"] == "FAIL" and checked[0]["article"] == "8.5"
    # Preserve a different header, a later cross-reference, an unbound quote,
    # an unqualified reference in the body and a quote bound to multiple acts.
    for text in [f"{cite} : «{label} 8.4. Other header»", f"{cite} : «Text: {label} 8.5. Other material»",
                 f"«{label} 8.5. Heading»", f"{cite} : «{label} 8.5 provides a rule»", f"{bound} {other}"]:
        assert fallback(rows(text)), text
    assert any(row["article"] == "8.4" for row in rows(f"{bound}; {other}."))
    # Pinned legacy-mode checker does not acquire the new behavior on replay.
    old = check_legal_references(bound, cfg.records, cfg.act_aliases, strict=True, v3=True, authority=True)
    assert any(r.reason == "article_mention_not_readable_by_level1_parser" for r in old)


def test_out_of_profile_document_number_does_not_break_dossier_and_suffix_case_is_normalized():
    too_long = "7" + ".17" * 30
    draft = f"Article {too_long} du règlement intérieur; article 4BIS du bail."
    report = build_dossier_legal_check({REGION: draft}, build_belgian_reference_pack().config)
    assert [r["article"] for r in report["document_article_routes"]["locations"]] == ["4bis"]
    assert any(r["reason"] == "article_mention_not_readable_by_level1_parser" for r in report["rows"])
