import copy
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest

from application.litigation.content_release import ContentRelease
from application.litigation.legal_model_review import (
    accept_legal_review_candidate,
    prepare_legal_review_input,
)


def fixture():
    now = datetime.now(UTC)
    source = "The judge may grant an extension."
    report = {
        "case_id": "case",
        "brief_id": "brief",
        "snapshot_hash": "a" * 64,
        "legal_check": {
            "corpus_pack_sha256": "b" * 64,
            "rows": [
                {
                    "reference_id": "law-1",
                    "draft_context": "The judge must grant an extension.",
                    "draft_context_truncated": False,
                    "article_excerpt": source,
                    "article_excerpt_truncated": False,
                    "source_sha256": sha256(source.encode()).hexdigest(),
                }
            ],
        },
        "human_decisions": [{"decision": "CONFIRMED_QUALIFIED"}],
    }
    grant = ContentRelease(
        "case",
        "brief",
        "a" * 64,
        "approved-destination",
        sha256(b"bearer").hexdigest(),
        now + timedelta(seconds=30),
        reference_id="law-1",
    )
    return report, {
        "report": report,
        "reference_id": "law-1",
        "bearer": "bearer",
        "release": grant,
        "destination": "approved-destination",
        "now": now,
    }


def test_bound_model_candidate_cannot_be_a_durable_decision() -> None:
    report, args = fixture()
    before = copy.deepcopy(report)
    context = prepare_legal_review_input(**args)
    assert set(context.provider_payload()) == {"draft_context", "article_text"}
    draft = context.draft_context
    draft_span = {"start": 0, "end": len(draft), "quote": draft}
    result = accept_legal_review_candidate(
        context,
        {
            "draft_span": draft_span,
            "source_span": {"start": 10, "end": 13, "quote": "may"},
            "disposition": "possible_overstatement",
        },
    )
    assert result["snapshot_hash"] == report["snapshot_hash"]
    assert result["legal_support_verified"] is result["release_authorized"] is False
    assert report == before
    for changes in (
        {"approval": True},
        {"draft_span": {"start": 10, "end": 14, "quote": "must"}},
        {"disposition": "supported"},
        {"disposition": "insufficient_context"},
        {"source_span": {"start": 10, "end": 14, "quote": "must"}},
    ):
        with pytest.raises(ValueError):
            accept_legal_review_candidate(
                context,
                {
                    "draft_span": draft_span,
                    "source_span": {"start": 10, "end": 13, "quote": "may"},
                    "disposition": "possible_overstatement",
                    **changes,
                },
            )


@pytest.mark.parametrize("legal", [None, [], {"rows": {}}, {"rows": [None]}])
def test_malformed_frozen_table_fails_closed(legal) -> None:
    report, args = fixture()
    report["legal_check"] = legal
    with pytest.raises(ValueError, match="invalid frozen legal reference table"):
        prepare_legal_review_input(**args)


@pytest.mark.parametrize("field", ["draft_context", "article_excerpt"])
def test_whitespace_only_input_is_not_sent(field) -> None:
    report, args = fixture()
    row = report["legal_check"]["rows"][0]
    row[field] = "   "
    if field == "article_excerpt":
        row["source_sha256"] = sha256(b"   ").hexdigest()
    with pytest.raises(ValueError, match="pinned full source"):
        prepare_legal_review_input(**args)


def test_release_is_destination_bound_and_cut_off_source_is_not_sent() -> None:
    report, args = fixture()
    for changes in ({"destination": "other"}, {"bearer": "other"}, {"reference_id": "law-2"}):
        with pytest.raises(ValueError):
            prepare_legal_review_input(**(args | changes))
    report["legal_check"]["rows"][0]["article_excerpt_truncated"] = True
    with pytest.raises(ValueError):
        prepare_legal_review_input(**args)


@pytest.mark.parametrize("flag_present", [True, False])
def test_clipped_and_unmarked_snapshots_cannot_be_sent(flag_present: bool) -> None:
    report, args = fixture()
    row = report["legal_check"]["rows"][0]
    if flag_present:
        row["draft_context_truncated"] = True
    else:
        row.pop("draft_context_truncated")
    with pytest.raises(ValueError, match="complete draft passage"):
        prepare_legal_review_input(**args)
