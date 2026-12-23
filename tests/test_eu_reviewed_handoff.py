"""Exercise operator handoff with the real shared corpus/edition/provenance checks."""
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256

import pytest

from application.litigation.corpus import ArticleRecord
from application.litigation.edition_resolution import (
    EditionInterval,
    ProvisionHistory,
    ReviewedEditionCatalog,
)
from application.litigation.eu_citations import EUEdition, EUInstrument, Representation, parse_locator
from application.litigation.eu_reviewed_handoff import EUOperatorScope, check_reviewed_eu_quote
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
    Relation,
    TextLayerKind,
)
from application.litigation.publication_evidence import Representation as EvidenceRepresentation
from application.litigation.reviewed_selection import PublicationBinding
from infrastructure.legal_sources.eurlex import EUProvision, EURLexCatalog

NOW = datetime(2026, 12, 23, tzinfo=UTC)
FROM, TO = date(2020, 1, 1), date(2021, 1, 1)
ACT = EUInstrument("32016R0679")
ACT_ID = f"eu:celex:{ACT.celex}"
FR, NL = "Le texte est conservé.", "De tekst wordt bewaard."
PDF = b"%PDF-1.7 disposable OJ fixture"
SHA = sha256(PDF).hexdigest()


@pytest.fixture
def setup():
    entries, bindings, records, histories = [], {}, [], {}
    for language, domain_lang, locator, content in (
        ("fr", "fra", "article 5, paragraphe 1", FR), ("nl", "nld", "artikel 5, lid 1", NL),
    ):
        kind = parse_locator(locator, language)
        layer = content.encode()
        layer_sha = sha256(layer).hexdigest()
        resource = f"eu.stage.{language}.original"
        source = f"https://eur-lex.europa.eu/eli/reg/2016/679/oj/{domain_lang}"
        edition = EUEdition(ACT, ACT.celex, language, Representation.ORIGINAL_OJ, resource, source, SHA, FROM, TO)
        issue = IssueIdentity(ACT.celex, date(2016, 5, 4), "L119", language)
        link = PublicationEvidence(
            resource, kind.key, issue, Relation.ENACTED_BY, SHA, 1, "5", TextLayerKind.PUBLISHER_TEXT,
            "test-extractor", "1", layer_sha, 0, len(content), content,
        )
        artifact = PublicationArtifact(SHA, EvidenceRepresentation.ORIGINAL_ISSUE, issue, 4)
        rights = PublicationRights(SHA, "staging", 1, "independent receipt", NOW, NOW + timedelta(days=1),
                                   frozenset({Operation.DISPLAY, Operation.EXTRACT}))
        approval = ProvenanceApproval("legal-reviewer", link, f"review-{language}", frozenset(
            {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"},
        ))
        binding = PublicationBinding(
            link, artifact, approval, EditionRightsRegistry((rights,)),
            lambda _: PDF, lambda _digest, _page, saved=layer: saved,
        )
        digest = sha256(binding.receipt_bytes()).hexdigest()
        bindings[digest] = binding
        entries.append(EUProvision(edition, kind, link))
        records.append(ArticleRecord(
            ACT_ID, kind.key, language, edition.edition_celex, source, NOW.isoformat(), False,
            SHA, content, layer_sha, original_bytes=PDF,
        ))
        interval = EditionInterval(
            edition_id=ACT.celex, pack_version=ACT.celex, source_sha256=SHA, article_sha256=layer_sha,
            source_evidence_sha256=digest, effective_from=FROM.isoformat(), effective_to_exclusive=TO.isoformat(),
        )
        histories[(ACT_ID, kind.key, language)] = (ProvisionHistory(
            act=ACT_ID, article=kind.key, subdivision="regulation", language=language,
            coverage_from=FROM.isoformat(), coverage_until_exclusive=TO.isoformat(), intervals=(interval,),
        ),)
    base = LegalCorpusConfig(tuple(records), {}, {})
    reviewed = ReviewedEditionCatalog("a" * 64, base.pack_sha256, "2026-12-23T00:00:00Z", histories)
    config = replace(base, edition_catalog=reviewed, reviewed_manifest_sha256="b" * 64)
    operator = EUOperatorScope(ACT.celex, "staging", config.pack_sha256, "b" * 64, "a" * 64, "c" * 64)
    cat = EURLexCatalog(ACT, tuple(p.edition for p in entries), tuple(entries))
    urls = {p.edition.resource_id: p.edition.eli for p in entries}

    def call(**overrides):
        return check_reviewed_eu_quote(**{
            "operator":operator, "catalog":cat, "released_selection_for":lambda _scope, _pin, _now: config,
            "registered_uri":urls.get, "publication_for":bindings.__getitem__, "scope":"staging",
            "now":NOW, "instrument_label":ACT.celex, "locator":"article 5, paragraphe 1",
            "language":"fr", "requested":FROM,"representation":Representation.ORIGINAL_OJ,
            "quote":FR, **overrides,
        })

    return call, bindings, config, (cat, operator, urls)


def test_reuses_exact_match_and_refuses_cross_scope(setup):
    call, _, _, _ = setup
    result = call()
    assert result.status == "PASS" and result.claim_support == "not_assessed"
    assert call(quote=FR.replace("conservé", "effacé")).status == "FAIL"
    assert call(quote=NL).status == "FAIL"
    assert call(instrument_label="Code civil belge").status == "UNDETERMINED"
    assert call(locator="considérant 5").status == "UNDETERMINED"
    assert call(locator="annexe V").status == "UNDETERMINED"
    assert call(requested=TO).status == "UNDETERMINED"
    assert call(locator="artikel 5, lid 1", language="nl", quote=NL).status == "PASS"


def test_release_or_fresh_rights_missing_never_yields_match(setup):
    call, bindings, config, _ = setup
    assert call(released_selection_for=lambda *_: None).status == "UNDETERMINED"
    assert call(released_selection_for=lambda *_: replace(config, synthetic_test_dataset=True)).status == "UNDETERMINED"
    assert call(registered_uri=lambda _: None).status == "UNDETERMINED"
    assert call(scope="another").status == "UNDETERMINED"
    for digest, bound in tuple(bindings.items()):
        bindings[digest] = replace(bound, rights=EditionRightsRegistry(()))
    assert call().status == "UNDETERMINED"


def test_signed_endpoint_calls_actual_reviewed_ports(setup, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from apps.api.eu_dossier_routes import EUReviewedDossierService, create_eu_dossier_router
    from tests.test_eu_dossier_routes import ALLOWED, BRIEF, CASE, HASH, PATH, _client, _docx
    from tests.test_eu_dossier_routes import FR as MARKED

    class Clock:
        @staticmethod
        def now(_timezone):
            return NOW

    monkeypatch.setattr("apps.api.eu_dossier_routes.datetime", Clock)
    _, bindings, config, (cat, operator, urls) = setup
    _, store, _, signer = _client()
    store.reopen.return_value = (
        {"case_id": CASE, "brief_id": BRIEF, "snapshot_hash": HASH},
        _docx(MARKED.replace("Texte exact.", FR)),
    )
    adapter = EUReviewedDossierService.from_reviewed_ports(
        operator_for=lambda case, _: operator if case == CASE else None,
        catalog_for=lambda _: cat,
        released_selection_for=lambda scope, digest, _: config if (scope, digest)
        == (operator.scope, operator.release_sha256) else None,
        registered_uri=urls.get,
        publication_for=bindings.__getitem__,
    )
    app = FastAPI()
    app.include_router(create_eu_dossier_router(store, adapter))
    client = TestClient(app)
    response = client.get(PATH, headers=ALLOWED)
    assert response.status_code == 200
    data = response.json()
    assert data["rows"][0]["status"] == "PASS"
    assert signer.verify_receipt(data, data.pop("server_receipt"))
    for digest, bound in tuple(bindings.items()):
        bindings[digest] = replace(bound, rights=EditionRightsRegistry(()))
    response = client.get(PATH, headers=ALLOWED)
    assert response.json()["rows"][0]["status"] == "UNDETERMINED"
