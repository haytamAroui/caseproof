"""Cross-collection acceptance: one signed Word, three real offline check paths; no public law claims."""

from __future__ import annotations

from io import BytesIO

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import canonical
from apps.api.dossier_judgments import create_judgment_router
from apps.api.eu_dossier_routes import EUReviewedDossierService, create_eu_dossier_router
from apps.api.regional_dossier_routes import create_regional_dossier_router
from tests import test_signed_regional_dossier as regional
from tests.test_dossier_judgment_route import HEAD, Fixture, sha
from tests.test_eu_reviewed_handoff import FR, NL, NOW, make_synthetic_eu_ports


def mixed_workspace(tmp_path, monkeypatch, language):
    """The FR interface is not a warrant to translate the Flemish edition; EU and judgments remain independent."""
    s = Fixture(tmp_path / "selections", language)
    monkeypatch.setattr(regional, "CASE", s.case)
    svc, _, _, _, _, _ = regional.install(tmp_path / "regional")
    binding = svc.freeze(s.case)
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
    loc, phrase, federal = (
        ("Article 5, paragraphe 1", FR, "Article 5 du Code civil : «Texte du dossier fictif.»")
        if language == "fr"
        else ("Artikel 5, lid 1", NL, "Artikel 5 Burgerlijk Wetboek: «Fictieve tekst.»")
    )
    eu = f"{loc} [CELEX:32016R0679; {language}; 2020-01-01; 32016R0679] : «{phrase}»"
    for line in (federal, eu, regional.CLAIM, regional.CLAIM.replace("[NL]", "[FR]")):
        doc.add_paragraph(line)
    out = BytesIO()
    doc.save(out)
    s.data[s.brief] = raw = out.getvalue()
    s.rows[0].update(sha256=sha(raw), byte_length=len(raw))
    coverage = {"reviewed_vlaamse_codex": binding}
    report = {"case_id": s.case, "brief_id": s.brief, "sources": s.rows, "coverage": coverage}
    report["server_receipt"] = s.receipt(report)
    frozen = s.serialized = canonical(report)
    s.snap = sha(frozen.encode())
    s.packet = s.packet.model_copy(update={"snapshot": s.snap})
    s.path = s.path.parent / (s.snap + ".json")
    s.save()

    app = FastAPI()
    app.include_router(create_judgment_router(s, tmp_path / "selections"))
    app.include_router(create_eu_dossier_router(s, binding_eu))
    app.include_router(create_regional_dossier_router(s, svc))

    @app.exception_handler(AccessRejected)
    async def masked(req, err):
        return JSONResponse({"error": err.code.value}, status_code=err.http_status)

    return s, app, frozen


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
    ]
    by_lang = {r["language"]: "/regional-law/" + r["reference_id"] + "/check" for r in listed["rows"]}
    flemish = get(by_lang["nl"])
    attest(flemish)
    assert (flemish["rows"][0]["quote_status"], flemish["rows"][0]["claim_support"]) == (
        "quote_located",
        "not_assessed",
    )
    french_region = get(by_lang["fr"])
    assert french_region["rows"][0]["reason"] == "language_outside_reviewed_coverage"
    assert (
        "text" not in french_region["rows"][0] and french_region["rows"][0]["quote_status"] != "quote_located"
    )
    assert s.version not in s.calls  # neither legislation check may read the unrelated judgment exhibit
    assert s.serialized == frozen and s.snap == sha(s.serialized.encode())

    s.calls.clear()
    s.process = False
    for suffix in ("/judgments", "/judgments/export", "/eu-legal-check", "/regional-law"):
        denial = c.get(path + suffix, headers=HEAD)
        assert denial.status_code in {403, 404}, denial.text
    assert not s.calls  # current processing rights are checked before any private bytes are reopened
