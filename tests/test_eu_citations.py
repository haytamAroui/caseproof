from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from application.litigation.eu_citations import (
    EUEdition,
    EUInstrument,
    EUReferenceError,
    LocatorKind,
    Representation,
    parse_locator,
    resolve_instrument,
)
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    EvidenceError,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationEvidence,
    PublicationRights,
    Relation,
)
from infrastructure.legal_sources.eurlex import (
    EUProvision,
    EURLexCatalog,
    import_approved_eurlex,
    inspect_eurlex_provision,
)

# Disposable data only. Using the shape of one CELEX does not make this official.
PAPER = b"%PDF-1.7 disposable EUR-Lex fixture"
SHA = sha256(PAPER).hexdigest()
NOW = datetime(2026, 12, 23, tzinfo=UTC)
ACT = EUInstrument("32016R0679", ("Règlement (UE) 2016/679", "Verordening (EU) 2016/679"))
FROM, TO = date(2020, 1, 1), date(2021, 1, 1)
ED = EUEdition(ACT, ACT.celex, "fr", Representation.ORIGINAL_OJ, "eu.fixture.fr.oj",
               "https://eur-lex.europa.eu/eli/reg/2016/679/oj/fra", SHA, FROM, TO)
NL = replace(ED, language="nl", resource_id="eu.fixture.nl.oj", eli=ED.eli.replace("/fra", "/nld"))
CONSOLIDATION = replace(ED, edition_celex="02016R0679-20160504", representation=Representation.CONSOLIDATION,
                        resource_id="eu.fixture.fr.parsed", eli=ED.eli.replace("/oj/", "/2016-05-04/"))
CORRECTION = replace(ED, edition_celex="32016R0679R(01)", representation=Representation.CORRIGENDUM,
                     corrects_edition_celex=ACT.celex, resource_id="eu.fixture.fr.correction")
ISSUE = IssueIdentity(ACT.celex, date(2016, 5, 4), "L119", "fr")
ARTICLE = parse_locator("article 5, paragraphe 1, point (a)", "fr")
LINK = PublicationEvidence(ED.resource_id, ARTICLE.key, ISSUE, Relation.ENACTED_BY, SHA, 1, "12")
FR = EUProvision(ED, ARTICLE, LINK)
PROVENANCE = ProvenanceApproval("reviewer", LINK, "approved-receipt", frozenset(
    {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"},
))


def test_unique_instrument_before_locator_and_language():
    nl = EUProvision(NL, ARTICLE, replace(
        LINK, resource_id=NL.resource_id, expected_issue=replace(ISSUE, language="nl"),
    ))
    cat = EURLexCatalog(ACT, (ED, NL), (FR, nl))
    assert cat.resolve("Règlement (UE) 2016/679", "Article 5, paragraphe 1, point a", "fr",
                       FROM, representation=Representation.ORIGINAL_OJ) == FR
    assert cat.resolve("Verordening (EU) 2016/679", "artikel 5, lid 1, punt (a)", "nl",
                       FROM, representation=Representation.ORIGINAL_OJ) == nl
    for bad in ("Code civil belge", "article 5", "32026R0999", "32016R0679 et Code civil belge"):
        with pytest.raises(EUReferenceError, match="instrument"):
            cat.resolve(bad, "article 5", "fr", FROM, representation=Representation.ORIGINAL_OJ)
    with pytest.raises(EUReferenceError, match="ambiguous"):
        resolve_instrument("règlement", (
            replace(ACT, aliases=("règlement",)), EUInstrument("32024R1689", ("règlement",)),
        ))


def test_wrong_language_no_date_fallback_and_distinct_locator_kinds():
    assert parse_locator("considérant (5)", "fr").kind == LocatorKind.RECITAL
    assert parse_locator("bijlage III, punt 5, subpunt (ii)", "nl").kind == LocatorKind.ANNEX
    cat = EURLexCatalog(ACT, (ED,), (FR,))
    with pytest.raises(EUReferenceError, match="language/date"):
        cat.resolve(ACT.celex, "artikel 5", "nl", FROM, representation=Representation.ORIGINAL_OJ)
    with pytest.raises(EUReferenceError, match="language/date"):
        cat.resolve(ACT.celex, "article 5", "fr", TO, representation=Representation.ORIGINAL_OJ)
    with pytest.raises(EUReferenceError, match="provision"):
        cat.resolve(ACT.celex, "considérant 5", "fr", FROM, representation=Representation.ORIGINAL_OJ)


def test_consolidation_corrigendum_and_original_remain_separate():
    cat = EURLexCatalog(ACT, (ED, CONSOLIDATION, CORRECTION), (FR,))
    with pytest.raises(EUReferenceError, match="requires"):
        cat.resolve(ACT.celex, "article 5", "fr", FROM, representation=Representation.CORRIGENDUM)
    with pytest.raises(EUReferenceError, match="provision"):
        cat.resolve(ACT.celex, "article 5", "fr", FROM, representation=Representation.CONSOLIDATION)
    with pytest.raises(EUReferenceError, match="different instruments"):
        replace(ED, eli=ED.eli.replace("/679/", "/678/"))
    with pytest.raises(EUReferenceError, match="language"):
        replace(ED, eli=NL.eli)


def test_offline_import_and_evidence_access_rechecks_rights(tmp_path):
    source = tmp_path / "source.pdf"
    source.write_bytes(PAPER)
    rights = PublicationRights(SHA, "disposable", 1, "fixture only", NOW,
                               NOW + timedelta(hours=1), frozenset(Operation))
    store = {}
    registry = {ED.resource_id: ED.eli}
    artifact = import_approved_eurlex(
        Path("source.pdf"), import_root=tmp_path, edition=ED, issue=ISSUE, registered_uri=registry.get,
        rights=EditionRightsRegistry((rights,)), scope="disposable", now=NOW,
        inspect_page_count=lambda _: 4, put_by_digest=store.setdefault,
    )

    def view(**overrides):
        return inspect_eurlex_provision(FR, **{
            "artifact": artifact, "registered_uri": registry.get, "read_object": store.__getitem__,
            "rights": EditionRightsRegistry((rights,)), "scope": "disposable", "now": NOW,
            "find_approval": lambda _: PROVENANCE, **overrides,
        })

    assert view() == "reviewed_publication"
    assert view(find_approval=lambda _: None) == "manual_review_required"
    with pytest.raises(EvidenceError, match="not authorized"):
        view(rights=EditionRightsRegistry((rights, replace(rights, version=2, revoked=True))))
    with pytest.raises(EUReferenceError, match="registry"):
        view(registered_uri=lambda _: None)
    store[SHA] += b"modified"
    with pytest.raises(EvidenceError, match="bytes changed"):
        view()

def test_corrigendum_needs_explicit_reviewed_parent_and_has_separate_basis():
    correction_issue = replace(ISSUE, publisher_record_id=CORRECTION.edition_celex, issue_id="corrigendum")
    correction_link = replace(
        LINK, expected_issue=correction_issue, resource_id=CORRECTION.resource_id,
        parent_link_id="reviewed-original", relation=Relation.CORRECTED_BY,
    )
    correction = EUProvision(CORRECTION, ARTICLE, correction_link)
    from application.litigation.publication_evidence import PublicationArtifact
    from application.litigation.publication_evidence import Representation as EvidenceRepresentation

    artifact = PublicationArtifact(SHA, EvidenceRepresentation.ORIGINAL_ISSUE, correction_issue, 4)
    approval = replace(PROVENANCE, reviewed_link=correction_link)
    rights = PublicationRights(SHA, "disposable", 1, "fixture only", NOW,
                               NOW + timedelta(hours=1), frozenset(Operation))
    registry = {ED.resource_id: ED.eli, CORRECTION.resource_id: CORRECTION.eli}

    def view(parent):
        return inspect_eurlex_provision(
            correction, artifact=artifact, registered_uri=registry.get, read_object=lambda _: PAPER,
            rights=EditionRightsRegistry((rights,)), scope="disposable", now=NOW,
            find_approval=lambda _: approval, resolve_parent=lambda _: parent,
        )

    with pytest.raises(EvidenceError, match="parent"):
        view(None)
    assert view(LINK) == "reviewed_corrigendum_not_replacement"
    with pytest.raises(EvidenceError, match="parent"):
        view(replace(LINK, expected_issue=replace(ISSUE, language="nl")))
