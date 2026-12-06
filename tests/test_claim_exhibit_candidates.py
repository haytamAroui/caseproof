from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from application.litigation.claim_exhibit_candidates import (
    MAX_PAGES,
    ExhibitPage,
    search_exhibit_passages,
)


@pytest.mark.parametrize(("draft", "distractor", "relevant"), [
    (
        "Le contrat CT-2026-041 a été signé par le fournisseur.",
        "Le contrat CT-2026-042 a été signé par le fournisseur.",
        "Le contrat CT-2026-041 a été envoyé pour signature.",
    ),
    (
        "De leverancier ondertekende overeenkomst CT-2026-041.",
        "De leverancier ondertekende overeenkomst CT-2026-042.",
        "Overeenkomst CT-2026-041 werd ter ondertekening verzonden.",
    ),
])
def test_distinguishes_lookalike_but_does_not_conclude_support(
    draft: str, distractor: str, relevant: str
) -> None:
    layer = f"Intro.   {relevant}\nAnnexe"
    match = search_exhibit_passages(draft, [
        ExhibitPage("other", "a" * 64, 1, distractor),
        ExhibitPage("relevant", "b" * 64, 3, layer),
    ])
    assert match.status == "candidates"
    assert match.searched_pages == 2 and not match.partial
    (lead,) = match.leads
    assert (lead.version_id, lead.original_sha256, lead.pdf_page) == ("relevant", "b" * 64, 3)
    assert layer[lead.start:lead.end] == lead.excerpt == relevant
    assert lead.page_text_sha256 == hashlib.sha256(layer.encode()).hexdigest()


def test_never_confuses_unavailable_or_unsearched_with_no_match() -> None:
    page = ExhibitPage("v1", "a" * 64, 1, "Contrat CT-2026-042.")
    assert search_exhibit_passages("Signé le 3 novembre.", [page]).status == "needs_search_identifier"
    assert search_exhibit_passages("Contrat CT-2026-041", [page]).status == "none_found"
    assert search_exhibit_passages("Contrat CT-2026-041", [replace(page, text=None)]).status == "incomplete"
    assert search_exhibit_passages("Contrat CT-2026-041", [page], scope_partial=True).partial
    result = search_exhibit_passages(
        "Contrat CT-2026-041", (replace(page, pdf_page=i + 1) for i in range(MAX_PAGES + 1))
    )
    assert result.status == "incomplete" and result.searched_pages == MAX_PAGES


@pytest.mark.parametrize(("claim", "routing", "signed", "conflict"), [
    (
        "Le fournisseur a signé le contrat CT-2026-041.",
        "Journal : référence de routage CT-2026-041.",
        "Copie signée du contrat CT-2026-041 par le fournisseur.",
        "Le fournisseur conteste avoir signé le contrat CT-2026-041.",
    ),
    (
        "De leverancier ondertekende overeenkomst CT-2026-041.",
        "Logboek: routeringsreferentie CT-2026-041.",
        "Door de leverancier ondertekend exemplaar van overeenkomst CT-2026-041.",
        "De leverancier betwist de ondertekening van overeenkomst CT-2026-041.",
    ),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_same_identifier_keeps_distinct_exhibits_ahead_of_repeat_mentions(
    claim: str, routing: str, signed: str, conflict: str, reverse: bool,
) -> None:
    pages = [
        ExhibitPage("routing", "a" * 64, 1, "\n".join([routing] * 8)),
        ExhibitPage("signed", "b" * 64, 3, signed),
        ExhibitPage("conflict", "c" * 64, 2, conflict),
    ]
    result = search_exhibit_passages(claim, pages[::-1] if reverse else pages)
    assert result.status == "candidates" and result.partial
    assert result.searched_pages == 3 and len(result.leads) == 8
    assert {lead.version_id: lead.excerpt for lead in result.leads[:3]} == {
        "routing": routing, "signed": signed, "conflict": conflict,
    }


def test_replacement_does_not_inherit_anchor_and_invalid_inputs_fail_closed() -> None:
    page = ExhibitPage("v1", "a" * 64, 1, "Le contrat CT-2026-041 est signé.")
    replacement = replace(page, version_id="v2", original_sha256="b" * 64)
    (old,) = search_exhibit_passages("CT-2026-041", [page]).leads
    (new,) = search_exhibit_passages("CT-2026-041", [replacement]).leads
    assert old != new and old.page_text_sha256 == new.page_text_sha256
    with pytest.raises(ValueError, match="duplicate"):
        search_exhibit_passages("CT-2026-041", [page, page])
    with pytest.raises(ValueError, match="unbound"):
        search_exhibit_passages("CT-2026-041", [replace(page, original_sha256="invalid")])


@pytest.mark.parametrize(("draft", "quote", "different"), [
    ("Le fournisseur indique : \u00ab la livraison aura lieu apr\u00e8s r\u00e9ception du bon \u00bb.",
     "la livraison aura lieu apr\u00e8s r\u00e9ception du bon",
     "la livraison aura lieu avant r\u00e9ception du bon"),
    ('De leverancier schrijft: "de goederen worden pas na bevestiging geleverd".',
     "de goederen worden pas na bevestiging geleverd",
     "de goederen worden onmiddellijk na bevestiging geleverd"),
])
def test_literal_quote_without_id_finds_only_exact_exhibit_span(draft: str, quote: str, different: str) -> None:
    layer = f"Explication.   {quote}.\nNote"
    result = search_exhibit_passages(draft, [
        ExhibitPage("different", "a" * 64, 1, different),
        ExhibitPage("matched", "b" * 64, 4, layer),
    ])
    assert result.status == "candidates"
    (lead,) = result.leads
    assert (lead.version_id, lead.pdf_page) == ("matched", 4)
    assert quote in lead.excerpt and layer[lead.start:lead.end] == lead.excerpt
    assert search_exhibit_passages(draft, [
        ExhibitPage("other", "c" * 64, 1, quote + "suffix"),
    ]).status == "none_found"
    assert search_exhibit_passages(draft, [ExhibitPage("scan", "c" * 64, 1, None)]).status == "incomplete"
    assert search_exhibit_passages(f'{draft} "autre formulation compl\u00e8te de cette clause"', ()).status == (
        "needs_search_identifier"
    )


def test_literal_quote_never_overrides_an_explicit_reference_or_searches_numbers_alone() -> None:
    quote = "de goederen worden pas na bevestiging geleverd"
    layer = ExhibitPage("src", "a" * 64, 7, quote)
    assert search_exhibit_passages(f'BF-2026-88: "{quote}"', [layer]).status == "none_found"
    assert search_exhibit_passages('"2026 10 03 en 1.250 euro"', [layer]).status == "needs_search_identifier"


@pytest.mark.parametrize(("draft", "relevant", "wrong_kind", "nearby"), [
    (
        "Le client a réglé la facture n° 006517.",
        "Factuur nr. 006517 werd uitsluitend ter goedkeuring doorgestuurd.",
        "Bestelnummer: 006517 werd door beide partijen bevestigd.",
        "Factuurnummer: 006518 werd betaald.",
    ),
    (
        "De leverancier bevestigde bestelbonnummer 004818.",
        "Le bon de commande numéro 004818 est encore au statut brouillon.",
        "La facture n° 004818 est déjà réglée.",
        "La commande n° 04818 est encore au statut brouillon.",
    ),
])
def test_named_document_numbers_find_reworded_passage_without_aliasing_other_documents(
    draft: str, relevant: str, wrong_kind: str, nearby: str,
) -> None:
    result = search_exhibit_passages(draft, [
        ExhibitPage("bare", "a" * 64, 1, "Le montant de 006517 euros a été réglé."),
        ExhibitPage("nearby", "b" * 64, 1, nearby),
        ExhibitPage("wrong-kind", "c" * 64, 1, wrong_kind),
        ExhibitPage("expected", "d" * 64, 3, f"Note.   {relevant}"),
    ])
    assert result.status == "candidates"
    (lead,) = result.leads
    assert (lead.version_id, lead.pdf_page, lead.excerpt) == ("expected", 3, relevant)


@pytest.mark.parametrize("text", [
    "Facture n° 2026.", "Facture n° 202612/06.", "Facture n° 65178,50 EUR.",
    "Facture n° 65178 €.", "Facture n° 65178 901.", "Facture 65178 a été réglée.",
    "Bestelnummer 202612-06 werd bevestigd.",
])
def test_bare_amount_dates_or_substrings_never_trigger_typed_document_search(text: str) -> None:
    assert search_exhibit_passages(text, ()).status == "needs_search_identifier"
