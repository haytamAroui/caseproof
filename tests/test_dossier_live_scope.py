"""The protected Luna staging fixture is not available to arbitrary PR jobs."""
from pytest import mark

from scripts.dossier_live_scope import is_luna_fixture_dispatch

BRANCH = "refs/heads/feat/luna-multipass-review-queue"
OWNER = "haytamAroui/caseproof"
VALID = {
    "GITHUB_REPOSITORY": OWNER,
    "GITHUB_REF": BRANCH,
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_WORKFLOW_REF": f"{OWNER}/.github/workflows/dossier-live.yml@{BRANCH}",
}


def test_only_named_manual_workflow_can_use_luna_fixture() -> None:
    assert is_luna_fixture_dispatch(VALID)
    assert not is_luna_fixture_dispatch({})


@mark.parametrize(("key", "value"), [
    ("GITHUB_REPOSITORY", "other/caseproof"),
    ("GITHUB_REF", "refs/pull/267/merge"),
    ("GITHUB_EVENT_NAME", "pull_request"),
    ("GITHUB_WORKFLOW_REF", f"{OWNER}/.github/workflows/other.yml@{BRANCH}"),
])
def test_unapproved_dispatches_remain_out_of_scope(key: str, value: str) -> None:
    assert not is_luna_fixture_dispatch(VALID | {key: value})

