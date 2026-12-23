"""Only independent, correctly located POST + GET pairs may supply statutory observations."""
from copy import deepcopy

import pytest

from scripts.browser_review_metrics import independent_reports, statutory_occurrences

BASE = "https://local/v2/matters/case/briefs/brief/dossier"
SNAP = "0"*64
DERIVED = "1"*64
ORIGINAL = "2"*64


def bodies():
    r = {"reference_id": "law-1", "region": "word/body[0]", "start": 2, "end": 18, "status": "FAIL",
         "reason": "quote mismatch", "article": "8.5", "corpus_version": "v1", "source_sha256": DERIVED}
    body = {"case_id": "case", "brief_id": "brief", "snapshot_hash": SNAP, "findings": [],
            "legal_check": {"corpus_pack_sha256": "f"*64, "rows": [r]}}
    return ("POST", BASE + "/checks", body), ("GET", f"{BASE}?snapshot_hash={SNAP}", deepcopy(body))


def test_pre_provenance_row_and_edition_bound_row_both_supported():
    post, get = bodies()
    assert independent_reports([post, get], "case", "brief", SNAP) is get[2]
    for event in [post, get]:
        event[2]["legal_check"]["rows"][0]["edition_source"] = {
            "article": "8.5", "edition": "v1", "original_sha256": ORIGINAL, "derived_sha256": DERIVED}
    assert statutory_occurrences(independent_reports([post, get], "case", "brief", SNAP))
    for event in [post, get]:
        event[2]["legal_check"]["rows"][0]["edition_source"]["derived_sha256"] = ORIGINAL
    with pytest.raises(ValueError, match="binding"):
        independent_reports([post, get], "case", "brief", SNAP)


def test_one_sided_stale_wrong_verb_duplicate_and_post_get_law_drift_all_rejected():
    post, get = bodies()
    for observations in ([post], [get], [get, get], [post, post, get],
                         [post, ("GET", BASE + "?snapshot_hash=other", get[2])],
                         [post, ("GET", BASE, get[2])], [post, ("POST", get[1], get[2])],
                         [post, ("GET", get[1], {**get[2], "brief_id": "other"})]):
        with pytest.raises(ValueError):
            independent_reports(observations, "case", "brief", SNAP)
    get[2]["legal_check"]["rows"][0]["start"] += 1
    with pytest.raises(ValueError, match="discrepancy"):
        independent_reports([post, get], "case", "brief", SNAP)


def test_no_locator_means_missing_measurement_not_zero_citations():
    post, get = bodies()
    for event in (post, get):
        event[2]["legal_check"]["rows"][0].pop("start")
    with pytest.raises(ValueError, match="locator"):
        independent_reports([post, get], "case", "brief", SNAP)

def test_two_frozen_reports_bind_the_same_unassessed_locations_without_inventing_a_source():
    from application.litigation.dossier_legal_check import build_dossier_legal_check
    post, get = bodies()
    check = build_dossier_legal_check({"word/document.xml": "Artikel 8.999 BW."}, None)
    for result in (post, get):
        result[2]["legal_check"] = deepcopy(check)
    rows = statutory_occurrences(independent_reports([post, get], "case", "brief", SNAP))
    assert len(rows) == 1 and rows[0][4:7] == ("8.999", "UNASSESSED", "draft_syntax_only")
    get[2]["legal_check"]["unassessed_article_inventory"]["locations"] = []
    with pytest.raises(ValueError, match="discrepancy"):
        independent_reports([post, get], "case", "brief", SNAP)
