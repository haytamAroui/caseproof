"""The protected Luna staging fixture is not available to arbitrary PR jobs."""
from pathlib import Path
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

@mark.parametrize("parent_chain_matches", [True, False])
def test_corrected_word_checks_inherited_rights_without_another_grant(
    monkeypatch: MonkeyPatch, parent_chain_matches: bool,
) -> None:
    from types import SimpleNamespace

    from pytest import raises

    from scripts import dossier_live_acceptance as acceptance

    parent = str(uuid4())
    reserved = {"document_id": str(uuid4()), "version_id": str(uuid4())}
    case = str(uuid4())
    calls = []

    def read_policy(key, endpoint, scope, *, bearer):
        calls.append(bearer)
        assert endpoint == "/rest/v1/rpc/caseproof_rights_current"
        assert scope == {"p_case": case, "p_document": reserved["document_id"], "p_version": reserved["version_id"]}
        if bearer != "owner":
            return 403, None
        return 200, {
            "policy_status": "present", "policy_version": 1,
            "process": True, "export": True, "useAcrossMatters": False,
            "effective_parent_policy_versions": [{"version_id": parent if parent_chain_matches else str(uuid4()), "policy_version": 1}],
        }

    monkeypatch.setattr(acceptance, "rights_request", read_policy)
    sessions = {role: SimpleNamespace(access_token=role) for role in run_lifecycle.ROLES}
    if not parent_chain_matches:
        with raises(RuntimeError, match="CORRECTION_INHERITED_RIGHTS_NOT_VERIFIED"):
            acceptance.assert_fixture_correction_rights(case, reserved, parent, sessions, "test-key")
        assert calls == ["owner"]
    else:
        acceptance.assert_fixture_correction_rights(case, reserved, parent, sessions, "test-key")
        assert calls == ["owner", "ungranted", "foreign"]


def test_dossier_live_workflow_enables_document_rights_for_signed_release() -> None:
    """caseproof-dev enforces rights_z_export_manifest_fence on dossier_releases.

    Without ENFORCE_DOCUMENT_RIGHTS="true", dev_live_entry mounts rights_gate=None,
    omits rights_attestation from the release manifest, and PostgreSQL rejects
    POST .../dossier/releases with 42501 -> PostgREST 403 -> RESOURCE_MASKED 404.
    """
    lines = (
        Path(__file__).resolve().parents[1] / ".github/workflows/dossier-live.yml"
    ).read_text(encoding="utf-8").splitlines()
    in_live_env = False
    live_env: dict[str, str] = {}
    for line in lines:
        if line == "    env:":
            in_live_env = True
            continue
        if in_live_env:
            if not line.startswith("      "):
                break
            key, _, raw = line.strip().partition(":")
            live_env[key.strip()] = raw.strip().strip('"').strip("'")
    assert live_env.get("ENFORCE_DOCUMENT_RIGHTS") == "true"


def test_protected_signed_release_verifies_rights_attestation_and_docx_bytes(
    monkeypatch: MonkeyPatch,
) -> None:
    import hashlib
    import io
    from types import SimpleNamespace

    from docx import Document
    from pytest import raises

    from scripts import dossier_live_acceptance as acceptance

    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("CaseProof scoped review annotations")
    doc.save(buf)
    docx_bytes = buf.getvalue()
    snapshot = "b" * 64
    brief_id = str(uuid4())
    report = {"snapshot_hash": snapshot, "brief_id": brief_id}
    sessions = {role: SimpleNamespace(access_token=role, user_id=uuid4()) for role in run_lifecycle.ROLES}

    def run_with_manifest(extra: dict[str, object], *, acknowledgement_actor: str | None = None) -> None:
        stored: dict[str, dict[str, object]] = {}

        def fake_json(token, method, path, payload=None):
            assert token == "owner"
            if method == "POST":
                assert path.endswith("/releases")
                release_id = payload["release_id"]
                manifest = {
                    "snapshot_hash": snapshot,
                    "brief_id": brief_id,
                    "review_count": 1,
                    "server_receipt": "c" * 64,
                    "release_acknowledgement": {
                        "release_type": "partial_review",
                        "actor_id": acknowledgement_actor or str(sessions["owner"].user_id),
                        "release_id": release_id, "snapshot_hash": snapshot,
                    },
                    "artifacts": {
                        "docx": {
                            "sha256": hashlib.sha256(docx_bytes).hexdigest(),
                            "byte_length": len(docx_bytes),
                        },
                    },
                    **extra,
                }
                stored[release_id] = {"state": "released", "manifest": manifest}
                return stored[release_id]
            release_id = path.rsplit("/", 1)[-1]
            return stored[release_id]

        def fake_raw(token, method, path, payload=None):
            assert method == "GET" and path.endswith("/artifacts/docx")
            return (200, docx_bytes) if token == "owner" else (404, b"")

        monkeypatch.setattr(acceptance, "json_request", fake_json)
        monkeypatch.setattr(acceptance, "request", fake_raw)
        acceptance.verify_protected_signed_release("owner", sessions, "/v2/matters/c/briefs/b/dossier", report)

    with raises(RuntimeError, match="PROTECTED_RELEASE_ATTESTATION_MISMATCH"):
        run_with_manifest({})
    with raises(RuntimeError, match="PROTECTED_RELEASE_ATTESTATION_MISMATCH"):
        run_with_manifest({"rights_attestation": {"schema": "caseproof-export-rights-v1"}},
                          acknowledgement_actor=str(sessions["foreign"].user_id))
    run_with_manifest({"rights_attestation": {"schema": "caseproof-export-rights-v1"}})


def test_corrected_final_release_reconfirms_before_review_and_release() -> None:
    """Corrected draft changes bundle_signature; live release must reconfirm first."""
    source = (
        Path(__file__).resolve().parents[1] / "scripts/dossier_live_acceptance.py"
    ).read_text(encoding="utf-8")
    reconfirm_pos = source.index("json_request(fresh, 'POST', new_base + '/confirmation', reconfirm_body)")
    review_pos = source.index("json_request(fresh, 'POST', new_base + '/reviews', {")
    release_pos = source.index("verify_protected_signed_release(\n                    fresh, sessions, new_base, final_report, label='CORRECTED_FINAL'")
    consent_pos = source.index("verify_native_consent(dict(os.environ), case, committed['version_id'], brief, sessions)")
    assert reconfirm_pos < review_pos < release_pos < consent_pos
