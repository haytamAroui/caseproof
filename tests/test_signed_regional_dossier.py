"""Offline held synthetic originals, actual operator policy verifier + HTTP router, no published law."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from application.litigation.corpus import ArticleRecord
from application.litigation.corpus_release import Candidate, ReleaseLedger, SourceObservation
from application.litigation.issuing_authorities import ACT, AMEND_ID, ARTICLE, BASE_ID, COLLECTION, REGISTRY
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    IssueIdentity,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    Relation,
    Representation,
)
from application.litigation.regional_draft_lookup import regional_anchors
from application.litigation.reviewed_corpus_pack import canonical, digest
from application.litigation.reviewed_selection import PublicationBinding
from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import DossierStore
from apps.api.regional_dossier_routes import create_regional_dossier_router
from infrastructure.legal_sources.regional.signed_vlaamse import regional_from_env
from infrastructure.legal_sources.regional.vlaamse_codex import AmendmentChain, Proof, chain_pin

CASE = "case-regional"
BRIEF = "brief-7"
SNAP = "1" * 64
TEXT = "Getuigen kunnen een blauwe testmap indienen."
CLAIM = "Artikel I.2 van het Bestuursdecreet van 7 december 2018 [NL], versie op 2021-09-01: «" + TEXT + "»"
CHECKS = frozenset(
    {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"}
)


def install(tmp_path):
    root = tmp_path / "store"
    obj = root / "objects"
    obj.mkdir(parents=True)
    pk = Ed25519PrivateKey.generate()
    active = tmp_path / "current-policy"
    now = datetime.now(UTC)
    start = now - timedelta(days=1)
    end = now + timedelta(days=2)

    def save(raw):
        d = digest(raw)
        (obj / d).write_bytes(raw)
        return d

    approvals = {}

    def proof(numac, resource, issued, rel, parent):
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=100)
        writer.add_metadata({"/Title": "TEST ONLY " + numac})
        buf = BytesIO()
        writer.write(buf)
        pdf_hash = save(buf.getvalue())
        issue = IssueIdentity(numac, issued, "fixture-issue-" + numac, "nl")
        art = PublicationArtifact(pdf_hash, Representation.ORIGINAL_ISSUE, issue, 1)
        link = PublicationEvidence(BASE_ID, ARTICLE, issue, rel, pdf_hash, 1, "TEST-1", parent_link_id=parent)
        a = ProvenanceApproval("reviewer", link, "review-" + numac, CHECKS)
        receipt = save(
            PublicationBinding(link, art, a, EditionRightsRegistry(()), lambda _: b"").receipt_bytes()
        )
        approvals[receipt] = {
            "publication_resource_id": resource,
            "reviewer_id": "reviewer",
            "receipt_reference": a.receipt_reference,
            "checks": sorted(CHECKS),
        }
        return Proof(link, art, a), receipt

    base, b = proof("2018032457", BASE_ID, date(2018, 12, 19), Relation.ENACTED_BY, None)
    amendment, a = proof(
        "2021021275", AMEND_ID, date(2021, 7, 8), Relation.AMENDED_BY, base.approval.receipt_reference
    )
    chain = AmendmentChain(
        base, amendment, "2", "2019040049", "reviewed_no_change_to_selected_provision", "reviewed-correction"
    )
    source = "Fictional Dutch source with reviewed offset.\n" + TEXT + "\nNo actual law."
    d = save(source.encode())
    acquired = start.isoformat()
    rec = ArticleRecord(
        ACT,
        ARTICLE,
        "nl",
        "synthetic-2021",
        REGISTRY.require(BASE_ID).url,
        acquired,
        True,
        d,
        TEXT,
        digest(TEXT.encode()),
        source_artifact_kind="official_text_capture",
    )
    config = LegalCorpusConfig((rec,), {}, {ACT: rec.version})
    catalog = save(
        canonical(
            {
                "schema_version": 1,
                "purpose": "reviewed_publication_history",
                "reviewed_as_of": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "corpus_pack_sha256": config.pack_sha256,
                "histories": [
                    {
                        "act": ACT,
                        "article": ARTICLE,
                        "language": "nl",
                        "subdivision": "titel-I",
                        "coverage_from": "2021-08-01",
                        "coverage_until_exclusive": "2022-01-01",
                        "intervals": [
                            {
                                "edition_id": "reviewed-test-2021",
                                "pack_version": rec.version,
                                "source_sha256": d,
                                "article_sha256": rec.derived_sha256,
                                "source_evidence_sha256": chain_pin(chain),
                                "effective_from": "2021-08-01",
                                "effective_to_exclusive": "2022-01-01",
                            }
                        ],
                    }
                ],
            }
        )
    )
    h = {
        "collection": COLLECTION,
        "resource": BASE_ID,
        "act": ACT,
        "article": ARTICLE,
        "language": "nl",
        "representation": "reviewed_utf8_text_capture",
        "version": rec.version,
        "acquired_at": acquired,
        "original_sha256": d,
        "article_sha256": rec.derived_sha256,
        "start": source.index(TEXT),
        "end": source.index(TEXT) + len(TEXT),
        "source_uri": rec.source_uri,
        "logical_sha256": config.pack_sha256,
        "catalog_sha256": catalog,
        "enactment_receipt": b,
        "amendment_receipt": a,
        "erratum_receipt": "reviewed-correction",
        "chain_sha256": chain_pin(chain),
    }
    m = save(canonical(h))
    rights = [
        {
            "artifact_sha256": artifact,
            "scope": scope,
            "version": 1,
            "basis": "synthetic-only",
            "starts_at": start.isoformat(),
            "expires_at": end.isoformat(),
            "permitted": (["display", "extract"] if artifact == d else ["promote"]),
        }
        for artifact in (d, base.artifact.sha256, amendment.artifact.sha256)
        for scope in (CASE, COLLECTION)
    ]
    cand = Candidate(
        m,
        d,
        "regional-fixture",
        "source-operator",
        (
            SourceObservation(BASE_ID, d, rec.derived_sha256, 1),
            SourceObservation(AMEND_ID, amendment.artifact.sha256, a, 1),
        ),
        (BASE_ID + ":" + ARTICLE, AMEND_ID + ":2"),
    )
    r = cand.digest
    p = {
        "schema_version": 1,
        "purpose": "caseproof-reviewed-vlaamse-codex",
        "enabled_reviewers": ["reviewer"],
        "releases": {
            r: {
                "manifest_sha256": m,
                "original_sha256": d,
                "review_basis": "synthetic-cross-check",
                "dataset_scope": "synthetic_rehearsal",
            }
        },
        "approvals": approvals,
        "registry": {
            rid: {
                "allowed": ["promote", "extract", "display"],
                "starts_at": start.isoformat(),
                "expires_at": end.isoformat(),
                "basis": "disposable-review",
            }
            for rid in (BASE_ID, AMEND_ID)
        },
        "rights": rights,
        "errata": {
            "reviewed-correction": {
                "reviewer": "reviewer",
                "numac": "2019040049",
                "outcome": "reviewed_no_change_to_selected_provision",
                "base": b,
                "amendment": a,
            }
        },
    }

    def authorise():
        raw = canonical(p)
        (root / "law-policy.json").write_bytes(raw)
        (root / "law-policy.ed25519").write_bytes(pk.sign(raw))
        active.write_text(digest(raw))

    authorise()
    ledger = ReleaseLedger(
        root / "releases.sqlite3",
        authorize=lambda actor, op: (
            (actor, op)
            in {
                ("source-operator", "acquire"),
                ("reviewer", "review"),
                ("publisher", "publish"),
                ("rights-admin", "rights"),
                ("rights-admin", "withdraw"),
            }
        ),
        verify_reviewed_candidate=lambda candidate, basis, at: (
            candidate == cand and basis == "synthetic-cross-check"
        ),
    )
    for rid in (BASE_ID, AMEND_ID):
        ledger.record_rights(
            rid, 1, allowed=True, expires=end, actor="rights-admin", reason="synthetic", now=now
        )
    ledger.stage(cand, now=now)
    ledger.review(
        r,
        review_version=1,
        reviewer="reviewer",
        approved=True,
        basis="synthetic-cross-check",
        expires=end,
        now=now,
    )
    ledger.publish(r, expected=(None, 0), publisher="publisher", reason="test only", now=now)
    import json

    env = {
        "CASEPROOF_VLAAMSE_CODEX_ROOT": str(root),
        "CASEPROOF_VLAAMSE_CODEX_MATTER_PINS": json.dumps({CASE: r}),
        "CASEPROOF_VLAAMSE_CODEX_POLICY_PIN_FILE": str(active),
        "CASEPROOF_VLAAMSE_CODEX_POLICY_PUBLIC_KEY": pk.public_key().public_bytes_raw().hex(),
        "CASEPROOF_VLAAMSE_CODEX_SYNTHETIC_ACCEPTANCE": "YES",
    }
    return regional_from_env(env), env, p, authorise, ledger, r


def docx(text):
    from docx import Document

    d = Document()
    for paragraph in text.split("\n"):
        d.add_paragraph(paragraph)
    b = BytesIO()
    d.save(b)
    return b.getvalue()


def app(tmp_path, claim=CLAIM):
    svc, env, p, authorise, ledger, r = install(tmp_path)
    raw = docx(claim)
    frozen = {
        "case_id": CASE,
        "brief_id": BRIEF,
        "snapshot_hash": SNAP,
        "coverage": {"reviewed_vlaamse_codex": svc.freeze(CASE)},
        "sources": [
            {
                "role": "draft",
                "version_id": BRIEF,
                "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "document_id": "doc",
                "byte_length": len(raw),
                "sha256": digest(raw),
            },
            {"role": "exhibit", "document_id": "untouched", "version_id": "unused", "sha256": "8" * 64},
        ],
    }
    store = Mock(spec=DossierStore)
    store.rights_gate = object()

    def reopen(bearer, case, brief, snapshot):
        if (bearer, case, brief, snapshot) != ("reviewer", CASE, BRIEF, SNAP):
            raise HTTPException(404)
        return frozen, raw

    store.client = Mock()
    store.client.library.read.return_value = raw
    store.source_original.side_effect = lambda bearer, case, brief, version: (
        dict(frozen["sources"][0]),
        store.client.library.read(bearer=bearer, case_id=case, document_id="doc", version_id=version),
    )
    store.reopen.side_effect = AssertionError("all-originals read forbidden")
    store.frozen_report.side_effect = lambda *args: reopen(*args)[0]
    store.receipt.side_effect = lambda v: digest(canonical(v))
    a = FastAPI()
    a.include_router(create_regional_dossier_router(store, svc))

    @a.exception_handler(AccessRejected)
    async def masked(req, err):
        return JSONResponse({"error": err.code.value}, status_code=err.http_status)

    return TestClient(a), p, authorise, ledger, r, frozen, store


BASE = f"/v2/matters/{CASE}/briefs/{BRIEF}/dossier/snapshots/{SNAP}/regional-law"
HDR = {"Authorization": "Bearer reviewer"}


def test_signed_regional_snapshot_source_passage_rights_withdrawal_and_isolation(tmp_path):
    c, p, approve, ledger, r, frozen, store = app(tmp_path)
    initial = c.get(BASE, headers=HDR)
    assert initial.status_code == 200, initial.text
    data = initial.json()
    ref = data["rows"][0]["reference_id"]
    assert (
        data["source"]["dataset_scope"] == "synthetic_rehearsal"
        and data["rows"][0]["reason"] == "not_checked"
    )
    url = BASE + "/" + ref
    assert c.get(BASE.replace(CASE, "other"), headers=HDR).status_code == 404
    assert c.get(BASE.replace(SNAP, "b" * 64), headers=HDR).status_code == 404
    assert c.get(url + "/check", headers={"Authorization": "Bearer other"}).status_code == 404
    checked = c.get(url + "/check", headers=HDR)
    assert checked.status_code == 200, checked.text
    row = checked.json()["rows"][0]
    assert (row["reason"], row["quote_status"], row["edition_id"]) == (
        "dated_edition_evidence_bound",
        "quote_located",
        "reviewed-test-2021",
    )
    assert TEXT not in checked.text and checked.json()["legal_applicability"] == "not_assessed"
    passage = c.get(url + "/passage", headers=HDR)
    assert passage.status_code == 200 and passage.json()["rows"][0]["text"] == TEXT
    assert passage.headers["cache-control"] == "private, no-store"
    old = frozen["coverage"].copy()
    # Matter rights are separate from collection permissions.
    right = next(g for g in p["rights"] if g["scope"] == CASE and "display" in g["permitted"])
    right["permitted"] = ["extract"]
    approve()
    denied = c.get(url + "/passage", headers=HDR)
    assert denied.status_code == 409 and TEXT not in denied.text
    right["permitted"] = ["display", "extract"]
    approve()
    ledger.withdraw(r, actor="rights-admin", reason="test", now=datetime.now(UTC))
    assert c.get(url + "/passage", headers=HDR).status_code == 409 and frozen["coverage"] == old
    assert store.require_current_processing_scope.called


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        (CLAIM.replace("NL", "FR"), "language_outside_reviewed_coverage"),
        (CLAIM.replace("[NL]", ""), "explicit_language_required"),
        (CLAIM.replace("versie op 2021-09-01", ""), "explicit_date_required"),
        (CLAIM.replace("2021-09-01", "2024-10-10"), "outside_bounded_amendment_coverage"),
        (CLAIM.replace(" [NL]", " en het Burgerlijk Wetboek [NL]"), "instrument_or_locator_ambiguous"),
        (CLAIM.replace("I.2 ", "I.3 "), "provision_outside_reviewed_coverage"),
        (CLAIM.replace("blauwe", "rode"), "quote_not_located"),
    ],
)
def test_real_route_distinguishes_issuer_language_date_and_wrong_word(tmp_path, claim, expected):
    c, _, _, _, _, _, _ = app(tmp_path, claim)
    ref = c.get(BASE, headers=HDR).json()["rows"][0]["reference_id"]
    x = c.get(BASE + "/" + ref + "/check", headers=HDR)
    assert x.status_code == 200, x.text
    row = x.json()["rows"][0]
    assert expected in (row["reason"], row["quote_status"])
    if expected != "quote_not_located":
        assert c.get(BASE + "/" + ref + "/passage", headers=HDR).status_code == 409


def test_regional_only_on_explicit_selection_and_current_review(tmp_path):
    service, env, p, update, _, _ = install(tmp_path)
    assert regional_from_env({}) is None and service.freeze("other") is None
    no_rehearsal = dict(env)
    no_rehearsal.pop("CASEPROOF_VLAAMSE_CODEX_SYNTHETIC_ACCEPTANCE")
    with pytest.raises(ValueError):
        regional_from_env(no_rehearsal).freeze(CASE)
    assert not regional_anchors("Artikel I.2 op een Nederlandstalig dossier in Brussel")
    assert not regional_anchors(
        "Een partij schreef: «Artikel I.2 van het Bestuursdecreet van 7 december 2018»."
    )
    pin = service.freeze(CASE)
    anchor = regional_anchors(CLAIM)[0]
    p["enabled_reviewers"] = []
    update()
    with pytest.raises(ValueError):
        service.inspect(CASE, frozen=pin, anchor=anchor, passage=True)


def test_actual_dossier_store_persists_regional_pin_in_the_hashed_revision_only(tmp_path):
    import json

    from tests.signed_composed_rig import docx_without_custom_xml

    svc, _, _, _, _, _ = install(tmp_path)
    draft = docx_without_custom_xml([CLAIM])
    sent = {}

    class LiveLoad(DossierStore):
        def __init__(self):
            self.receipt_key = b"fixture-runtime-key"
            self.regional_law = svc

        def rpc(self, bearer, case, action, data=None):
            if action == "context":
                return {"bundle_signature": "held-fixture"}
            if action == "snapshot":
                sent.update(data)
                return {}
            raise AssertionError(action)

        def sources(self, bearer, case, *, inspect_pdf=True):
            return ([{"role": "draft", "version_id": BRIEF, "sha256": digest(draft)}], {BRIEF: draft})

    app = LiveLoad()
    report, _ = app.load("reviewer", CASE, BRIEF)
    frozen = report["coverage"]["reviewed_vlaamse_codex"]
    assert frozen == svc.freeze(CASE) and frozen["dataset_scope"] == "synthetic_rehearsal"
    assert digest(sent["serialized"].encode()) == sent["snapshot_hash"]
    assert json.loads(sent["serialized"])["coverage"]["reviewed_vlaamse_codex"] == frozen
    assert "derived_text" not in frozen and "text" not in frozen
    assert app.verify_receipt(
        {k: v for k, v in report.items() if k not in ("server_receipt", "snapshot_hash")},
        report["server_receipt"],
    )


def test_denied_processing_never_reads_raw_original_and_only_draft_ever_read(tmp_path):
    c, _, _, _, _, frozen, store = app(tmp_path)
    store.require_current_processing_scope.side_effect = HTTPException(403)
    assert c.get(BASE, headers=HDR).status_code == 403
    store.client.library.read.assert_not_called()
    store.require_current_processing_scope.side_effect = None
    assert c.get(BASE, headers=HDR).status_code == 200
    store.client.library.read.assert_called_once_with(
        bearer="reviewer", case_id=CASE, document_id="doc", version_id=BRIEF
    )
    frozen["sources"][0]["sha256"] = "9" * 64
    assert c.get(BASE, headers=HDR).status_code == 404


def test_withdrawn_release_does_not_break_unrelated_dossier_checks(tmp_path):
    service, _, _, _, ledger, r = install(tmp_path)
    previous = service.freeze_for_dossier(CASE)
    ledger.withdraw(r, actor="rights-admin", reason="test", now=datetime.now(UTC))
    assert service.freeze_for_dossier(CASE) == {
        "schema": "caseproof-regional-unavailable-v1",
        "source_status": "unavailable",
        "collection": previous["collection"],
    }
    assert service.freeze_for_dossier("not-configured") is None


@pytest.mark.parametrize("language", ["fr", "nl"])
@pytest.mark.parametrize(
    "placement",
    [
        "after_act",
        "after_act_para",
        "after_language",
        "after_quote",
        "inside_article",
        "unknown_code",
        "nearby",
        "before_article",
        "after_date",
        "unpaired_delimiter",
    ],
)
def test_signed_route_must_never_bind_a_subdivision_to_whole_article(tmp_path, language, placement):
    day = "version au" if language == "fr" else "versie op"
    lead = "Selon l'article" if language == "fr" else "Volgens artikel"
    connector = "du" if language == "fr" else "van het"
    act = "Bestuursdecreet van 7 december 2018"
    clause = f"{lead} I.2 {connector} {act} [NL], {day} 2021-09-01: «{TEXT}»."
    sub = "alinéa 99" if language == "fr" else "lid 999"
    bad = {
        "after_act": clause.replace(act, f"{act}, {sub}"),
        "after_act_para": clause.replace(
            act, act + (", paragraphe 99" if language == "fr" else ", paragraaf 99")
        ),
        "after_language": clause.replace("[NL]", f"[NL], {sub}"),
        "after_quote": clause[:-1] + " (§ 99).",
        "inside_article": clause.replace("I.2 ", "I.2, paragraaf 99 "),
        "unknown_code": clause.replace("[NL]", "(zz. 999) [NL]"),
        "before_article": f"{sub}: {clause}",
        "after_date": clause.replace("2021-09-01:", f"2021-09-01, {sub}:"),
        "unpaired_delimiter": clause.replace("[NL]", "[NL)"),
        "nearby": clause
        + (
            " Voir article 8.4 du Code civil." if language == "fr" else " Zie artikel 8.4 Burgerlijk Wetboek."
        ),
    }[placement]
    # The second, explicitly bound paragraph is independently valid; it must
    # neither repair the first reference nor lose its own authentic quotation.
    c, _, _, _, _, _, _ = app(tmp_path, bad + "\n" + clause)
    got = c.get(BASE, headers=HDR)
    assert got.status_code == 200 and len(got.json()["rows"]) == 2, got.text
    for i, initial in enumerate(got.json()["rows"]):
        ref = initial["reference_id"]
        row = c.get(BASE + "/" + ref + "/check", headers=HDR).json()["rows"][0]
        passage = c.get(BASE + "/" + ref + "/passage", headers=HDR)
        if i == 0:
            assert row["edition_id"] is None and row["quote_status"] == "not_compared"
            assert row["reason"] == (
                "instrument_or_locator_ambiguous"
                if placement in ("nearby", "inside_article")
                else "subdivision_or_context_not_supported"
            )
            assert passage.status_code == 409 and TEXT not in passage.text
        else:
            assert row["reason"] == "dated_edition_evidence_bound" and row["quote_status"] == "quote_located"
            assert passage.status_code == 200 and passage.json()["rows"][0]["text"] == TEXT


def test_express_subdivision_inside_quote_is_not_part_of_the_reference():
    quoted = CLAIM.replace(TEXT, "Zie lid 999 en paragraaf 99.")
    (anchor,) = regional_anchors(quoted)
    assert anchor.problem is None and anchor.quote == "Zie lid 999 en paragraaf 99."
