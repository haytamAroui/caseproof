"""The protected Luna staging fixture is not available to arbitrary PR jobs."""
from uuid import uuid4

from pytest import MonkeyPatch, mark

from apps.api.dossier_journey import CorrectionCommitBody, validate_correction_target
from domains.disputes.dossier_verification import build_findings
from infrastructure.parsers.docx_correction_anchor import bound_locator, correction_anchor
from infrastructure.parsers.docx_reference_discovery import discover_docx_references
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from infrastructure.parsers.dossier_docx_export import corrected_docx_preview
from scripts.dossier_live_acceptance import fixture_correction_command
from scripts.dossier_live_scope import is_luna_fixture_dispatch
from tests.fixtures import run_lifecycle
from tests.fixtures.dossier_journey import dossier_bundle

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


def test_password_classes_are_guaranteed_even_if_random_draw_is_lowercase(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setattr(run_lifecycle.secrets, "token_urlsafe", lambda _: "x" * 48)
    generated = run_lifecycle.credentials(str(uuid4()))
    assert set(generated) == set(run_lifecycle.ROLES)
    for _, password in generated.values():
        assert password.startswith("Aa7!")
        assert len(password) == 52


def test_signed_fixture_edits_the_actual_frozen_exhibit_reference() -> None:
    original = dossier_bundle()[0]
    draft = original.content
    current = {"snapshot_hash": "a" * 64, "brief_id": str(uuid4())}
    regions = {item.part: item.text for item in extract_docx_text_regions(draft).regions}
    first = build_findings(discover_docx_references(draft), regions, [], None)["findings"][0]
    anchor = {
        "snapshot_hash": current["snapshot_hash"], "brief_version_id": current["brief_id"],
        "reference_id": first["reference_id"], "original_sha256": original.sha256,
        "paragraph_index": correction_anchor(draft, first), "before": first["literal"],
        "locator_identity": bound_locator(draft, first, current["brief_id"]),
    }
    command = CorrectionCommitBody.model_validate(fixture_correction_command(anchor, first, current, original))
    validate_correction_target(draft, first, current["brief_id"], command)
    changed = corrected_docx_preview(
        draft, expected_sha256=command.original_sha256, paragraph_index=command.paragraph_index,
        before=command.before, after=command.after,
    )
    assert discover_docx_references(changed).references[0].raw == "Stuk 99"
