"""F6 offline route acceptance: immutable output, authorization and actual bytes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
from uuid import uuid4

from docx import Document
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.release_completeness import release_completeness, select_release_scope
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_export_release import _checked_artifacts, release_manifest
from apps.api.dossier_journey import canonical, create_dossier_router

SNAPSHOT = "a" * 64
ACTOR = str(uuid4())


class AckClient(TestClient):
    """All existing F6 success tests model an explicit user confirmation."""

    def post(self, url, **kwargs):
        if url == base() and isinstance(kwargs.get("json"), dict):
            kwargs["json"] = {
                "release_acknowledged": True,
                "acknowledgement_version": "caseproof-release-ack-v1",
                **kwargs["json"],
            }
        return super().post(url, **kwargs)

CASE, BRIEF = str(uuid4()), str(uuid4())


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


class SignedReleaseStore:
    def __init__(self):
        document = Document()
        document.add_paragraph("Pièce 1. Artificial case facts are not certified.")
        out = io.BytesIO()
        document.save(out)
        self.original = out.getvalue()
        self.report = {
            "schema": "caseproof-dossier-v1",
            "case_id": CASE,
            "brief_id": BRIEF,
            "snapshot_hash": SNAPSHOT,
            "bundle_signature": "b" * 64,
            "confirmation_id": str(uuid4()),
            "sources": [{"role": "draft", "version_id": BRIEF, "sha256": sha(self.original)}],
            "coverage": {
                "checked": 0,
                "unresolved": 1,
                "text_coverage_complete": False,
                "word_paragraph_scan": {"paragraphs_encountered": 4, "partial": True},
                "reference_recall_measured": False,
            },
            "findings": [{"reference_id": "ref-1", "visual_assessment": {"regions": []}}],
        }
        self.decisions = [
            {
                "reference_id": "ref-1",
                "decision": "CONFIRMED_QUALIFIED",
                "rationale": "Synthetic human reviewer",
                "reviewer_id": str(uuid4()),
                "request_id": str(uuid4()),
                "timestamp": "2026-11-03T07:00:00+00:00",
            }
        ]
        self.active = BRIEF
        self.permitted = True
        self.saved = {}

    def release_actor(self, bearer):
        assert bearer == "signed"
        return {
            "actor_id": ACTOR,
            "actor_label": "reviewer@example.test",
            "actor_label_type": "confirmed_email",
        }

    def current_draft_version(self, bearer, case):
        assert bearer == "signed" and case == CASE
        return self.active

    def reopen(self, bearer, case, brief, snapshot):
        assert bearer == "signed" and case == CASE and brief == BRIEF
        if snapshot != SNAPSHOT:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return self.report, self.original

    def rpc(self, bearer, case, action, data=None):
        assert bearer == "signed" and case == CASE and action == "decisions"
        return {"decisions": self.decisions}

    def receipt(self, manifest):
        return hmac.new(b"synthetic-release-test-key", canonical(manifest).encode(), "sha256").hexdigest()

    def export_rpc(self, bearer, case, action, release_id, data):
        assert bearer == "signed" and case == CASE
        if not self.permitted:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if action == "authorize":
            return {"authorized": True}
        if action == "status":
            existing = self.saved.get(release_id)
            return {"state": "absent"} if existing is None else dict(existing["status"])
        if action == "release":
            if data["human_decisions"] != self.decisions:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            manifest = data["manifest"]
            assert manifest["server_receipt"] == self.receipt(
                {k: v for k, v in manifest.items() if k != "server_receipt"}
            )
            for kind in ("json", "markdown", "docx"):
                raw = base64.b64decode(data["contents"][kind], validate=True)
                assert sha(raw) == manifest["artifacts"][kind]["sha256"]
            status = {
                "state": "released",
                "release_id": release_id,
                "brief_id": BRIEF,
                "snapshot_hash": SNAPSHOT,
                "manifest": manifest,
            }
            self.saved[release_id] = {"status": status, "contents": data["contents"]}
            return status
        if action == "list":
            return {"releases": [entry["status"] for entry in self.saved.values()]}
        if action == "artifact":
            saved = self.saved[release_id]
            return {
                "manifest": saved["status"]["manifest"],
                "content_base64": saved["contents"][data["format"]],
            }
        raise AssertionError(action)


def client():
    store = SignedReleaseStore()
    app = FastAPI()
    app.include_router(create_dossier_router(store))

    @app.exception_handler(AccessRejected)
    def denied(request, error):
        return JSONResponse({"error": error.code.value}, status_code=error.http_status)

    return AckClient(app), store


def base():
    return f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/releases"


def header():
    return {"Authorization": "Bearer signed"}


def test_f6_preview_release_download_reopen_restart_and_historical(monkeypatch):
    api, store = client()
    preview = api.get(base() + "/preview?snapshot_hash=" + SNAPSHOT, headers=header())
    assert preview.status_code == 200
    assert preview.json()["review_count"] == 1
    assert preview.json()["release_ready"] is True
    assert preview.json()["review_completeness"]["reviewed_findings"] == 1
    assert preview.json()["review_completeness"]["review_complete"] is True
    operation = str(uuid4())
    request = {"release_id": operation, "snapshot_hash": SNAPSHOT}
    released = api.post(base(), json=request, headers=header())
    assert released.status_code == 200
    receipt = released.json()
    assert receipt["state"] == "released"
    assert receipt["manifest"]["review_count"] == 1
    acknowledgement = receipt["manifest"]["release_acknowledgement"]
    assert acknowledgement["actor_id"] == ACTOR
    assert acknowledgement["actor_label"] == "reviewer@example.test"
    assert acknowledgement["snapshot_hash"] == SNAPSHOT
    assert acknowledgement["release_id"] == operation
    assert sha(store.original) == store.report["sources"][0]["sha256"]
    assert api.post(base(), json=request, headers=header()).json() == receipt
    assert api.get(base() + "/" + operation, headers=header()).status_code == 200
    assert len(api.get(base(), headers=header()).json()["releases"]) == 1
    for kind in ("json", "markdown", "docx"):
        response = api.get(base() + f"/{operation}/artifacts/{kind}", headers=header())
        assert response.status_code == 200
        assert sha(response.content) == receipt["manifest"]["artifacts"][kind]["sha256"]
        assert response.headers["X-CaseProof-Export-Size"] == str(len(response.content))
        if kind == "markdown":
            assert "0 of 1 detected findings" in response.text
            assert "does not record paragraph-by-paragraph lawyer review" in response.text
        if kind == "docx":
            reopened = Document(io.BytesIO(response.content))
            assert any("does not record paragraph-by-paragraph lawyer review" in p.text for p in reopened.paragraphs)
            assert any("scoped review annotations" in p.text for p in reopened.paragraphs)
            assert any("reviewer@example.test" in p.text for p in reopened.paragraphs)
    # The original release remains immutable and authorized historical output
    # even if later corrections activate another draft.
    store.active = str(uuid4())
    assert api.get(base() + "/preview?snapshot_hash=" + SNAPSHOT, headers=header()).status_code == 409
    assert api.get(base() + f"/{operation}/artifacts/docx", headers=header()).status_code == 200
    assert (
        api.post(
            base(), json={"release_id": str(uuid4()), "snapshot_hash": SNAPSHOT}, headers=header()
        ).status_code
        == 409
    )
    # Reconstruct API router from same durable stand-in (simulates app restart).
    def reject_render(*args, **kwargs):
        raise AssertionError("Reading a frozen artifact must not regenerate bytes")

    monkeypatch.setattr("apps.api.dossier_export_release.render_dossier_export", reject_render)
    monkeypatch.setattr("apps.api.dossier_export_release.annotated_docx", reject_render)
    new_app = FastAPI()
    new_app.include_router(create_dossier_router(store))
    for kind in ("json", "markdown", "docx"):
        artifact = f"/{operation}/artifacts/{kind}"
        reopened = TestClient(new_app).get(base() + artifact, headers=header())
        assert reopened.status_code == 200
        assert sha(reopened.content) == receipt["manifest"]["artifacts"][kind]["sha256"]


def test_f6_review_grants_and_absent_receipt_fail_closed():
    api, store = client()
    store.decisions = []
    assert (
        api.get(base() + "/preview?snapshot_hash=" + SNAPSHOT, headers=header()).json()["release_ready"]
        is False
    )
    assert (
        api.post(
            base(), json={"release_id": str(uuid4()), "snapshot_hash": SNAPSHOT}, headers=header()
        ).status_code
        == 409
    )
    store.permitted = False
    assert api.get(base() + "/preview?snapshot_hash=" + SNAPSHOT, headers=header()).status_code in (403, 404)
    assert api.get(base(), headers=header()).status_code in (403, 404)


def test_f6_rejects_tampered_artifact_and_manifest_and_wrong_identity():
    api, store = client()
    operation = str(uuid4())
    result = api.post(base(), headers=header(), json={"release_id": operation, "snapshot_hash": SNAPSHOT})
    assert result.status_code == 200
    saved = store.saved[operation]
    original = saved["contents"]["json"]
    saved["contents"]["json"] = base64.b64encode(b"changed bytes").decode()
    response = api.get(base() + f"/{operation}/artifacts/json", headers=header())
    assert response.status_code in (403, 404, 503)
    saved["contents"]["json"] = original
    saved["status"]["manifest"]["review_count"] = 999
    assert api.get(base() + f"/{operation}", headers=header()).status_code in (403, 404, 503)
    assert (
        api.post(
            base(),
            headers=header(),
            json={
                "release_id": operation,
                "snapshot_hash": "f" * 64,
            },
        ).status_code
        == 409
    )


def test_f6_bounded_format_refuses_oversized_artifact(monkeypatch):
    api, store = client()
    import apps.api.dossier_export_release as service

    monkeypatch.setattr(
        service,
        "_checked_artifacts",
        lambda report, raw: (_ for _ in ()).throw(
            __import__("fastapi").HTTPException(422, "export exceeds supported size")
        ),
    )
    result = api.post(base(), headers=header(), json={"release_id": str(uuid4()), "snapshot_hash": SNAPSHOT})
    assert result.status_code == 422
    assert not store.saved


def test_f6_release_manifest_is_explicitly_not_a_certificate():
    _, store = client()
    report = {**store.report, "human_decisions": store.decisions}
    artifacts = _checked_artifacts(report, store.original)
    m = release_manifest(report, artifacts)
    assert m["snapshot_hash"] == SNAPSHOT
    assert m["review_count"] == 1
    assert m["artifacts"]["docx"]["byte_length"] > 100
    assert any("not" in text.lower() for text in m["limitations"])


def test_f6_replay_and_history_verify_receipt_not_just_new_writes():
    api, store = client()
    operation = str(uuid4())
    request = {"release_id": operation, "snapshot_hash": SNAPSHOT}
    assert api.post(base(), headers=header(), json=request).status_code == 200
    assert api.get(base(), headers=header()).status_code == 200
    manifest = store.saved[operation]["status"]["manifest"]
    manifest["review_count"] = 900
    # An untrusted direct RPC caller can write a forged manifest to a private
    # table in a broken installation. No API path may present it as released.
    for method, path in (
        ("POST", base()),
        ("GET", base()),
        ("GET", base() + "/" + operation),
        ("GET", base() + "/" + operation + "/artifacts/json"),
    ):
        response = (
            api.post(path, headers=header(), json=request)
            if method == "POST"
            else api.get(path, headers=header())
        )
        assert response.status_code in (403, 404, 503), (method, path, response.text)


def test_f6_manifest_digest_is_independently_verified_on_read():
    api, store = client()
    operation = str(uuid4())
    request = {"release_id": operation, "snapshot_hash": SNAPSHOT}
    assert api.post(base(), headers=header(), json=request).status_code == 200
    manifest = store.saved[operation]["status"]["manifest"]
    manifest["finding_count"] = 700
    # Even a receipt recalculated over mutated values cannot make the original
    # frozen content hash agree with the changed manifest.
    unsigned = {k: v for k, v in manifest.items() if k != "server_receipt"}
    manifest["server_receipt"] = store.receipt(unsigned)
    response = api.get(base() + "/" + operation, headers=header())
    assert response.status_code in (403, 404, 503)


def test_f6_release_manifest_links_exact_preserved_pdf_and_physical_page():
    _, store = client()
    exhibit = str(uuid4())
    source_hash = "d" * 64
    report = {**store.report, "human_decisions": store.decisions}
    report["sources"] = [
        *store.report["sources"],
        {"role": "exhibit", "version_id": exhibit, "sha256": source_hash},
    ]
    report["findings"] = [
        {
            "reference_id": "ref-1",
            "version_id": exhibit,
            "page_mapping": "mapped",
            "pdf_page": 6,
        },
        {
            "reference_id": "ref-2",
            "version_id": exhibit,
            "page_mapping": "unmapped",
            "pdf_page": None,
        },
    ]
    # Derivative generation uses the complete canonical findings contract;
    # link projection is separately tested with minimalist synthetic locators.
    artifacts = _checked_artifacts({**store.report, "human_decisions": store.decisions}, store.original)
    policy = release_completeness(report)
    scope = select_release_scope(policy, "partial_review", True)
    manifest = release_manifest(report, artifacts, release_scope=scope)
    links = manifest["reference_links"]
    assert len(links) == 2
    assert links[0]["reference_id"] == "ref-1"
    assert links[0]["source_version_id"] == exhibit
    assert links[0]["original_sha256"] == source_hash
    assert links[0]["pdf_page"] == 6
    assert links[0]["page_space"] == "physical_pdf_page"
    assert links[0]["viewer_path"] == f"/matters/{CASE}/briefs/{BRIEF}?snapshot={SNAPSHOT}&finding=ref-1"
    assert links[1]["pdf_page"] is None
    assert links[1]["page_space"] == "unmapped"
    source_links = manifest["source_links"]
    assert source_links[1]["original_path"] == (
        f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/history/{SNAPSHOT}/sources/{exhibit}/original"
    )
    # No URL supplied by a finding was trusted as a release destination.
    assert all(x["viewer_path"].startswith("/matters/") for x in links)


def test_release_manifest_rejects_malformed_frozen_report_fields():
    import pytest

    _, store = client()
    valid = {**store.report, "human_decisions": store.decisions}
    malformed = [
        {**valid, "case_id": None},
        {**valid, "coverage": []},
        {**valid, "findings": [None]},
        {**valid, "findings": [{}]},
        {**valid, "findings": [{"reference_id": "r", "visual_assessment": None}]},
        {**valid, "findings": [{"reference_id": "r", "visual_assessment": {"regions": [None]}}]},
        {**valid, "sources": [{"role": "draft", "version_id": [], "sha256": "a"}]},
        {**valid, "sources": [{"role": "draft", "version_id": "x"}]},
        {**valid, "sources": [{"role": "draft", "version_id": "x", "sha256": "invalid"}]},
        {**valid, "sources": valid["sources"] * 2},
        {**valid, "findings": [{"reference_id": "r", "version_id": []}]},
    ]
    for report in malformed:
        with pytest.raises(AccessRejected):
            release_manifest(report, {})


def test_release_preview_and_commit_fail_closed_for_malformed_frozen_report():
    api, store = client()
    store.report["coverage"] = []
    preview = api.get(base() + "/preview", headers=header(), params={"snapshot_hash": SNAPSHOT})
    assert preview.status_code == 503
    release = api.post(
        base(),
        headers=header(),
        json={
            "release_id": str(uuid4()),
            "snapshot_hash": SNAPSHOT,
        },
    )
    assert release.status_code == 503
    assert not store.saved


def test_t30_partial_review_never_looks_complete_and_needs_explicit_acknowledgement():
    api, store = client()
    store.report["findings"].append({"reference_id": "ref-2", "visual_assessment": {"regions": []}})
    response = api.get(base() + "/preview?snapshot_hash=" + SNAPSHOT, headers=header())
    assert response.status_code == 200
    state = response.json()
    assert state["finding_count"] == 2
    assert state["review_count"] == 1
    assert state["release_ready"] is False
    assert state["can_release"] is True
    scope = state["review_completeness"]
    assert (scope["required_reviews"], scope["reviewed_findings"], scope["unreviewed_findings"]) == (2, 1, 1)
    assert scope["unreviewed_reference_ids"] == ["ref-2"]
    assert scope["can_release_complete"] is False and scope["can_release_partial"] is True
    request = {"release_id": str(uuid4()), "snapshot_hash": SNAPSHOT}
    assert api.post(base(), headers=header(), json=request).status_code == 409
    assert (
        api.post(
            base(),
            headers=header(),
            json={
                **request,
                "release_type": "partial_review",
            },
        ).status_code
        == 409
    )
    assert not store.saved
    result = api.post(
        base(),
        headers=header(),
        json={
            **request,
            "release_type": "partial_review",
            "partial_acknowledged": True,
        },
    )
    assert result.status_code == 200, result.text
    manifest = result.json()["manifest"]
    assert manifest["review_completeness"]["release_type"] == "partial_review"
    assert manifest["review_completeness"]["unreviewed_reference_ids"] == ["ref-2"]
    assert manifest["review_completeness"]["partial_acknowledged"] is True
    response = api.get(base() + f"/{request['release_id']}/artifacts/docx", headers=header())
    assert response.status_code == 200
    paragraphs = [p.text for p in Document(io.BytesIO(response.content)).paragraphs]
    assert any("partial_review" in p for p in paragraphs)
    assert any("Review completeness is not evidence" in p for p in paragraphs)
    assert any("Review of detected findings: 1 of 2 detected findings" in p for p in paragraphs)
    md = api.get(base() + f"/{request['release_id']}/artifacts/markdown", headers=header())
    assert md.status_code == 200
    assert md.text.index("1 of 2 detected findings") < md.text.index("## Coverage")
    for notice in (
        "The Word scan encountered 4 paragraphs in the regions it read.",
        "Some Word regions were not scanned.",
        "This export does not record paragraph-by-paragraph lawyer review.",
    ):
        assert md.text.index(notice) < md.text.index("## Coverage")
        assert any(notice in paragraph for paragraph in paragraphs)


def test_t30_zero_findings_zero_reviews_and_invalid_ledger_fail_closed():
    api, store = client()
    store.report["findings"] = []
    store.decisions = []
    preview = api.get(base() + "/preview", headers=header(), params={"snapshot_hash": SNAPSHOT})
    assert preview.status_code == 200
    assert preview.json()["release_ready"] is False
    assert preview.json()["can_release"] is False
    assert "NO_DETECTED_FINDINGS" in preview.json()["review_completeness"]["reason_codes"]
    assert (
        api.post(
            base(),
            headers=header(),
            json={
                "release_id": str(uuid4()),
                "snapshot_hash": SNAPSHOT,
                "release_type": "partial_review",
                "partial_acknowledged": True,
            },
        ).status_code
        == 409
    )
    assert not store.saved


def test_t30_duplicate_or_orphan_receipts_never_inflate_reviewed_count():
    import copy

    for mutation in ("duplicate_reference", "duplicate_request", "orphan", "invalid_decision"):
        api, store = client()
        store.report["findings"].append({"reference_id": "ref-2", "visual_assessment": {"regions": []}})
        second = copy.deepcopy(store.decisions[0])
        second["reference_id"] = "ref-2"
        second["request_id"] = str(uuid4())
        if mutation == "duplicate_reference":
            second["reference_id"] = "ref-1"
        elif mutation == "duplicate_request":
            second["request_id"] = store.decisions[0]["request_id"]
        elif mutation == "orphan":
            second["reference_id"] = "not-in-frozen-report"
        elif mutation == "invalid_decision":
            second["decision"] = "CONFIRMED_SUPPORTED_BY_AI"
        store.decisions.append(second)
        assert (
            api.get(
                base() + "/preview",
                headers=header(),
                params={
                    "snapshot_hash": SNAPSHOT,
                },
            ).status_code
            == 503
        )
        assert (
            api.post(
                base(),
                headers=header(),
                json={
                    "release_id": str(uuid4()),
                    "snapshot_hash": SNAPSHOT,
                    "release_type": "partial_review",
                    "partial_acknowledged": True,
                },
            ).status_code
            == 503
        )
        assert not store.saved


def test_t31_preview_is_not_authority_if_reviews_change_before_commit():
    api, store = client()
    response = api.get(base() + "/preview", headers=header(), params={"snapshot_hash": SNAPSHOT})
    assert response.json()["release_ready"] is True
    store.report["findings"].append({"reference_id": "ref-2", "visual_assessment": {"regions": []}})
    result = api.post(
        base(),
        headers=header(),
        json={
            "release_id": str(uuid4()),
            "snapshot_hash": SNAPSHOT,
        },
    )
    assert result.status_code == 409
    assert not store.saved


def test_t30_qualified_and_contradicted_reviews_count_as_human_dispositions():
    api, store = client()
    store.report["findings"].append({"reference_id": "ref-2", "visual_assessment": {"regions": []}})
    store.decisions.append(
        {
            **store.decisions[0],
            "reference_id": "ref-2",
            "decision": "CONFIRMED_CONTRADICTED",
            "request_id": str(uuid4()),
        }
    )
    preview = api.get(base() + "/preview", headers=header(), params={"snapshot_hash": SNAPSHOT})
    assert preview.json()["release_ready"] is True
    assert preview.json()["review_completeness"]["reviewed_findings"] == 2
    result = api.post(
        base(),
        headers=header(),
        json={
            "release_id": str(uuid4()),
            "snapshot_hash": SNAPSHOT,
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["manifest"]["review_completeness"]["release_type"] == "complete_review"
    assert result.json()["manifest"]["coverage"]["text_coverage_complete"] is False


def test_t34_same_operation_cannot_change_saved_release_type_or_acknowledgement():
    api, store = client()
    store.report["findings"].append({"reference_id": "ref-2", "visual_assessment": {"regions": []}})
    request = {
        "release_id": str(uuid4()), "snapshot_hash": SNAPSHOT,
        "release_type": "partial_review", "partial_acknowledged": True,
    }
    saved = api.post(base(), headers=header(), json=request)
    assert saved.status_code == 200
    assert api.post(base(), headers=header(), json=request).json() == saved.json()
    for changed in (
        {"release_type": "complete_review", "partial_acknowledged": False},
        {"release_type": "partial_review", "partial_acknowledged": False},
    ):
        response = api.post(base(), headers=header(), json={**request, **changed})
        assert response.status_code == 409
    assert len(store.saved) == 1


def test_t34_completeness_manifest_tamper_is_denied_on_historical_reads():
    api, store = client()
    operation = str(uuid4())
    request = {"release_id": operation, "snapshot_hash": SNAPSHOT}
    assert api.post(base(), headers=header(), json=request).status_code == 200
    scope = store.saved[operation]["status"]["manifest"]["review_completeness"]
    scope["reviewed_findings"] = 999
    assert api.get(base() + "/" + operation, headers=header()).status_code in (403, 404, 503)
    assert api.get(base(), headers=header()).status_code in (403, 404, 503)


def test_t30_duplicate_finding_identity_cannot_be_complete():
    api, store = client()
    store.report["findings"].append({
        "reference_id": "ref-1", "visual_assessment": {"regions": []},
    })
    assert api.get(base() + "/preview", headers=header(), params={
        "snapshot_hash": SNAPSHOT,
    }).status_code == 503
    assert api.post(base(), headers=header(), json={
        "release_id": str(uuid4()), "snapshot_hash": SNAPSHOT,
    }).status_code == 503
    assert not store.saved


def test_pr204_acknowledgment_mandatory_even_with_valid_review_and_export_rights():
    api, store = client()
    # Bypass the test-only explicit-confirmation helper.
    raw = TestClient(api.app)
    rid = str(uuid4())
    command = {"release_id": rid, "snapshot_hash": SNAPSHOT}
    assert raw.post(base(), json=command, headers=header()).status_code == 422
    assert raw.post(base(), json={**command, "release_acknowledged": False,
                                "acknowledgement_version": "caseproof-release-ack-v1"},
                    headers=header()).status_code == 422
    assert not store.saved


def test_pr204_manifest_tamper_of_actor_is_detected_on_historical_reopen():
    api, store = client()
    rid = str(uuid4())
    assert api.post(base(), json={"release_id": rid, "snapshot_hash": SNAPSHOT},
                    headers=header()).status_code == 200
    saved = store.saved[rid]["status"]["manifest"]
    saved["release_acknowledgement"]["actor_id"] = str(uuid4())
    assert api.get(base() + "/" + rid, headers=header()).status_code in (403, 404, 503)


def test_pr204_replay_requires_same_authenticated_actor():
    api, store = client()
    rid = str(uuid4())
    command = {"release_id": rid, "snapshot_hash": SNAPSHOT}
    assert api.post(base(), json=command, headers=header()).status_code == 200
    original = store.release_actor
    store.release_actor = lambda bearer: {**original(bearer), "actor_id": str(uuid4())}
    assert api.post(base(), json=command, headers=header()).status_code == 409
    assert len(store.saved) == 1

def test_current_publisher_citation_permission_checked_for_all_export_paths():
    from tests.test_statutory_review_bindings import _frozen

    api, store = client()
    frozen = _frozen("fr")
    pin = "f" * 64
    store.report.update(frozen)
    store.report["legal_check"]["reviewed_manifest_sha256"] = pin
    store.decisions[0]["reference_id"] = frozen["findings"][0]["reference_id"]

    class Policy:
        permitted = True
        checks = []

        def require_citation_export(self, case, *, manifest_sha256, **frozen):
            assert (case, manifest_sha256) == (CASE, pin)
            assert frozen["logical_pack_sha256"] == store.report["legal_check"]["corpus_pack_sha256"]
            self.checks.append(self.permitted)
            if not self.permitted:
                raise ValueError("policy withdrawn")

    policy = Policy()
    store.reviewed_law_library = policy
    rid = str(uuid4())
    released = api.post(base(), headers=header(), json={"snapshot_hash": SNAPSHOT, "release_id": rid})
    assert released.status_code == 200 and policy.checks == [True, True]
    assert api.get(base() + f"/{rid}/artifacts/docx", headers=header()).status_code == 200
    policy.permitted = False
    for sub in (f"/{rid}/artifacts/docx", f"/{rid}", ""):
        assert api.get(base() + sub, headers=header()).status_code == 404
    dossier = base().rsplit("/", 1)[0]
    for fmt in ("json", "markdown", "docx"):
        assert api.get(dossier + "/export", headers=header(), params={
            "snapshot_hash": SNAPSHOT, "format": fmt,
        }).status_code == 404
    assert api.post(base(), headers=header(), json={"snapshot_hash": SNAPSHOT, "release_id": str(uuid4())}).status_code == 404
    assert set(store.saved) == {rid}
