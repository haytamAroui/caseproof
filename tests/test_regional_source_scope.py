"""Fictional byte fixtures only. Legal texts, live registries and approvals are not bundled."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import MappingProxyType

import pytest

from application.litigation.corpus import ArticleRecord
from application.litigation.edition_resolution import decode_reviewed_editions
from application.litigation.issuing_authorities import (
    ACT,
    AMEND_ID,
    AMENDMENT,
    ARTICLE,
    BASE_ID,
    COLLECTION,
    COVERAGE,
    ERRATUM_NUMAC,
    JURISDICTIONS,
    KIND,
    LEGISLATURE,
    REGISTRY,
    SelectedProvision,
    diagnose,
    filter_selections,
)
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.legal_source_registry import SourceRegistry
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    EvidenceError,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
    Relation,
    Representation,
)
from infrastructure.legal_sources.regional.vlaamse_codex import (
    AmendmentChain,
    Proof,
    chain_pin,
    regional_reference,
    reviewed_handoff,
)

SEL = SelectedProvision(COLLECTION, ACT, LEGISLATURE, JURISDICTIONS, KIND, "nl", ARTICLE)
NOW = datetime(2026, 12, 23, tzinfo=UTC)
CHECKS = frozenset({"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"})


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture():
    # A fictional stand-in for an operator's independently reviewed archive; never imported to runtime.
    blobs = {}
    def store(raw):
        blobs[sha(raw)] = raw
        return sha(raw)
    def proof(numac, published, relation, parent):
        original = store(b"SYNTHETIC visual issue " + numac.encode())
        issue = IssueIdentity(numac, published, "synthetic-issue-" + numac, "nl")
        art = PublicationArtifact(original, Representation.ORIGINAL_ISSUE, issue, 3)
        link = PublicationEvidence(BASE_ID, ARTICLE, issue, relation, original, 2, "p. XX", parent_link_id=parent)
        return Proof(link, art, ProvenanceApproval("fixture-test-only", link, "fixture-" + numac, CHECKS))
    base = proof("2018032457", date(2018, 12, 19), Relation.ENACTED_BY, None)
    amend = proof("2021021275", date(2021, 7, 8), Relation.AMENDED_BY, base.approval.receipt_reference)
    chain = AmendmentChain(base, amend, "2", ERRATUM_NUMAC, "reviewed_no_change_to_selected_provision", "test-erratum")
    src = REGISTRY.require(BASE_ID)
    text = "TEST: blauwe ceder, geen wetstekst."
    original = store(("<html>" + text + "</html>").encode())
    record = ArticleRecord(ACT, ARTICLE, "nl", "fixture-v1", src.url, NOW.isoformat(), True, original,
                           text, sha(text.encode()), source_artifact_kind="official_text_capture")
    config = LegalCorpusConfig((record,), {}, {ACT: record.version})
    catalog_bytes = json.dumps({
        "schema_version": 1, "purpose": "reviewed_publication_history", "corpus_pack_sha256": config.pack_sha256,
        "reviewed_as_of": "2026-12-23T00:00:00Z",
        "histories": [{"act": ACT, "subdivision": "titel-I", "article": ARTICLE, "language": "nl",
            "coverage_from": "2021-08-01", "coverage_until_exclusive": "2022-01-01",
            "intervals": [{"edition_id": "test-lawyer-reviewed", "pack_version": record.version,
                "source_sha256": original, "article_sha256": record.derived_sha256,
                "source_evidence_sha256": chain_pin(chain), "effective_from": "2021-08-01",
                "effective_to_exclusive": "2022-01-01"}]}]}).encode()
    catalog = decode_reviewed_editions(catalog_bytes, expected_sha256=sha(catalog_bytes), corpus_pack_sha256=config.pack_sha256)
    config = replace(config, edition_catalog=catalog)
    ops = frozenset({Operation.EXTRACT, Operation.DISPLAY, Operation.EXPORT_CITATION, Operation.PROMOTE})
    reg = SourceRegistry(MappingProxyType({**REGISTRY.sources, BASE_ID: replace(src, rights_evidence="test",
        expires_on=NOW.date()+timedelta(days=2), allowed_operations=frozenset(o.value for o in ops))}))
    rights = EditionRightsRegistry(tuple(PublicationRights(d, COLLECTION, 1, "test-fixture",
        NOW-timedelta(days=1), NOW+timedelta(days=1), ops) for d in blobs))
    return dict(requested_date="2021-09-01", date_basis="lawyer_selected_date", config=config, chain=chain,
                trusted_pack_pin=config.pack_sha256, trusted_catalog_pin=catalog.sha256, rights=rights,
                registry=reg, read_object=blobs.__getitem__, now=NOW)


def test_separate_native_registered_identities_no_permission_and_flemish_is_not_a_language_assumption():
    assert REGISTRY.require(BASE_ID).act != REGISTRY.require(AMEND_ID).act
    assert REGISTRY.require(BASE_ID).accepts_url(REGISTRY.require(BASE_ID).url)
    assert not REGISTRY.require(BASE_ID).accepts_url(REGISTRY.require(AMEND_ID).url)
    assert not REGISTRY.require(BASE_ID).permitted("acquire", on=NOW.date())
    assert COVERAGE["be.bruxelles-capitale"] == COVERAGE["be.bruxelles-cocom"] == "not_reviewed"
    selections = (SEL, replace(SEL, legislature="be.federal-parliament", jurisdictions=("be.federal",)))
    assert filter_selections(selections, legislature=LEGISLATURE, jurisdiction="be.vlaams-gewest") == (SEL,)


@pytest.mark.parametrize(("selection", "expected"), [
    (replace(SEL, act="be:federal:decreet"), "instrument_or_issuer_not_selected"),
    (replace(SEL, act=AMENDMENT), "instrument_or_issuer_not_selected"),
    (replace(SEL, legislature="be:federal"), "instrument_or_issuer_not_selected"),
    (replace(SEL, act="Bestuursdecreet"), "instrument_or_issuer_not_selected"),
    (replace(SEL, jurisdictions=("be.brussels",)), "jurisdiction_selection_mismatch"),
    (replace(SEL, collection="be.bruxelles-capitale", language="fr"), "collection_outside_coverage"),
    (replace(SEL, collection="be.bruxelles-capitale", language="nl"), "collection_outside_coverage"),
    (replace(SEL, language="fr"), "language_outside_reviewed_coverage"),
    (replace(SEL, language="de"), "language_outside_reviewed_coverage"),
    (replace(SEL, article="II.53"), "provision_outside_reviewed_coverage"),
])
def test_never_select_from_script_postcode_article_or_abbreviation(selection, expected):
    assert diagnose(selection) == expected
    assert reviewed_handoff(selection, **fixture(), enabled=True).reason == expected


def test_pinned_dated_candidate_is_metadata_only_both_originals_checked_and_no_activation():
    opts = fixture()
    assert reviewed_handoff(SEL, **opts).reason == "collection_disabled"
    assert reviewed_handoff(SEL, **{**opts, "registry": REGISTRY}, enabled=True).status == "not_verified"
    obs = []
    def read(digest):
        obs.append(digest)
        return opts["read_object"](digest)
    result = reviewed_handoff(SEL, **{**opts, "read_object": read}, enabled=True)
    assert result.status == "candidate_not_promoted" and result.edition.state == "pinned_text"
    assert result.edition.applicability == "human_review_required" and len(set(obs)) == 3
    for op in (Operation.EXPORT_CITATION, Operation.DISPLAY):
        view = regional_reference(SEL, pinned=result, operation=op, registry=opts["registry"],
                                  rights=opts["rights"], now=NOW)
        assert view["access"] == "citation_metadata_only" and view["wording_representation"] == "vlaamse_codex_consolidation"
        assert not any(key in view for key in ("bytes", "text", "quote", "content", "signed"))
    with pytest.raises(EvidenceError):
        regional_reference(SEL, pinned=result, operation=Operation.EXPORT_ORIGINAL, registry=opts["registry"],
                           rights=opts["rights"], now=NOW)


@pytest.mark.parametrize(("fields", "expected"), [
    ({"requested_date": None}, "date_required"),
    ({"requested_date": "2021-08-40"}, "invalid_requested_date"),
    ({"requested_date": "2021-07-01"}, "outside_bounded_amendment_coverage"),
    ({"requested_date": "2022-12-11"}, "outside_bounded_amendment_coverage"),
    ({"requested_date": "2022-03-01"}, "outside_reviewed_coverage"),
    ({"date_basis":"unspecified"}, "date_required"),
    ({"trusted_catalog_pin": "0"*64}, "unbound_reviewed_edition"),
    ({"trusted_pack_pin": "0"*64}, "unbound_reviewed_edition"),
    ({"registry": REGISTRY}, "regional_rights_or_publication_evidence_unavailable"),
    ({"read_object": lambda _d: b"replaced original"}, "regional_rights_or_publication_evidence_unavailable"),
])
def test_limited_coverage_no_fallback_to_present_or_other_pack(fields, expected):
    assert reviewed_handoff(SEL, **{**fixture(), **fields}, enabled=True).reason == expected


def test_repurposing_other_instrument_as_amendment_or_ignoring_erratum_changes_chain_identity():
    o = fixture()
    for changed in (replace(o["chain"], amendment=o["chain"].base),
                    replace(o["chain"], erratum_review_receipt=""),
                    replace(o["chain"], amending_provision="3")):
        result = reviewed_handoff(SEL, **{**o, "chain": changed}, enabled=True)
        assert result.status == "not_verified" and result.reason == "edition_publication_chain_mismatch"


def test_rights_withdrawal_blocks_fresh_selection_and_old_reference_does_not_disclose_wording():
    o = fixture()
    old = reviewed_handoff(SEL, **o, enabled=True)
    rights = o["rights"]
    grants = rights.decisions
    revoked = EditionRightsRegistry(grants + tuple(replace(r, version=2, starts_at=NOW, revoked=True) for r in grants))
    called = []
    denied = reviewed_handoff(SEL, **{**o, "rights": revoked, "read_object": called.append}, enabled=True)
    assert denied.reason == "regional_rights_or_publication_evidence_unavailable" and not called
    view = regional_reference(SEL, pinned=old, operation=Operation.DISPLAY, registry=o["registry"], rights=revoked, now=NOW)
    assert view["access"] == "restricted" and view["edition"] == "test-lawyer-reviewed" and view["citation"] is None


def test_placeholder_permission_cannot_unlock_bytes_and_disabled_reopening_keeps_metadata():
    f = fixture()
    reg = f["registry"]
    entry = replace(reg.require(BASE_ID), rights_evidence="Pending")
    placeholder = SourceRegistry(MappingProxyType({**reg.sources, BASE_ID: entry}))
    seen = []
    result = reviewed_handoff(SEL, **{**f, "registry": placeholder, "read_object": seen.append}, enabled=True)
    assert result.status == "not_verified" and not seen
