"""The scoped-tenant seed must be reversible and must refuse anything it cannot reverse."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.dev_scoped_tenant import (
    MARKER,
    ScopedTenantError,
    cleanup_requests,
    load_receipt,
    main,
    seed_requests,
)

RUN = "9a0b1c2d-0000-4000-8000-000000000001"
ORG = "9a0b1c2d-0000-4000-8000-000000000002"
CASE = "9a0b1c2d-0000-4000-8000-000000000003"
REVIEWER = "9a0b1c2d-0000-4000-8000-000000000004"
SECOND = "9a0b1c2d-0000-4000-8000-000000000005"


def test_seed_creates_org_members_case_and_grant_in_that_order():
    paths = [r.path for r in seed_requests(run_id=RUN, org_id=ORG, case_id=CASE,
                                           reviewer=REVIEWER, second=SECOND)]
    assert paths == ["/rest/v1/organizations", "/rest/v1/organization_members",
                     "/rest/v1/cases", "/rest/v1/_m1_matter_grants"]


def test_only_the_reviewer_carries_draft_edit():
    members = seed_requests(run_id=RUN, org_id=ORG, case_id=CASE, reviewer=REVIEWER,
                            second=SECOND)[1].body
    by_user = {row["user_id"]: row["actions"] for row in members}
    assert "draft:edit" in by_user[REVIEWER]
    assert "draft:edit" not in by_user[SECOND]


def test_cleanup_deletes_children_before_the_org():
    receipt = {"run_id": RUN, "marker": f"{MARKER} {RUN}", "org_id": ORG, "case_id": CASE,
               "reviewer_id": REVIEWER, "second_id": SECOND}
    paths = [r.path for r in cleanup_requests(receipt)]
    assert paths[0].startswith("/rest/v1/_m2_brief_references")
    assert paths[-1].startswith("/rest/v1/organizations")
    assert all(r.method == "DELETE" for r in cleanup_requests(receipt))
    order = [p.split("?")[0].rsplit("/", 1)[-1] for p in paths]
    for child, parent in (("_m2_brief_versions", "documents"),
                          ("document_versions", "documents"),
                          ("documents", "cases"),
                          ("_m1_matter_grants", "cases"),
                          ("cases", "organization_members")):
        assert order.index(child) < order.index(parent), (child, parent)


def test_a_missing_receipt_refuses_cleanup(tmp_path: Path):
    with pytest.raises(ScopedTenantError):
        load_receipt(tmp_path / "absent.json", run_id=RUN)


def test_a_receipt_for_another_run_or_marker_refuses(tmp_path: Path):
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps({"run_id": "other", "marker": f"{MARKER} {RUN}", "org_id": ORG,
                                "case_id": CASE, "reviewer_id": REVIEWER, "second_id": SECOND}))
    with pytest.raises(ScopedTenantError):
        load_receipt(path, run_id=RUN)
    path.write_text(json.dumps({"run_id": RUN, "marker": "something else", "org_id": ORG,
                                "case_id": CASE, "reviewer_id": REVIEWER, "second_id": SECOND}))
    with pytest.raises(ScopedTenantError):
        load_receipt(path, run_id=RUN)


def test_identical_identities_are_refused(tmp_path: Path):
    token = tmp_path / "token"
    token.write_text("unused-in-dry-run")
    with pytest.raises(ScopedTenantError):
        main([
            "--project-ref", "a" * 20, "--token-file", str(token),
            "--reviewer-id", REVIEWER, "--second-id", REVIEWER,
            "--receipt", str(tmp_path / "receipt.json"),
        ])


def test_dry_run_sends_nothing_and_writes_no_receipt(tmp_path: Path, capsys):
    token = tmp_path / "token"
    token.write_text("unused-in-dry-run")
    receipt = tmp_path / "receipt.json"
    code = main([
        "--project-ref", "a" * 20, "--token-file", str(token),
        "--reviewer-id", REVIEWER, "--second-id", SECOND, "--receipt", str(receipt),
    ])
    assert code == 0
    assert not receipt.exists()
    out = capsys.readouterr().out
    assert "dry run" in out and "/rest/v1/_m1_matter_grants" in out
