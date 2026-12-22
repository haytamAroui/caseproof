"""Regression cases for the bilingual packaged review journey."""

from hashlib import sha256

import pytest

from application.litigation.legal_references import check_legal_references
from application.litigation.luna_multipass_orchestrator import IndexedParagraph, resolve_claim_tier1_context
from domains.disputes.reference_detection import detect_exhibit_references


@pytest.mark.parametrize("prefix", ["l'", "l’", "L’", ""])
@pytest.mark.parametrize("short", [True, False])
def test_elision_preserves_exact_legal_anchor(prefix: str, short: bool) -> None:
    citation = "article 8.5 du Code civil"
    invoked = prefix + ("article 8.5" if short else citation)
    text = prefix + citation + " impose une preuve absolue."
    paragraph = IndexedParagraph(ordinal=2, text=text, region_start=17)
    excerpt = "La preuve peut être apportée."
    row = {
        "reference_id": "law-" + "a" * 64, "article": "8.5", "citation": citation,
        "region": paragraph.part, "draft_context": text, "draft_context_truncated": False,
        "status": "FAIL", "reason": "quotation_absent_from_corpus_article_text",
        "corpus_version": "v1", "article_excerpt": excerpt, "article_excerpt_truncated": False,
        "source_sha256": sha256(excerpt.encode()).hexdigest(),
    }
    for shift in (0, 1):
        start = 17 + len(prefix) + shift
        frozen = {**row, "start": start, "end": start + len(citation)}
        ctx, eligibility = resolve_claim_tier1_context(
            paragraph=paragraph, claim_start=0, claim_end=len(text), invoked_reference_raw=invoked,
            frozen_report={"legal_check": {"corpus_pack_sha256": "b" * 64, "rows": [frozen]}},
        )
        assert ctx and ctx["tier1_override_permitted"] is False
        if shift:
            assert eligibility == "blocked_no_verified_source"
        else:
            assert ctx["tier1_status"] == "FAIL" and ctx["tier1_rejected_must_remain_visible"]
            assert eligibility == "eligible_on_selection"


@pytest.mark.parametrize("clause", [
    "En vertu de l'article 7.1 du contrat cadre (Voir Pièce 1, PDF p. 27), la résiliation est acquise.",
    "En vertu de l’article 7.1 du contrat cadre, le paiement est dû.",
    "Krachtens artikel 7.1 van de raamovereenkomst (Zie Stuk 1, PDF p. 27), is betaling vereist.",
    "article 7.1 du contrat cadre (Voir Pièce 1, PDF p. 27)",
    "artikel 7.1 van de raamovereenkomst (Zie Stuk 1, PDF p. 27)",
])
def test_contract_clause_keeps_neighboring_statute(clause: str) -> None:
    assert not check_legal_references(clause, [], {}, strict=True, v3=True, authority=True)
    assert len(check_legal_references(clause + ". Article 8.5 du Code civil", [], {}, strict=True)) == 1


@pytest.mark.parametrize(("text", "count"), [
    ("Stuk 2, PDF p. 27 vermeldt bijlage nr. 2", 1),
    ("Stuk 2 vermeldt bijlage nr. 2, bundel p. 16", 2),
    ("Stuk 2 vermeldt bijlage nr. 2, printed p. iv", 2),
    ("Stuk 2 vermeldt bijlage nr. 2 (blz. XII)", 2),
    ("Stuk 2 vermeldt bijlage nr. 2, p. vii", 2),
    ("bijlage nr. 2", 1),
    ("Stuk 2 en bijlage nr. 2", 2),
    ("Stuk 2 vermeldt bijlage nr. 3", 2),
    ("Stuk 2. Bijlage nr. 2", 2),
    ("Stuk 2. bijlage nr. 2", 2),
    ("Stuk 2 alsook bijlage nr. 2", 2),
    ("Stuk 2 vermeldt bijlage nr. 2, PDF p. 4", 2),
])
def test_qualified_dutch_annex(text: str, count: int) -> None:
    refs = detect_exhibit_references(text, region="word/document.xml")
    assert len(refs) == count
    assert all(text[r.start:r.end] == r.raw for r in refs)


def test_contract_does_not_hide_other_authority_cues() -> None:
    text = "En vertu de l’article 7.1 du contrat cadre, la loi impose une notification."
    rows = check_legal_references(text, [], {}, strict=True, v3=True, authority=True)
    assert len(rows) == 1 and rows[0].start == text.index("la loi")
