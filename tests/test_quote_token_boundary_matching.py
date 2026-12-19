"""A quotation must match the page's characters, not its spacing.

The NL live case: every visual region agreed, yet the citation was quote_not_found
because the quotation as stored in the brief and the page's own extracted text did
not agree on a token boundary (a non-breaking space and a space before a colon).
Spacing is a token boundary; a changed letter, digit or separator is not.
"""
from __future__ import annotations

from hashlib import sha256

from application.litigation.brief_checks import (
    CitationCheckState,
    DraftReference,
    VersionedBrief,
    check_brief_references,
)
from application.litigation.library import EvidencePreview, EvidenceRow
from application.litigation.quote_matching import quote_occurrences
from domains.disputes.exhibits import ExhibitEntry, ExhibitPage, ExhibitRegister

QUOTE = "Totaal te betalen: 1.200,00 EUR."


def test_quote_matches_across_a_non_breaking_space():
    page = "Totaal te\u00a0betalen: 1.200,00 EUR."
    found = quote_occurrences(page, QUOTE)
    assert found == [(0, len(page))]
    assert page[slice(*found[0])] == page


def test_quote_matches_a_space_before_the_colon_on_either_side():
    spaced_page = "Totaal te betalen : 1.200,00 EUR."
    assert quote_occurrences(spaced_page, QUOTE) == [(0, len(spaced_page))]
    assert quote_occurrences("Totaal te betalen: 1.200,00 EUR.", "Totaal te betalen : 1.200,00 EUR.") == [
        (0, len("Totaal te betalen: 1.200,00 EUR."))
    ]


def test_quote_matches_across_a_line_break():
    page = "Totaal te betalen:\n1.200,00 EUR."
    found = quote_occurrences(page, QUOTE)
    assert found and page[slice(*found[0])].replace("\n", " ") == QUOTE


def test_a_changed_digit_does_not_match():
    assert quote_occurrences("Totaal te betalen: 1.900,00 EUR.", QUOTE) == []


def test_a_changed_decimal_separator_does_not_match():
    assert quote_occurrences("Totaal te betalen: 1.200.00 EUR.", QUOTE) == []


def test_a_changed_word_does_not_match():
    assert quote_occurrences("Totaal te betalen: 1.200,00 USD.", QUOTE) == []


def _rig(quote: str, page_text: str):
    row = EvidenceRow("src-1", "doc-1", "version-1", sha256(b"original").hexdigest(),
                      "application/pdf", "ready", "pdf-v1", "rep-1", (), ())
    preview = EvidencePreview(row, page_text, ((0, len(page_text), "pdf-page-0", 0),))
    entry = ExhibitEntry("ex-1", "Pièce 1", (ExhibitPage("src-1", "version-1", 1),),
                         ("Stuk 1",), confirmed=True)
    register = ExhibitRegister(4, (entry,))
    reference = DraftReference("ref-1", "Stuk 1", quote, 1)
    brief = VersionedBrief("case-a", "brief-v1", sha256(b"brief").hexdigest(), (reference,))
    return check_brief_references(brief=brief, register=register, previews=(preview,),
                                  authorized_case_id="case-a", authorized_register_revision=4)


def test_the_nl_page_matches_although_its_spacing_differs():
    report = _rig("Totaal te betalen : 1.200,00 EUR.", "Totaal te betalen: 1.200,00 EUR.")
    observation = report.observations[0]
    assert observation.state is CitationCheckState.EXACT_MATCH
    assert (observation.text_start, observation.text_end) == (0, len("Totaal te betalen: 1.200,00 EUR."))
    assert report.exact_count == 1


def test_a_page_with_a_different_amount_stays_quote_not_found():
    report = _rig(QUOTE, "Totaal te betalen: 1.900,00 EUR.")
    assert report.observations[0].state is CitationCheckState.QUOTE_NOT_FOUND
    assert report.mismatch_count == 1


def test_the_dossier_literal_assessment_uses_the_same_matcher():
    from application.litigation.dossier_contracts import assess_fidelity

    finding = {"quoted_text": QUOTE, "translation_review_required": False,
               "visual_assessment": {"state": "not_assessed", "reason": "uncalibrated_agreement"},
               "fidelity": "not_assessed"}
    assess_fidelity(finding, {"layer_text": "Totaal te betalen : 1.200,00 EUR."})
    assert finding["literal_assessment"]["state"] == "exact_match"
    assert finding["fidelity"] == "exact_match"

    changed = {"quoted_text": "Totaal te betalen: 1.900,00 EUR.", "translation_review_required": False,
               "visual_assessment": {"state": "not_assessed", "reason": "uncalibrated_agreement"},
               "fidelity": "not_assessed"}
    assess_fidelity(changed, {"layer_text": "Totaal te betalen : 1.200,00 EUR."})
    assert changed["literal_assessment"]["state"] == "quote_not_found"
    assert changed["fidelity"] == "quote_not_found"

    doubled = {"quoted_text": QUOTE, "translation_review_required": False,
               "visual_assessment": {"state": "not_assessed", "reason": "uncalibrated_agreement"},
               "fidelity": "not_assessed"}
    assess_fidelity(doubled, {"layer_text": QUOTE + " " + QUOTE})
    assert doubled["literal_assessment"]["state"] == "multiple_matches"


def test_a_layer_that_differs_only_by_a_folded_character_now_matches():
    """The live NL shape: the region selection found the quote, the raw find did not.

    ``select_visual_assessment`` normalises the page text before it looks for the
    quotation, so it selected agreeing regions. ``assess_fidelity`` searched the raw
    string, so the same quotation was reported missing. The two must not disagree.
    """
    from application.litigation.dossier_contracts import assess_fidelity
    from application.litigation.regional_fidelity import select_visual_assessment

    for folded in ("Totaal te\u00a0betalen: 1.200,00 EUR.",          # non-breaking space
                   "Totaal te betalen: 1.200,00\u00a0EUR.",          # non-breaking space
                   "Totaal te betalen:\u20091.200,00 EUR."):         # thin space
        page = {"layer_text": "PIECE A / STUK A - 2 " + folded,
                "regions": [{"region_id": "r1", "text_start": 0, "text_end": len("PIECE A / STUK A - 2 " + folded),
                             "state": "not_assessed", "extracted_text": folded}],
                "vector_geometry_supported": True}
        assert select_visual_assessment(page, QUOTE)["state"] == "not_assessed"
        # The raw search the engine used before this fix fails on the same inputs.
        assert page["layer_text"].find(QUOTE) < 0
        finding = {"quoted_text": QUOTE, "translation_review_required": False,
                   "visual_assessment": {"state": "not_assessed", "reason": "uncalibrated_agreement"},
                   "fidelity": "not_assessed"}
        assess_fidelity(finding, page)
        assert finding["literal_assessment"]["state"] == "exact_match"
        assert finding["fidelity"] == "exact_match"
        found = quote_occurrences(page["layer_text"], QUOTE)
        assert found and page["layer_text"][slice(*found[0])] == folded


def test_a_decomposed_accent_in_the_layer_matches_a_composed_quotation():
    assert quote_occurrences("Total du\u0302 : 1.200,00 EUR.", "Total dû : 1.200,00 EUR.")
    assert quote_occurrences("Total dû : 1.200,00 EUR.", "Total dû : 1.200,00 EUR.") == [(0, 24)]

def test_quote_end_keeps_the_entire_raw_accent_cluster():
    source = "Total du\u0302"
    assert quote_occurrences(source, "d\u00fb") == [(6, len(source))]
    assert source[slice(*quote_occurrences(source, "d\u00fb")[0])] == "du\u0302"
    assert quote_occurrences(source, "du") == []


def test_a_partial_expanded_ligature_is_not_a_raw_quote():
    assert quote_occurrences("\ufb01", "fi") == [(0, 1)]
    assert quote_occurrences("\ufb01", "f") == []
    assert quote_occurrences("\ufb01", "i") == []
