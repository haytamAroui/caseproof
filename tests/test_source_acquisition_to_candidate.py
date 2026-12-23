"""Offline full Batch A handoff: synthetic FR and NL, not approved Belgian law."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from application.litigation.corpus import CorpusError
from application.litigation.edition_resolution import decode_reviewed_editions
from application.litigation.frontend_contract import DossierView
from application.litigation.legal_source_registry import DEFAULT_REGISTRY, SourceRegistry
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
    Relation,
    Representation,
)
from application.litigation.reviewed_corpus_pack import (
    build_reviewed_candidate,
    canonical,
    digest,
    reopen_reviewed_candidate,
)
from application.litigation.reviewed_selection import PublicationBinding, bind_reviewed_candidate
from apps.api.dossier_journey import DossierStore
from apps.api.signed_live_composition import legal_corpus_provider
from infrastructure.legal_sources.justel import acquire
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_reviewed_corpus_pack import setup_case


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_actual_acquisition_receipt_registry_to_reviewed_html_candidate(tmp_path: Path, lang: str):
    article = "8.5"
    body = (
        "Fiction F: deux carrés ne sont pas rouges."
        if lang == "fr"
        else "Fictie: twee vierkanten zijn niet rood."
    )
    bundles, plan, obj = setup_case([("book-8", lang, article, body)])
    resource = f"be.civil.book8.{lang}.justel"
    source = next(
        r
        for r in json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))["resources"]
        if r["resource_id"] == resource
    )
    # Synthetic test only. Do not edit the registry and do not send a network request.
    source.update(
        allowed_operations=["store", "extract", "display"],
        rights_evidence="disposable synthetic rule",
        reviewed_on="2000-01-01",
        expires_on="2099-12-31",
    )
    reg = SourceRegistry.from_json(
        json.dumps({"schema": "caseproof-public-source-registry-v1", "resources": [source]})
    )
    registered = reg.require(resource)
    text = bundles[0].original_bytes.decode()
    heading, number, toc = (
        ("Titre", "Numéro", "Table des matières") if lang == "fr" else ("Titel", "Nummer", "Inhoudstafel")
    )
    raw = (
        f'<html lang="{lang}"><head><title>Synthetic fixture</title></head><body><h2>{heading}</h2>'
        f"<div>{registered.title}</div><p>{number}: {registered.document_id}</p><p>{toc}</p>"
        f"<main><p>{text}</p></main></body></html>"
    ).encode()
    file = tmp_path / "fixture.html"
    file.write_bytes(raw)
    receipt = acquire(
        reg,
        resource,
        tmp_path / "quarantine",
        local_file=file,
        now=datetime(2026, 1, 1, 10, 15, 0, 123456, tzinfo=UTC),
    )
    assert receipt.status == "identity_matched_pending_review" and not receipt.eligible_for_publication
    c = plan["components"][0]
    c.update(resource_id=resource, source_uri=registered.url, original_sha256=digest(raw))

    def save(data):
        v = canonical(data)
        h = digest(v)
        obj[h] = v
        return h

    for field in ("inventory_sha256", "acquisition_receipt_sha256", "rights_receipt_sha256"):
        r = json.loads(obj[c[field]])
        r["resource_id"] = resource
        if field != "inventory_sha256":
            r.update(source_uri=registered.url, original_sha256=digest(raw))
        if field == "acquisition_receipt_sha256":
            r["capture_receipt_sha256"] = save(asdict(receipt))
        c[field] = save(r)
    p = c["provisions"][0]
    issue_body = ("SYNTHETIC PUBLICATION, NOT LAW " + lang).encode()
    issue = IssueIdentity("synthetic-publication", date(2024, 1, 1), "synthetic-issue", lang)
    artifact = PublicationArtifact(digest(issue_body), Representation.ORIGINAL_ISSUE, issue, 1)
    link = PublicationEvidence(resource, article, issue, Relation.ENACTED_BY, artifact.sha256, 1, "1")
    approval = ProvenanceApproval(
        "synthetic-reviewer",
        link,
        "synthetic-document-reviewed",
        frozenset(
            {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"}
        ),
    )
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    scope = "synthetic-matter"
    grant = PublicationRights(
        artifact.sha256, scope, 1, "fixture only", now, None, frozenset({Operation.DISPLAY})
    )
    bound = PublicationBinding(
        link, artifact, approval, EditionRightsRegistry((grant,)), lambda _: issue_body
    )
    paper = digest(bound.receipt_bytes())
    obj[paper] = bound.receipt_bytes()
    p["publication_digests"] = [paper]
    span = json.loads(obj[p["review_receipt_sha256"]])
    span["publication_digests"] = [paper]
    span.update(original_sha256=digest(raw), resource_id=resource, source_uri=registered.url)
    p["review_receipt_sha256"] = save(span)
    b = replace(
        bundles[0],
        source_uri=registered.url,
        eli_uri=registered.url,
        original_bytes=raw,
        source_artifact_kind="official_static_html",
        acquired_at=receipt.acquired_at,
    )
    data = canonical(plan)
    out = build_reviewed_candidate(
        [b],
        plan_bytes=data,
        expected_plan_sha256=digest(data),
        resolve_resource=reg.require,
        read_evidence=obj.__getitem__,
    )
    m = reopen_reviewed_candidate(out, trusted_manifest_sha256=out.manifest_sha256)
    assert m["state"] == "unpublished_candidate" and m["provisions"][0]["span_basis"] == "static_html_layer"
    assert m["components"][0]["original_sha256"] == receipt.sha256

    interval = {
        "edition_id": c["edition_id"],
        "pack_version": plan["pack_version"],
        "source_sha256": receipt.sha256,
        "article_sha256": p["article_sha256"],
        "source_evidence_sha256": paper,
        "effective_from": "2024-01-01",
        "effective_to_exclusive": None,
        "reviewed_open_end": True,
    }
    history = {
        "act": c["act"],
        "subdivision": c["subdivision"],
        "article": article,
        "language": lang,
        "coverage_from": "2024-01-01",
        "coverage_until_exclusive": "2026-01-01",
        "intervals": [interval],
    }
    doc = {
        "schema_version": 1,
        "purpose": "reviewed_publication_history",
        "reviewed_as_of": "2026-01-01T10:00:00Z",
        "corpus_pack_sha256": m["logical_pack_sha256"],
        "histories": [history],
    }

    def bind(registry=reg, material=bound):
        catalog_bytes = canonical(doc)
        catalog = decode_reviewed_editions(
            catalog_bytes, expected_sha256=digest(catalog_bytes), corpus_pack_sha256=m["logical_pack_sha256"]
        )
        return bind_reviewed_candidate(
            out,
            manifest_pin=out.manifest_sha256,
            catalog=catalog,
            resolve_resource=registry.require,
            publication_for=lambda _: material,
            scope=scope,
            now=now,
        )

    checked = bind()
    assert checked.edition_catalog and not checked.failures
    # Actual signed dossier code and generated contract; in-memory persistence only for the fixture.
    sentence = "Article 8.5 du Code civil" if lang == "fr" else "Artikel 8.5 BW"
    date_suffix = "version au 2025-01-01" if lang == "fr" else "versie van kracht op 01/01/2025"
    body_docx = docx_without_custom_xml([f"{sentence}: « {text} » ({date_suffix})."])

    class TestDossier(DossierStore):
        def __init__(self) -> None:
            self.receipt_key = b"synthetic-only"
            self.snapshots: dict[str, Any] = {}

        def rpc(self, bearer, case, action, data=None):
            if action == "context":
                return {"bundle_signature": "synthetic-fixture"}
            if action == "snapshot":
                self.snapshots[data["snapshot_hash"]] = json.loads(data["serialized"])
                return {}
            raise AssertionError(action)

        def sources(self, bearer, case, *, inspect_pdf=True):
            return (
                [{"role": "draft", "version_id": "draft", "sha256": digest(body_docx)}],
                {"draft": body_docx},
            )

    store = TestDossier()
    store.legal_corpus_for = lambda _: replace(checked, synthetic_test_dataset=True)
    view = DossierView.model_validate(store.load("synthetic-token", scope, "draft")[0])
    assert view.legal_check and view.legal_check.dataset_scope == "synthetic_fixture_not_authority"
    row = view.legal_check.rows[0]
    assert (
        row.status == "PASS"
        and row.edition_resolution
        and row.edition_resolution.selected_edition_id == c["edition_id"]
    )
    assert view.legal_check.reviewed_manifest_sha256 == out.manifest_sha256
    assert row.edition_resolution.source_evidence_sha256 == paper
    assert row.edition_resolution.applicability == "human_review_required"
    assert (
        store.snapshots[view.snapshot_hash]["legal_check"]["dataset_scope"]
        == "synthetic_fixture_not_authority"
    )

    # No release in any matter merely by mounting a candidate or setting a sidecar pin.
    mapping = {
        "CASEPROOF_LEGAL_CORPUS_BY_CASE": json.dumps({scope: str(tmp_path)}),
        "CASEPROOF_EDITION_CATALOG_PINS": json.dumps({scope: checked.edition_catalog.sha256}),
    }
    with pytest.raises(CorpusError, match="no approved"):
        legal_corpus_provider(mapping)(scope)
    with pytest.raises(CorpusError, match="missing or mismatched"):
        legal_corpus_provider(
            mapping, released_selection_for=lambda *args: replace(checked, reviewed_manifest_sha256=None)
        )(scope)
    with pytest.raises(ValueError, match="disposable"):
        legal_corpus_provider({**mapping, "CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE": "synthetic-only"})
    with pytest.raises(CorpusError):
        bind(registry=SourceRegistry.from_file())  # Production rights remain unapproved.
    with pytest.raises((CorpusError, ValueError)):
        bind(material=replace(bound, rights=EditionRightsRegistry((replace(grant, revoked=True),))))
    history["subdivision"] = "book-5"
    with pytest.raises(CorpusError, match="not bound"):
        bind()
    history["subdivision"] = c["subdivision"]
    interval["source_evidence_sha256"] = "f" * 64
    with pytest.raises(CorpusError, match="not bound"):
        bind()
