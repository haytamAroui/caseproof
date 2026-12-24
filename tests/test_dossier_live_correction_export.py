"""The acceptance harness must exercise the signed export of the exact reviewed revision."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.dossier_journey import create_dossier_router
from scripts import dossier_live_acceptance as live

BASE = "/v2/matters/case/briefs/corrected/dossier"
BEFORE = dict(schema="caseproof-dossier-v1", case_id="case", brief_id="corrected",
              snapshot_hash="a"*64, confirmation_id=None, sources=[])
AFTER = dict(BEFORE, snapshot_hash="b"*64, confirmation_id="confirmation")
DECISION = dict(request_id="the-new-request", reference_id="the-selected-finding", reviewer_id="synthetic-owner",
                decision="CONFIRMED_QUALIFIED")
EXPECTED_DECISION = ("the-new-request", "the-selected-finding", "synthetic-owner", "CONFIRMED_QUALIFIED")


def test_pinned_exports_use_the_real_route_without_rebuilding_the_report(monkeypatch):
    seen = []
    def reopen(bearer, case, brief, snapshot):
        assert (bearer, case, brief) == ("signed-owner", "case", "corrected")
        seen.append(("reopen", snapshot))
        return ({BEFORE["snapshot_hash"]: BEFORE, AFTER["snapshot_hash"]: AFTER}[snapshot], b"unused")
    def rpc(bearer, case, action, data):
        assert (bearer, case, action) == ("signed-owner", "case", "decisions")
        snap = data["snapshot_hash"]
        seen.append(("decisions", snap))
        return {"decisions": [] if snap == BEFORE["snapshot_hash"] else [DECISION]}
    def check_rights(**kwargs):
        assert (kwargs["bearer"], kwargs["case_id"], kwargs["action"].value) == ("signed-owner", "case", "export")
        seen.append(("rights", None))
    store = SimpleNamespace(reopen=reopen, rpc=rpc, rights_gate=SimpleNamespace(require_bundle=check_rights),
                            load=lambda *args: pytest.fail("unpinned export rebuilt the visual report"))
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    with TestClient(app) as client:
        def signed_get(token, method, path):
            assert method == "GET"
            res = client.get(path, headers={"Authorization": "Bearer " + token})
            assert res.status_code == 200, res.text
            return res.json()
        monkeypatch.setattr(live, "json_request", signed_get)
        assert live.correction_export("signed-owner", BASE, BEFORE, decisions=[])["human_decisions"] == []
        assert live.correction_export("signed-owner", BASE, AFTER,
                                      decisions=[EXPECTED_DECISION])["human_decisions"] == [DECISION]
    assert seen == [(action, None if action == "rights" else report["snapshot_hash"])
                    for report in (BEFORE, AFTER) for action in ("reopen", "decisions", "rights")]


@pytest.mark.parametrize(("override", "failure"), [
    ({"snapshot_hash": BEFORE["snapshot_hash"]}, "WRONG_REVISION"),
    ({"brief_id": "previous"}, "WRONG_REVISION"),
    ({"case_id": "another"}, "WRONG_REVISION"),
    ({"confirmation_id": "superseded"}, "WRONG_REVISION"),
    ({"human_decisions": []}, "WRONG_DECISIONS"),
    ({"human_decisions": [dict(DECISION, request_id="previous-request")]}, "WRONG_DECISIONS"),
    ({"human_decisions": [dict(DECISION, reference_id="another-finding")]}, "WRONG_DECISIONS"),
    ({"human_decisions": [dict(DECISION, reviewer_id="other-actor")]}, "WRONG_DECISIONS"),
    ({"human_decisions": [dict(DECISION, decision="CONFIRMED_MATCH")]}, "WRONG_DECISIONS"),
    ({"human_decisions": [{k: v for k, v in DECISION.items() if k != "reviewer_id"}]}, "WRONG_DECISIONS"),
    ({"human_decisions": [DECISION, DECISION]}, "WRONG_DECISIONS"),
])
def test_stale_or_misbound_export_cannot_pass_even_with_http_success(monkeypatch, override, failure):
    called = []
    def signed_get(token, method, path):
        called.append((method, path))
        return {**AFTER, "human_decisions": [DECISION], **override}
    monkeypatch.setattr(live, "json_request", signed_get)
    with pytest.raises(RuntimeError, match=failure):
        live.correction_export("signed-owner", BASE, AFTER, decisions=[EXPECTED_DECISION])
    assert called == [("GET", BASE + "/export?snapshot_hash=" + AFTER["snapshot_hash"])]


def test_missing_snapshot_never_falls_back_to_an_unpinned_export(monkeypatch):
    monkeypatch.setattr(live, "json_request", lambda *args: pytest.fail("invalid snapshot sent"))
    with pytest.raises(RuntimeError, match="INVALID_EXPECTED_SNAPSHOT"):
        live.correction_export("signed-owner", BASE, dict(AFTER, snapshot_hash=""), decisions=[])


def test_fixture_reads_every_exact_snapshot_region_before_attestation(monkeypatch):
    import hashlib
    import io

    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(output, format="PNG")
    png = output.getvalue()
    digest = hashlib.sha256(png).hexdigest()
    regions = [{"region_id": key * 64, "crop_sha256": digest} for key in ("d", "c")]
    seen = []

    def signed_get(token, method, path):
        assert (token, method) == ("signed-owner", "GET")
        seen.append(path)
        return 200, png

    monkeypatch.setattr(live, "request", signed_get)
    finding = {"visual_assessment": {"regions": regions}}
    assert live.read_reviewed_visual_regions("signed-owner", BASE, AFTER["snapshot_hash"], finding) == ["c" * 64, "d" * 64]
    assert seen == [BASE + f"/snapshots/{AFTER['snapshot_hash']}/regions/{r['region_id']}/crop" for r in regions]
    assert live.read_reviewed_visual_regions("signed-owner", BASE, AFTER["snapshot_hash"], {}) == []
    for failed in (lambda *args: (403, png), lambda *args: (200, png + b"tampered")):
        monkeypatch.setattr(live, "request", failed)
        with pytest.raises(RuntimeError, match="DOSSIER_VISUAL_CROP_HASH_FAILED"):
            live.read_reviewed_visual_regions("signed-owner", BASE, AFTER["snapshot_hash"], finding)
