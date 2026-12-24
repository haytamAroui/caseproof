"""Conservative reference correspondence never transfers human review."""
from __future__ import annotations

import pytest

from application.litigation.finding_drift import explain_finding_drift


def finding(ref: str, literal: str, start: int, **changes: object) -> dict:
    return {
        'reference_id': ref, 'literal': literal, 'region': 'body.p1',
        'offsets': {'start': start, 'end': start + len(literal)},
        'identity': 'resolved', 'page_mapping': 'mapped', 'pdf_page': 1,
        'version_id': 'exhibit-1', 'source_sha256': '1' * 64,
        'fidelity': 'exact_match', 'support': 'not_assessed',
        **changes,
    }


def report(brief: str, digest: str, findings: list[dict]) -> dict:
    return {'schema': 'caseproof-dossier-v1', 'case_id': 'case-1',
            'brief_id': brief, 'snapshot_hash': digest, 'findings': findings}


def compare(old: list[dict], new: list[dict]) -> dict:
    return explain_finding_drift(report('old', 'a' * 64, old),
                                 report('new', 'b' * 64, new))


def test_same_literal_exact_anchor_reports_source_and_page_drift():
    outcome = compare([finding('ref-1', 'Stuk 1', 4)],
                      [finding('ref-9', 'Stuk 1', 4, version_id='exhibit-2',
                               pdf_page=3)])
    row = outcome['rows'][0]
    assert row['status'] == 'changed'
    assert 'source_version_changed' in row['reasons']
    assert 'physical_page_changed' in row['reasons']
    assert row['review_transfer'] == outcome['review_transfer'] == 'never'


def test_renumbered_reference_is_uncertain_not_automatically_approved():
    outcome = compare([finding('ref-1', 'Pièce 1', 0)],
                      [finding('ref-1', 'Pièce 2', 0)])
    assert outcome['rows'][0]['status'] == 'uncertain'
    assert 'literal_changed_possible_renumbering_or_replacement' in outcome['rows'][0]['reasons']


def test_missing_and_duplicate_anchors_do_not_guess_correspondence():
    old = [finding('ref-1', 'Stuk 1', 0)]
    new = [finding('ref-2', 'Stuk 1', 4), finding('ref-3', 'Stuk 2', 4)]
    outcome = compare(old, new)
    assert outcome['rows'][0]['status'] == 'removed'
    assert all(row['review_transfer'] == 'never' for row in outcome['rows'])
    assert any(row['status'] == 'uncertain' for row in outcome['rows'][1:])


def test_mismatched_matter_refuses_comparison():
    a = report('old', 'a' * 64, [])
    b = report('new', 'b' * 64, [])
    b['case_id'] = 'different-matter'
    with pytest.raises(ValueError, match='incompatible'):
        explain_finding_drift(a, b)


def _exhibit(document: str, version: str, digest: str = '1') -> dict:
    return {'role': 'exhibit', 'document_id': document, 'version_id': version,
            'sha256': digest * 64, 'filename': 'Contract.pdf'}


def test_exhibit_change_is_visible_without_references_or_draft_change():
    old = report('same-word', 'a' * 64, []) | {'sources': [_exhibit('doc', 'first')]}
    new = report('same-word', 'b' * 64, []) | {'sources': [_exhibit('doc', 'second')]}
    result = explain_finding_drift(old, new)
    assert result['rows'] == []
    assert result['review_transfer'] == 'never'
    assert result['exhibit_changes'] == {
        'status': 'compared',
        'items': [{'status': 'changed', 'previous_version_id': 'first', 'current_version_id': 'second',
                   'previous_filename': 'Contract.pdf', 'current_filename': 'Contract.pdf'}],
    }


def test_identical_filenames_do_not_link_different_documents():
    old = report('word', 'a' * 64, []) | {'sources': [_exhibit('first', 'a')]}
    new = report('word', 'b' * 64, []) | {'sources': [_exhibit('second', 'b')]}
    changes = explain_finding_drift(old, new)['exhibit_changes']
    assert changes['status'] == 'compared'
    assert [row['status'] for row in changes['items']] == ['removed', 'added']


def test_incomplete_or_ambiguous_manifest_does_not_assert_unchanged():
    old = report('word', 'a' * 64, []) | {'sources': [_exhibit('doc', 'first')]}
    new = report('word', 'b' * 64, []) | {'sources': [_exhibit('doc', 'second'), _exhibit('doc', 'third')]}
    assert explain_finding_drift(old, new)['exhibit_changes'] == {'status': 'unavailable', 'items': []}
    assert explain_finding_drift(old, report('word', 'b' * 64, []))['exhibit_changes']['status'] == 'unavailable'
    assert explain_finding_drift(old, old)['exhibit_changes'] == {'status': 'compared', 'items': []}


@pytest.mark.parametrize(("changes", "reason"), [
    ({"source_sha256": "2" * 64}, "source_content_changed"),
    ({"printed_page": 17, "bundle_page": 25}, "printed_page_changed"),
    ({"page_spaces": {"printed": "2b"}}, "evidence_metadata_changed"),
    ({"legal_corpus_version": "edition-new"}, "legal_result_or_edition_changed"),
    ({"legal_corpus_text_sha256": "4" * 64}, "legal_result_or_edition_changed"),
])
def test_unchanged_id_and_dimensions_cannot_hide_new_evidence(changes, reason):
    result = compare([finding('same', 'Pièce 1', 0)], [finding('same', 'Pièce 1', 0, **changes)])
    assert result['rows'][0]['status'] == 'changed'
    assert reason in result['rows'][0]['reasons']
