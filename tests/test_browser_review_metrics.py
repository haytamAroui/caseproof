import pytest

from scripts.browser_review_metrics import disposition, exhibit_pages, initial_report, report_path


def test_readback_only_after_other_language_and_recheck() -> None:
    assert report_path("https://local/v2/matters/nl/briefs/b/dossier?snapshot_hash=original")
    assert report_path("/dossier/checks")
    assert not report_path("/dossier/reviews")
    data = {
        "case_id": "nl", "brief_id": "b", "snapshot_hash": "original",
        "findings": [
            {"literal": "Stuk 1", "pdf_page": 27},
            {"literal": "Stuk 2", "requested_page": {"label": "999"}, "pdf_page": None},
            {"finding_kind": "legal"},
        ],
        "legal_check": {"rows": [{"article": "8.5", "status": "FAIL"}]},
    }
    unrelated = [{**data, "case_id": "fr"}, {**data, "snapshot_hash": "corrected"}]
    with pytest.raises(ValueError, match="metrics unavailable"):
        initial_report(unrelated, "nl", "b", "original")
    report = initial_report([*unrelated, data], "nl", "b", "original")
    assert exhibit_pages(report) == [(27, None), (None, "999")]


def test_advisory_dispositions_never_inferred_from_empty_payloads() -> None:
    advice = {"disposition": "possible_overstatement"}
    assert disposition({"advisory": {"state": "advisory_only", "advisory": advice}}) == advice["disposition"]
    assert disposition({"advisory": {"state": "advisory_only", **advice}}) == advice["disposition"]
    with pytest.raises(ValueError):
        disposition({"advisory": {"state": "not_evaluated"}})
