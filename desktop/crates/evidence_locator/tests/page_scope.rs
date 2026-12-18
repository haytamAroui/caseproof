//! Page-scope tests with an inline bundle.
//!
//! The fixture bundle is built by the Python engine projection, so it cannot
//! easily express a quote that repeats on a different page. These tests build a
//! small bundle by hand to pin the property that matters: a locator that reports
//! a page must search only that page. A quote repeated elsewhere in the same
//! document is not an ambiguity on the page it was mapped to, and a context that
//! belongs to another page must not be located on the mapped one.

use caseproof_evidence_locator::{locate_all, parse_bundle, LocationState, Note};
use serde_json::json;

const QUOTE: &str = "Le preneur reconnaît avoir reçu les lieux en bon état.";
const CONTEXT_PAGE_1: &str =
    "Article 6. Le preneur reconnaît avoir reçu les lieux en bon état.\nFait à Liège.";
const CONTEXT_PAGE_2: &str =
    "Annexe. Le preneur reconnaît avoir reçu les lieux en bon état.\nSigné le 3 janvier 2026.";

fn bundle_json(page_1: &str, page_2: &str, pdf_page: u32, context: &str) -> String {
    let page_texts = [page_1, page_2];
    let source_sha = "0".repeat(64);
    let finding = json!({
        "reference_id": "ref-0000",
        "version_id": "ver-1",
        "source_sha256": source_sha,
        "pdf_page": pdf_page,
        "quoted_text": QUOTE,
        "source_text_context": context,
        "source_text_context_partial": false,
        "literal_assessment": { "state": "exact_match" },
        "fidelity": "exact_match",
    });
    json!({
        "schema": "caseproof-desktop-bundle-v1",
        "dossier": {
            "schema": "caseproof-dossier-v1",
            "case_id": "case-page-scope",
            "brief_id": "brief-page-scope",
            "snapshot_hash": "1".repeat(64),
            "findings": [{
                "reference_id": "ref-0000",
                "literal": "pièce 1, p. 1",
                "identity": "resolved",
                "page_mapping": "mapped",
                "fidelity": "exact_match",
                "support": "not_assessed",
            }],
            "coverage": {},
        },
        "sources": [{
            "version_id": "ver-1",
            "reference_label": "Pièce 1",
            "document_id": "doc-1",
            "sha256": source_sha,
            "page_count": 2,
            "pages": [
                { "pdf_page": 1, "label": "p. 1", "text": page_texts[0] },
                { "pdf_page": 2, "label": "p. 2", "text": page_texts[1] },
            ],
            "representation": {
                "basis": "unicode_codepoint_zero_based_half_open",
                "text_sha256": "2".repeat(64),
                "page_separator": "\n\n",
            },
        }],
        "findings": [finding],
        "engine_bindings": [],
    })
    .to_string()
}

#[test]
fn a_quote_repeated_on_another_page_is_still_unique_on_the_mapped_page() {
    // The same sentence sits on page 1 and page 2. The finding is mapped to page 1,
    // so the answer is that page's span, not an ambiguity across the document.
    let json = bundle_json(CONTEXT_PAGE_1, CONTEXT_PAGE_2, 1, CONTEXT_PAGE_1);
    let bundle = parse_bundle(&json).expect("inline bundle parses");
    let locations = locate_all(&bundle);
    let location = &locations[0];
    assert_eq!(location.state, LocationState::Located);
    assert_eq!(location.page, Some(1));
    let page_1 = &bundle.sources[0].pages[0].text;
    let start = location.start.expect("located") as usize;
    let located: String = page_1.chars().skip(start).take(QUOTE.chars().count()).collect();
    assert_eq!(located, QUOTE);
    assert_eq!(location.digest, Some(caseproof_evidence_locator::sha256_hex(QUOTE)));
}

#[test]
fn a_context_that_belongs_to_another_page_is_not_located_on_the_mapped_one() {
    let json = bundle_json(CONTEXT_PAGE_1, CONTEXT_PAGE_2, 1, CONTEXT_PAGE_2);
    let bundle = parse_bundle(&json).expect("inline bundle parses");
    let location = &locate_all(&bundle)[0];
    assert_eq!(
        location.state,
        LocationState::SourceUnavailable {
            reason: "context_not_on_page"
        },
        "a page-2 context must not be resolved against page 1"
    );
    assert!(location.notes.contains(&Note::ContextNotOnPage));
    assert_eq!(location.start, None);
}

#[test]
fn a_page_beyond_the_representation_is_refused() {
    let json = bundle_json(CONTEXT_PAGE_1, CONTEXT_PAGE_2, 3, CONTEXT_PAGE_1);
    let bundle = parse_bundle(&json).expect("inline bundle parses");
    let location = &locate_all(&bundle)[0];
    assert_eq!(
        location.state,
        LocationState::SourceUnavailable {
            reason: "page_out_of_range"
        }
    );
    assert!(location.notes.contains(&Note::PageOutOfRange));
}
