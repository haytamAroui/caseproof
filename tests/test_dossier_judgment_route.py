from __future__ import annotations

import hashlib
import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.data_rights import RightsPolicy
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.dossier_journey import DossierStore, canonical
from apps.api.dossier_judgments import Entry, Packet, create_judgment_router
from tests.test_judgment_references import query, source


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class Fixture(DossierStore):
    """Signed read boundary in process. No Supabase key or external calls."""

    def __init__(self, base: Path, language: str, *, anchor_example=None) -> None:
        self.case, self.brief, self.version, self.doc, self.word_doc = [str(uuid4()) for _ in range(5)]
        self.receipt_key = b"fixture-signing-material"
        self.previous_receipt_keys = ()
        self.process = True
        self.export = True
        self.denied = False
        self.change_during_read = False
        self.calls = []
        self.data = {}
        c, m = source(language)
        c = replace(c, copy_id=self.version, matter_id=self.case)
        q = query(c, m.pages[1].splitlines()[2], physical_page=2, paragraph="3")
        b = io.BytesIO()
        d = Document()
        paragraph = q.raw + " " + q.quotation
        if anchor_example is not None:
            q, paragraph = anchor_example(q)
        d.add_paragraph(paragraph)
        d.save(b)
        self.data[self.brief] = b.getvalue()
        self.data[self.version] = m.original
        self.rows = [
            {
                "role": role,
                "media_type": mime,
                "version_id": vid,
                "document_id": doc,
                "sha256": sha(self.data[vid]),
                "byte_length": len(self.data[vid]),
            }
            for role, mime, vid, doc in [
                (
                    "draft",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    self.brief,
                    self.word_doc,
                ),
                ("exhibit", c.media_type, self.version, self.doc),
            ]
        ]
        report = {"case_id": self.case, "brief_id": self.brief, "sources": self.rows}
        report["server_receipt"] = self.receipt(report)
        self.serialized = canonical(report)
        self.snap = sha(self.serialized.encode())
        self.packet = Packet(
            schema_version="caseproof-selected-judgments-v1",
            case_id=UUID(self.case),
            brief_id=UUID(self.brief),
            snapshot=self.snap,
            entries=(Entry(source_copy=c, citation=q, paragraph_start=0),),
        )
        self.path = base / self.case / self.brief / (self.snap + ".json")
        self.path.parent.mkdir(parents=True)
        self.save()
        self.client = SimpleNamespace(
            bundle_manifest=lambda token, case: {"sources": self.rows},
            library=SimpleNamespace(read=self.read),
        )
        self.rights_gate = SignedRightsGate(SimpleNamespace(read=self.policy))

    def rpc(self, bearer, case, action, cmd):
        if (bearer, case, action, cmd) != (
            "fixture-token",
            self.case,
            "read",
            {"snapshot_hash": self.snap},
        ) or self.denied:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        return {"serialized": self.serialized}

    def policy(self, *, bearer, case_id, document_id, version_id):
        assert (bearer, case_id) == ("fixture-token", self.case)
        assert any(row["document_id"] == document_id and row["version_id"] == version_id for row in self.rows)
        return RightsPolicy(1, "synthetic", {"process": self.process, "export": self.export})

    def read(self, *, bearer, case_id, document_id, version_id):
        assert bearer == "fixture-token" and case_id == self.case
        self.calls.append(version_id)
        if self.change_during_read and version_id == self.version:
            self.path.rename(self.path.with_suffix(".removed"))
        return self.data[version_id]

    def save(self):
        self.path.write_text(self.packet.model_dump_json(), encoding="utf-8")


def rig(tmp, lang="fr", configure=True, *, anchor_example=None):
    store = Fixture(tmp, lang, anchor_example=anchor_example)
    app = FastAPI()
    app.include_router(create_judgment_router(store, tmp if configure else None))

    @app.exception_handler(AccessRejected)
    async def denied(req, err):
        return JSONResponse({"error": err.code.value}, status_code=err.http_status)

    return (
        store,
        TestClient(app),
        f"/v2/matters/{store.case}/briefs/{store.brief}/dossier/snapshots/{store.snap}/judgments",
    )


HEAD = {"Authorization": "Bearer fixture-token"}


@pytest.mark.parametrize("language", ["fr", "nl"])
@pytest.mark.parametrize(
    ("separator", "want"),
    [
        ("9 ", 412), (".9 ", 412), ("x ", 412), ("/9 ", 412),
        (" ; ECLI:BE:DEMO:2026:ARR.20260512.09 : ", 412),
        (", ", 200), (". ", 200), (" : ", 200), (": ", 200),
    ],
)
def test_original_word_owns_the_whole_ecli_before_the_quote(tmp_path, language, separator, want):
    def example(q):
        selected = replace(q, raw=q.ecli)
        return selected, selected.raw + separator + selected.quotation

    s, c, url = rig(tmp_path, language, anchor_example=example)
    for path in (url, url + "/export"):
        r = c.get(path, headers=HEAD)
        assert r.status_code == want, r.text
        if want == 200:
            assert r.json()["rows"][0]["wording"] == "matches_court_wording_only"
        else:
            assert s.version not in s.calls  # refuse before reading the wrong judgment
            assert s.packet.entries[0].citation.quotation not in r.text


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_signed_selected_judgment_report_and_export(tmp_path, language):
    s, c, url = rig(tmp_path, language)
    assert c.get(url).status_code == 401
    res = c.get(url, headers=HEAD)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["snapshot"] == s.snap and data["rows"][0]["wording"] == "matches_court_wording_only"
    assert data["rows"][0]["holding"] == "lawyer_review_required"
    res = c.get(url + "/export", headers=HEAD)
    assert res.status_code == 200 and "attachment" in res.headers["content-disposition"]
    assert res.json() == data and "no-store" in res.headers["cache-control"]
    n = len(s.calls)
    s.export = False
    assert c.get(url + "/export", headers=HEAD).status_code in (403, 404) and len(s.calls) == n
    s.process = False
    assert c.get(url, headers=HEAD).status_code in (403, 404) and len(s.calls) == n


@pytest.mark.parametrize(
    "mutation",
    [
        "tampered_original",
        "tampered_receipt",
        "cross_matter",
        "wrong_brief",
        "withdrawn",
        "during_render",
        "drift",
        "unreviewed",
        "missing",
        "invalid_operator_packet",
    ],
)
def test_current_rights_and_draft_anchors_fail_closed(tmp_path, mutation):
    s, c, url = rig(tmp_path)
    entry = s.packet.entries[0]
    if mutation == "withdrawn":
        s.packet = s.packet.model_copy(
            update={"entries": (entry.model_copy(update={"source_copy": replace(entry.source_copy, state="withdrawn")}),)}
        )
        s.save()
    elif mutation == "during_render":
        s.change_during_read = True
    elif mutation == "cross_matter":
        url = url.replace(s.case, str(uuid4()))
    elif mutation == "wrong_brief":
        url = url.replace(s.brief, str(uuid4()))
    elif mutation == "tampered_original":
        s.data[s.version] += b"!"
    elif mutation == "tampered_receipt":
        s.serialized += " "
    elif mutation == "drift":
        s.rows[1]["sha256"] = "f" * 64
    elif mutation == "unreviewed":
        s.packet = s.packet.model_copy(update={"entries": (entry.model_copy(update={"paragraph_start": 2}),)})
        s.save()
    elif mutation == "missing":
        s.path.unlink()
    else:
        s.path.write_text("invalid", encoding="utf-8")
    r = c.get(url, headers=HEAD)
    if mutation == "withdrawn":
        assert r.status_code == 200 and r.json()["rows"][0]["identity"] == "copy_withdrawn"
        assert not r.json()["rows"][0]["excerpt"] and s.version not in s.calls
    elif mutation == "missing":
        assert r.status_code == 200 and r.json()["state"] == "no_reviewed_selection" and not s.calls
    else:
        assert r.status_code in {403, 404, 409, 412, 503}
    assert entry.citation.quotation not in r.text


def test_unconfigured_remains_authenticated_and_never_opens_bytes(tmp_path):
    s, c, url = rig(tmp_path, configure=False)
    assert c.get(url, headers=HEAD).json()["state"] == "not_configured"
    assert c.get(url, headers={"Authorization": "Bearer invalid"}).status_code in (403, 404)
    assert not s.calls
