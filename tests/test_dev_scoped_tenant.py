"""The scoped-tenant seed must be reversible and must refuse anything it cannot reverse."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.dev_scoped_tenant import (
    MARKER,
    ScopedTenantError,
    cleanup_requests,
    cleanup_sql,
    documents_query,
    load_receipt,
    main,
    seed_requests,
    seed_sql,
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


DOC_A = "9a0b1c2d-0000-4000-8000-00000000000a"
DOC_B = "9a0b1c2d-0000-4000-8000-00000000000b"


def _receipt() -> dict:
    return {"run_id": RUN, "marker": f"{MARKER} {RUN}", "org_id": ORG, "case_id": CASE,
            "reviewer_id": REVIEWER, "second_id": SECOND}


def test_cleanup_deletes_children_before_the_org():
    receipt = _receipt()
    paths = [r.path for r in cleanup_requests(receipt, [DOC_A, DOC_B])]
    assert paths[0].startswith("/rest/v1/_m2_brief_references")
    assert paths[-1].startswith("/rest/v1/organizations")
    assert all(r.method == "DELETE" for r in cleanup_requests(receipt, [DOC_A, DOC_B]))
    order = [p.split("?")[0].rsplit("/", 1)[-1] for p in paths]
    for child, parent in (("_m2_brief_versions", "documents"),
                          ("document_versions", "documents"),
                          ("documents", "cases"),
                          ("_m1_matter_grants", "cases"),
                          ("cases", "organization_members")):
        assert order.index(child) < order.index(parent), (child, parent)


def test_document_versions_are_deleted_by_owned_document_ids_only():
    # document_versions has no case_id: filtering it by case is a refused request,
    # so the delete must name the documents read from this case and nothing else.
    versions = [
        r.path for r in cleanup_requests(_receipt(), [DOC_A, DOC_B])
        if "document_versions" in r.path
    ]
    assert versions == [
        f"/rest/v1/document_versions?org_id=eq.{ORG}&document_id=in.({DOC_A},{DOC_B})"
    ]
    assert documents_query(_receipt()).path == (
        f"/rest/v1/documents?select=id&org_id=eq.{ORG}&case_id=eq.{CASE}"
    )
    # A case with no documents never issues a filter the database would refuse.
    assert not [
        r.path for r in cleanup_requests(_receipt(), []) if "document_versions" in r.path
    ]


def test_cleanup_sql_scopes_versions_through_documents_and_refuses_rights_history():
    sql = cleanup_sql(_receipt())
    assert (
        f"delete from caseproof.document_versions where org_id = '{ORG}'"
        f" and document_id in (select id from caseproof.documents where org_id = '{ORG}'"
        f" and case_id = '{CASE}');"
    ) in sql
    # No statement filters document_versions by a column it does not have.
    assert f"delete from caseproof.document_versions where org_id = '{ORG}' and case_id" not in sql
    assert "source_rights_policies" in sql
    assert "cannot be removed by this path" in sql
    assert sql.strip().startswith("begin;") and sql.strip().endswith("commit;")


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
    assert "dry run" in out
    assert "insert into caseproof.organizations" in out
    assert "commit;" in out


def test_seed_sql_is_one_transaction_and_carries_both_grants():
    sql = seed_sql(run_id=RUN, org_id=ORG, case_id=CASE, reviewer=REVIEWER, second=SECOND)
    assert sql.startswith("begin;") and sql.rstrip().endswith("commit;")
    assert sql.count("insert into caseproof.") == 4
    assert "'draft:edit'" in sql


def test_cleanup_sql_deletes_children_before_cases_in_one_transaction():
    receipt = {"run_id": RUN, "marker": f"{MARKER} {RUN}", "org_id": ORG, "case_id": CASE,
               "reviewer_id": REVIEWER, "second_id": SECOND}
    sql = cleanup_sql(receipt)
    assert sql.startswith("begin;") and sql.rstrip().endswith("commit;")
    order = [line.split("caseproof.")[1].split(" ")[0] for line in sql.splitlines()
             if line.startswith("delete from caseproof.")]
    assert order[0] == "_m2_brief_references"
    assert order.index("_m2_brief_versions") < order.index("documents")
    assert order.index("documents") < order.index("cases")
    assert order[-1] == "organizations"


def test_a_failed_seed_does_not_leave_a_receipt(tmp_path: Path, monkeypatch):
    """A refused write must not block the next attempt with a stale receipt."""
    import scripts.dev_scoped_tenant as module

    token = tmp_path / "token"
    token.write_text("unused")
    key = tmp_path / "key"
    key.write_text("unused")
    receipt = tmp_path / "receipt.json"

    def boom(request, *, base, secret, fetch):
        raise module.ScopedTenantError("POST -> 401")

    monkeypatch.setattr(module, "send", boom)
    with pytest.raises(module.ScopedTenantError):
        module.main([
            "--project-ref", "a" * 20, "--token-file", str(token), "--data-key-file", str(key),
            "--reviewer-id", REVIEWER, "--second-id", SECOND,
            "--receipt", str(receipt), "--apply",
        ])
    assert not receipt.exists()
