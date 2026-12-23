"""One signed Word, four offline collection checks. The legal material is synthetic."""

from __future__ import annotations

import json
from dataclasses import replace
from io import BytesIO

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.belgian_corpus_reference import build_belgian_reference_pack
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import create_dossier_router
from apps.api.dossier_judgments import create_judgment_router
from apps.api.eu_dossier_routes import EUReviewedDossierService, create_eu_dossier_router
from apps.api.regional_dossier_routes import create_regional_dossier_router
from tests import test_signed_regional_dossier as regional
from tests.test_dossier_judgment_route import HEAD, Fixture, sha
from tests.test_eu_reviewed_handoff import FR, NL, NOW, make_synthetic_eu_ports
from tests.test_statutory_review_bindings import QUOTES


class MixedStore(Fixture):
    """Only persistence and identity are doubles. The normal dossier engine writes the snapshot."""

    def rpc(self, bearer, case, action, cmd=None):
        if (bearer, case) != ("fixture-token", self.case) or self.denied:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        if action == "context" and cmd is None:
            return {"bundle_signature": "disposable-mixed-fixture"}
        if action == "snapshot":
            assert sha(cmd["serialized"].encode()) == cmd["snapshot_hash"]
            self.serialized, self.snap = cmd["serialized"], cmd["snapshot_hash"]
            return {}
        if cmd == {"snapshot_hash": self.snap}:
            if action == "decisions":
                return {"decisions": []}
            if action in {"read", "historical_read"}:
                return {"serialized": self.serialized}
        raise AccessRejected(AccessFailure.RESOURCE_MASKED)


def mixed_workspace(tmp_path, monkeypatch, language):
    """The FR interface is not a warrant to translate the Flemish edition; EU and judgments remain independent."""
    s = MixedStore(tmp_path / "selections", language)
    monkeypatch.setattr(regional, "CASE", s.case)
    svc, _, _, _, _, _ = regional.install(tmp_path / "regional")
    s.regional_law = svc
    federal_selection = replace(build_belgian_reference_pack().config, synthetic_test_dataset=True)
    s.legal_corpus_for = lambda case: federal_selection if case == s.case else None
    _, publications, config, (cat, operator, urls) = make_synthetic_eu_ports()
    binding_eu = EUReviewedDossierService.from_reviewed_ports(
        operator_for=lambda case, _: operator if case == s.case else None,
        catalog_for=lambda _: cat,
        released_selection_for=lambda scope, digest, _: (
            config if (scope, digest) == (operator.scope, operator.release_sha256) else None
        ),
        registered_uri=urls.get,
        publication_for=publications.__getitem__,
    )

    class Clock:
        @staticmethod
        def now(tz):
            return NOW

    monkeypatch.setattr("apps.api.eu_dossier_routes.datetime", Clock)
    doc = Document(BytesIO(s.data[s.brief]))
    loc, phrase = ("Article 5, paragraphe 1", FR) if language == "fr" else ("Artikel 5, lid 1", NL)
    title, quotation = QUOTES[language]
    federal = f"{title} : «{quotation}»"
    eu = f"{loc} [CELEX:32016R0679; {language}; 2020-01-01; 32016R0679] : «{phrase}»"
    pinpoint = regional.CLAIM.replace("[NL]", ", lid 999 [NL]")
    for line in (federal, eu, regional.CLAIM, regional.CLAIM.replace("[NL]", "[FR]"), pinpoint):
        doc.add_paragraph(line)
    out = BytesIO()
    doc.save(out)
    s.data[s.brief] = raw = out.getvalue()
    s.rows[0].update(sha256=sha(raw), byte_length=len(raw))
    app = FastAPI()
    app.include_router(create_dossier_router(s))
    app.include_router(create_judgment_router(s, tmp_path / "selections"))
    app.include_router(create_eu_dossier_router(s, binding_eu))
    app.include_router(create_regional_dossier_router(s, svc))

    @app.exception_handler(AccessRejected)
    async def masked(req, err):
        return JSONResponse({"error": err.code.value}, status_code=err.http_status)

    with TestClient(app) as c:
        base = f"/v2/matters/{s.case}/briefs/{s.brief}/dossier"
        result = c.post(base + "/checks", json={"draft_language": language}, headers=HEAD)
        assert result.status_code == 200, result.text
        readback = c.get(base, params={"snapshot_hash": s.snap}, headers=HEAD)
        assert readback.status_code == 200, readback.text
        assert readback.json() == result.json()
    s.packet = s.packet.model_copy(update={"snapshot": s.snap})
    s.path = s.path.parent / (s.snap + ".json")
    s.save()
    return s, app, s.serialized


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_one_frozen_word_keeps_authorities_languages_and_rights_separate(tmp_path, monkeypatch, language):
    s, app, frozen = mixed_workspace(tmp_path, monkeypatch, language)
    c = TestClient(app)
    path = f"/v2/matters/{s.case}/briefs/{s.brief}/dossier/snapshots/{s.snap}"

    def get(suffix):
        res = c.get(path + suffix, headers=HEAD)
        assert res.status_code == 200, res.text
        assert "no-store" in res.headers["cache-control"]
        return res.json()

    def attest(d):
        assert s.verify_receipt({k: v for k, v in d.items() if k != "server_receipt"}, d["server_receipt"])
        assert (d["case_id"], d["brief_id"], d["snapshot_hash"]) == (s.case, s.brief, s.snap)

    report = json.loads(frozen)
    law = report["legal_check"]
    assert law["dataset_scope"] == "synthetic_fixture_not_authority"
    assert law["claim_support"] == "not_assessed"
    positives = [row for row in law["rows"] if row["status"] == "PASS"]
    assert [(r["article"], r["quote"]) for r in positives] == [("8.8", QUOTES[language][1])]
    federal = positives[0]
    federal_suffix = f"/legal/{federal['reference_id']}/source"
    metadata = get(federal_suffix)
    assert (metadata["snapshot_hash"], metadata["mode"], metadata["edition_source"]["language"]) == (
        s.snap, "metadata_only", language,
    )
    assert metadata["edition_source"]["derived_sha256"] == federal["source_sha256"]
    assert metadata["edition_source"]["source_kind"] == "synthetic"
    decision = get("/judgments")
    assert len(decision["rows"]) == 1
    assert decision["rows"][0]["wording"] == "matches_court_wording_only"
    assert decision["rows"][0]["holding"] == "lawyer_review_required"
    assert decision["rows"][0]["source_sha256"] == s.rows[1]["sha256"]
    assert get("/judgments/export") == decision
    s.calls.clear()
    union = get("/eu-legal-check")
    attest(union)
    assert [(r["instrument"], r["language"], r["status"], r["claim_support"]) for r in union["rows"]] == [
        ("32016R0679", language, "PASS", "not_assessed"),
    ]
    listed = get("/regional-law")
    attest(listed)
    assert [(r["language"], r["quote_status"]) for r in listed["rows"]] == [
        ("nl", "not_compared"),
        ("fr", "not_compared"),
        ("nl", "not_compared"),
    ]
    refs = ["/regional-law/" + r["reference_id"] for r in listed["rows"]]
    assert len(set(refs)) == 3
    flemish = get(refs[0] + "/check")
    attest(flemish)
    assert (flemish["rows"][0]["quote_status"], flemish["rows"][0]["claim_support"]) == (
        "quote_located",
        "not_assessed",
    )
    french_region = get(refs[1] + "/check")
    assert french_region["rows"][0]["reason"] == "language_outside_reviewed_coverage"
    assert (
        "text" not in french_region["rows"][0] and french_region["rows"][0]["quote_status"] != "quote_located"
    )
    pinpoint = get(refs[2] + "/check")
    attest(pinpoint)
    row = pinpoint["rows"][0]
    assert (row["reason"], row["edition_id"], row["quote_status"]) == (
        "subdivision_or_context_not_supported", None, "not_compared",
    )
    assert c.get(path + refs[2] + "/passage", headers=HEAD).status_code == 409
    assert s.version not in s.calls  # neither legislation check may read the unrelated judgment exhibit
    assert s.serialized == frozen and s.snap == sha(s.serialized.encode())

    s.calls.clear()
    s.process = False
    for suffix in ("/judgments", "/judgments/export", "/eu-legal-check", "/regional-law"):
        denial = c.get(path + suffix, headers=HEAD)
        assert denial.status_code in {403, 404}, denial.text
    assert not s.calls  # current processing rights are checked before any private bytes are reopened
    # Historical metadata is scoped to the current matter/evidence grant, not a new text processing grant.
    s.denied = True
    assert c.get(path + federal_suffix, headers=HEAD).status_code == 404
    assert not s.calls
