"""Existing dossier path now freezes legal observations with the exhibit report."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.frontend_contract import DossierView
from application.litigation.legal_references import load_corpus_config
from application.litigation.report_projection import render_dossier_export
from apps.api.dossier_journey import DossierStore
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_legal_reference_adversarial import DERIVED, corpus


def test_pinned_legal_rows_are_part_of_frozen_dossier_and_export(tmp_path: Path) -> None:
    config = load_corpus_config(corpus(tmp_path))
    assert not config.failures
    draft = docx_without_custom_xml(
        [
            "Article 8.999 du Code civil.",
            "Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »",
            f"Article 8.5 du Code civil : « {DERIVED} » (version au 1er janvier 1970).",
            "Voir pièce 7, p. 12.",
            "En vertu de l'article 7.1 du contrat cadre, la somme est due.",
            "Krachtens artikel 7.1 van de raamovereenkomst is betaling vereist.",
        ]
    )
    sent: dict[str, Any] = {}

    class LocalDossier(DossierStore):
        def __init__(self) -> None:
            self.receipt_key = b"fixture-secret"
            self.legal_corpus_for = lambda case: config if case == "case" else None

        def rpc(self, bearer, case, action, data=None):  # type: ignore[no-untyped-def]
            if action == "context":
                return {"bundle_signature": "fixture"}
            if action == "snapshot":
                assert data is not None
                sent.update(data)
                return {}
            raise AssertionError(action)

        def sources(self, bearer, case, *, inspect_pdf=True):  # type: ignore[no-untyped-def]
            return (
                [{"role": "draft", "version_id": "draft", "sha256": hashlib.sha256(draft).hexdigest()}],
                {"draft": draft},
            )

    report, _ = LocalDossier().load("fixture", "case", "draft")
    parsed = DossierView.model_validate(report)
    legal = parsed.legal_check
    assert legal is not None and legal.corpus_pack_sha256 == config.pack_sha256
    assert legal.claim_support == "not_assessed"
    assert all("7.1" not in row.citation for row in legal.rows)
    assert [r.status for r in legal.rows if r.article] == ["UNVERIFIED", "FAIL", "UNDETERMINED"]
    assert parsed.findings and parsed.findings[0].literal == "pièce 7"
    assert legal.rows[1].source_sha256 == config.records[0].derived_sha256
    assert legal.rows[2].reason == "requested_version_absent_from_chosen_corpus"
    assert legal.rows[2].source_sha256 is None
    assert hashlib.sha256(sent["serialized"].encode()).hexdigest() == sent["snapshot_hash"]
    assert "quotation_absent_from_corpus_article_text" in sent["serialized"]
    assert "requested_version_absent_from_chosen_corpus" in render_dossier_export(
        {**report, "human_decisions": []},
        "markdown",
    )


def test_dossier_legal_check_distinguishes_unavailable_corpus_and_skipped_scope(tmp_path: Path) -> None:
    assert build_dossier_legal_check({}, None)["status"] == "not_configured"
    config = load_corpus_config(corpus(tmp_path))
    result = build_dossier_legal_check({"word/document.xml": "a" * 300_001}, config)
    assert result["status"] == "partial_scope"
    assert result["rows"] == [] and result["skipped_regions"] == ["word/document.xml"]


def test_legal_review_is_recorded_on_old_snapshot_but_not_transferred_to_recheck(tmp_path: Path) -> None:
    import json
    from uuid import uuid4

    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from application.litigation.finding_drift import explain_finding_drift
    from application.litigation.release_completeness import release_completeness
    from apps.api.dossier_journey import create_dossier_router

    cfg = load_corpus_config(corpus(tmp_path))
    drafts = {
        "draft-1": docx_without_custom_xml(
            ["Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »"]
        ),
        "draft-2": docx_without_custom_xml([f"Article 8.5 du Code civil : « {DERIVED} »"]),
    }

    class ReviewStore(DossierStore):
        def __init__(self) -> None:
            self.receipt_key = b"fixture-secret"
            self.legal_corpus_for = lambda _: cfg
            self.current = "draft-1"
            self.reports: dict[str, dict[str, Any]] = {}
            self.rows: dict[str, list[dict[str, Any]]] = {}

        def current_draft_version(self, bearer: str, case: str) -> str:
            return self.current

        def sources(self, bearer, case, *, inspect_pdf=True):  # type: ignore[no-untyped-def]
            raw = drafts[self.current]
            return (
                [{"role": "draft", "version_id": self.current, "sha256": hashlib.sha256(raw).hexdigest()}],
                {self.current: raw},
            )

        def reopen(self, bearer, case, brief, snapshot):  # type: ignore[no-untyped-def]
            if self.current != brief or self.reports[snapshot]["brief_id"] != brief:
                raise HTTPException(409, "stale")
            return self.reports[snapshot], drafts[brief]

        def rpc(self, bearer, case, action, data=None):  # type: ignore[no-untyped-def]
            if action == "context":
                return {"bundle_signature": "fixture"}
            assert data is not None
            snapshot = data["snapshot_hash"]
            if action == "snapshot":
                self.reports[snapshot] = {**json.loads(data["serialized"]), "snapshot_hash": snapshot}
                return {}
            if action == "decisions":
                return {"decisions": self.rows.get(snapshot, [])}
            if action == "review":
                row = {k: v for k, v in data.items() if k != "snapshot_hash"}
                row.update({"reviewer_id": "test-lawyer", "timestamp": "2026-12-04T14:00:00Z"})
                self.rows.setdefault(snapshot, []).append(row)
                return {k: row[k] for k in ("request_id", "reviewer_id", "reference_id", "decision")}
            raise AssertionError(action)

    store = ReviewStore()
    app = FastAPI()
    app.include_router(create_dossier_router(store))
    client = TestClient(app)
    auth = {"Authorization": "Bearer fixture"}
    base = "/v2/matters/case/briefs/"
    v1 = base + "draft-1/dossier"
    old = client.post(v1 + "/recheck", headers=auth).json()
    old_legal = next(f for f in old["findings"] if f["legal_status"] == "FAIL")
    assert old["coverage"]["references_detected"] == 0
    assert old["coverage"]["legal_findings_for_review"] == len(old["findings"])
    request = str(uuid4())
    write_headers = {**auth, "If-Match": "snapshot_id:" + old["snapshot_hash"], "Idempotency-Key": request}
    body = {
        "snapshot_hash": old["snapshot_hash"],
        "reference_id": old_legal["reference_id"],
        "request_id": request,
        "decision": "CONFIRMED_SUPPORTED",
        "rationale": "Review of pinned law text.",
        "reviewed_region_ids": [],
    }
    assert client.post(v1 + "/reviews", headers=write_headers, json=body).status_code == 409
    body["decision"] = "CONFIRMED_CONTRADICTED"
    receipt = client.post(v1 + "/reviews", headers=write_headers, json=body)
    assert receipt.status_code == 200 and receipt.json()["reviewer_id"] == "test-lawyer"
    ledger = client.get(v1 + "/reviews", params={"snapshot_hash": old["snapshot_hash"]}, headers=auth).json()
    assert ledger["decisions"][0]["reference_id"] == old_legal["reference_id"]
    assert release_completeness({**old, "human_decisions": ledger["decisions"]})["reviewed_findings"] == 1

    store.current = "draft-2"
    assert client.post(v1 + "/reviews", headers=write_headers, json=body).status_code == 412
    v2 = base + "draft-2/dossier"
    new = client.post(v2 + "/recheck", headers=auth).json()
    assert new["snapshot_hash"] != old["snapshot_hash"]
    assert not any(f["legal_status"] == "FAIL" for f in new["findings"])
    assert (
        client.get(v2 + "/reviews", headers=auth, params={"snapshot_hash": new["snapshot_hash"]}).json()[
            "decisions"
        ]
        == []
    )
    drift = explain_finding_drift(old, new)
    assert drift["review_transfer"] == "never"
    assert any("legal_observation_changed" in row["reasons"] for row in drift["rows"])


def test_frozen_draft_context_keeps_earlier_qualifiers_or_marks_truncation(tmp_path: Path) -> None:
    config = load_corpus_config(corpus(tmp_path))
    assert not config.failures
    disclaimer = "The following statement is disputed. "
    citation = " Article 8.5 du Code civil."
    complete = disclaimer + "context " * 35 + citation
    clipped = disclaimer + "context " * 150 + citation
    result = build_dossier_legal_check({"word/document.xml": complete + "\n" + clipped}, config)
    first, second = result["rows"]
    assert first["draft_context"] == complete
    assert first["draft_context_truncated"] is False
    assert second["draft_context_truncated"] is True
    assert second["draft_context"] != clipped


def test_signed_dossier_never_assembles_an_unselected_edition_across_fr_nl(tmp_path: Path) -> None:
    from dataclasses import replace

    config = load_corpus_config(corpus(tmp_path))
    fr = config.records[0]
    # The FR and NL entries capture the same provision from different editions.
    # An unpinned dossier must not silently combine these partial versions.
    nl = replace(fr, language="nl", version="v2")
    unpinned = replace(config, records=(fr, nl), chosen_versions={})
    pinned = replace(unpinned, chosen_versions={fr.act: fr.version})
    regions = {"word/document.xml": (
        "Article 8.5 du Code civil.\n"
        "Artikel 8.5 van het Burgerlijk Wetboek.\n"
        "Article 8.999 du Code civil."
    )}
    unresolved = build_dossier_legal_check(regions, unpinned)
    assert [(row["status"], row["reason"]) for row in unresolved["rows"]] == [
        ("UNDETERMINED", "several_declared_versions_none_chosen"),
        ("UNDETERMINED", "several_declared_versions_none_chosen"),
        ("UNVERIFIED", "article_absent_from_chosen_corpus"),
    ]
    assert all(row["source_sha256"] is None for row in unresolved["rows"])

    selected = build_dossier_legal_check(regions, pinned)
    assert selected["corpus_pack_sha256"] != unresolved["corpus_pack_sha256"]
    assert selected["rows"][0]["corpus_version"] == fr.version
    assert selected["rows"][0]["source_sha256"] == fr.derived_sha256
    assert selected["rows"][1]["reason"] == "requested_version_absent_from_chosen_corpus"
    assert selected["rows"][1]["source_sha256"] is None
    assert selected["claim_support"] == "not_assessed"


def test_explicit_dated_edition_prevents_wrong_pinned_substitution(tmp_path: Path) -> None:
    from dataclasses import replace

    config = load_corpus_config(corpus(tmp_path))
    fr = config.records[0]
    config = replace(config, records=(fr, replace(fr, language="nl")))
    fr_cite = "Article 8.5 du Code civil"
    nl_cite = "Artikel 8.5 van het Burgerlijk Wetboek"
    quote = DERIVED.removeprefix("Art. 8.5. ")
    draft = "\n".join((
        f"{fr_cite}, tel qu’il était en vigueur le 1er janvier 2021.",
        f"{fr_cite} : «{quote}» (en vigueur à la date des faits).",
        f"{nl_cite}, zoals van kracht op 1 januari 2021.",
        f"{nl_cite} ten tijde van de feiten.",
        f"{fr_cite} : «{quote}» (version 2020).",
        f"{fr_cite} : «{quote}» (version de 2020).",
        f"{nl_cite} : «{quote}» (versie van 2020).",
        f"{nl_cite} : «{quote}» (versie 2020).",
        f"{fr_cite}. Le contrat est en vigueur le 1er janvier 2021.",
        f"{nl_cite}. De overeenkomst was van kracht op 1 januari 2021.",
    ))
    result = build_dossier_legal_check({"word/document.xml": draft}, config)
    waiting = result["rows"][:8]
    assert len(waiting) == 8
    for row in waiting:
        assert row["status"] == "UNDETERMINED" and row["reason"] == "requested_version_absent_from_chosen_corpus"
        assert row["corpus_version"] is row["source_sha256"] is row["semantic_advisory"] is None
    assert len(result["rows"]) == 10
    for row in result["rows"][8:]:
        assert row["reason"] == "article_exists_in_corpus_no_quotation_checked_claim_not_verified"
        assert row["corpus_version"] == fr.version and row["source_sha256"] == fr.derived_sha256
    assert result["claim_support"] == "not_assessed"


def test_new_dossier_edition_guard_does_not_change_legacy_offline_replay(tmp_path: Path) -> None:
    from dataclasses import replace

    from application.litigation.legal_references import check_legal_references

    config = load_corpus_config(corpus(tmp_path))
    fr = config.records[0]
    other_article = replace(fr, article="8.6", version="v2")
    records = (fr, other_article)
    text = "Article 8.5 du Code civil."
    legacy, = check_legal_references(text, records, config.act_aliases, strict=True, v3=True, authority=True)
    assert legacy.corpus_version == "v1"
    new, = check_legal_references(
        text, records, config.act_aliases, strict=True, v3=True,
        authority=True, require_consistent_edition=True,
    )
    assert new.reason == "several_declared_versions_none_chosen"
    assert new.corpus_version is None


def test_pinned_quote_and_condition_lead_do_not_establish_legal_support(tmp_path: Path) -> None:
    quote = "Le juge peut prolonger le délai."
    exception = "Cette règle ne s’applique pas si le jugement est définitif."
    source = f"Art. 8.5. {quote} {exception}"
    config = load_corpus_config(corpus(tmp_path, derived=source, page=source, body="Le juge"))
    assert not config.failures
    citation = "Article 8.5 du Code civil"
    claim = "Il en résulte que le juge peut prolonger le délai."
    draft = f"{citation} : «{quote}»\n{claim}"
    result = build_dossier_legal_check({"word/document.xml": draft}, config)
    row, = result["rows"]
    assert row["status"] == "PASS"
    assert row["reason"] == "quotation_found_verbatim_in_corpus_article"
    assert row["semantic_advisory"]["rule_id"] == "quoted_condition_omitted_v1"
    assert row["semantic_advisory"]["draft_passage"] == claim
    assert row["semantic_advisory"]["source_passage"] == f"{quote} {exception}"
    assert result["claim_support"] == "not_assessed"
