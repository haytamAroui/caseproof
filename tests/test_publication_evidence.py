from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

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
    TextLayerKind,
    validate_publication_evidence,
)
from infrastructure.legal_sources.moniteur import import_publication_pdf

NOW = datetime(2026, 12, 23, tzinfo=UTC)
PDF = b"%PDF-1.7 disposable worker fixture"
SHA = sha256(PDF).hexdigest()
LAYER = b"official line"
ISSUE = IssueIdentity("reference-1", date(2020, 1, 1), "issue-1", "fr")
ARTIFACT = PublicationArtifact(SHA, Representation.ORIGINAL_ISSUE, ISSUE, 9)
LINK = PublicationEvidence("be.civil.book8.fr.justel", "8.5", ISSUE, Relation.ENACTED_BY, SHA, 2, "581")
GRANT = PublicationRights(SHA, "pilot", 1, "reviewed evidence reference", NOW - timedelta(seconds=1), None,
                          frozenset(Operation) - {Operation.EXPORT_ORIGINAL})
RIGHTS = EditionRightsRegistry((GRANT,))
APPROVAL = ProvenanceApproval("reviewer", LINK, "receipt", frozenset(
    {"publisher", "issue", "language", "title", "page", "boundaries", "footnotes", "corrections"},
))


def check(link=LINK, artifact=ARTIFACT, **kwargs):
    return validate_publication_evidence(link, **{
        "artifact": artifact, "read_object": lambda _: PDF, "rights": RIGHTS,
        "scope": "pilot", "now": NOW, "approval": APPROVAL, **kwargs,
    })


def test_publication_tiers_are_separate_and_checklist_binds_exact_link():
    assert check() == "reviewed_publication"
    assert check(approval=None) == "manual_review_required"
    assert check(artifact=replace(ARTIFACT, representation=Representation.CONSOLIDATION)) == "consolidation_not_original"
    assert check(replace(LINK, physical_pdf_page=4)) == "manual_review_required"
    with pytest.raises(EvidenceError, match="page"):
        check(replace(LINK, physical_pdf_page=10))
    with pytest.raises(EvidenceError, match="issue"):
        check(replace(LINK, expected_issue=replace(ISSUE, issue_id="wrong-issue")))
    with pytest.raises(EvidenceError, match="bytes changed"):
        check(read_object=lambda _: PDF + b"x")


def test_exact_page_layer_and_amendment_lineage():
    link = replace(LINK, layer_kind=TextLayerKind.PUBLISHER_TEXT, extraction_engine="poppler", extraction_version="1",
                   layer_sha256=sha256(LAYER).hexdigest(), text_start=0, text_end=8, quote="official")
    assert check(link, read_page_layer=lambda _, __: LAYER) == "manual_review_required"
    with pytest.raises(EvidenceError, match="changed"):
        check(link, read_page_layer=lambda _, __: b"another page")
    signed = replace(APPROVAL, reviewed_link=replace(link, layer_kind=TextLayerKind.OCR, extraction_engine="OCR worker"))
    assert check(signed.reviewed_link, approval=signed, read_page_layer=lambda _, __: LAYER) == (
        "manual_review_required"
    )
    amend = replace(LINK, relation=Relation.AMENDED_BY, parent_link_id="parent")
    with pytest.raises(EvidenceError, match="parent"):
        check(amend)
    assert check(amend, resolve_parent=lambda _: LINK) == "manual_review_required"


def test_rights_independent_and_rechecked_for_old_evidence():
    with pytest.raises(EvidenceError, match="not authorized"):
        check(operation=Operation.EXPORT_ORIGINAL)
    assert check(operation=Operation.EXPORT_CITATION,
                 read_object=lambda _: pytest.fail("citation loaded original")) == "citation_only"
    revoked = replace(GRANT, version=2, starts_at=NOW, revoked=True)
    with pytest.raises(EvidenceError, match="not authorized"):
        check(rights=EditionRightsRegistry((GRANT, revoked)))
    expires = replace(GRANT, version=2, expires_at=NOW)
    with pytest.raises(EvidenceError, match="not authorized"):
        check(rights=EditionRightsRegistry((GRANT, expires)))
    with pytest.raises(EvidenceError, match="not authorized"):
        check(scope="other-tenant")


def test_local_import_reuses_digest_store_and_rejects_changed_or_off_root(tmp_path):
    p = tmp_path / "source.pdf"
    p.write_bytes(PDF)
    stored = {}

    def ingest(name):
        return import_publication_pdf(
            name, import_root=tmp_path, issue=ISSUE, expected_digest=SHA,
            representation=Representation.ORIGINAL_ISSUE, rights=RIGHTS,
            scope="pilot", now=NOW, inspect_page_count=lambda _: 9,
            put_by_digest=stored.setdefault,
        )

    assert ingest(Path("source.pdf")) == ARTIFACT
    assert ingest(Path("source.pdf")) == ARTIFACT
    assert stored == {SHA: PDF}
    with pytest.raises(EvidenceError, match="outside"):
        ingest(p)
    p.write_bytes(PDF + b"x")
    with pytest.raises(EvidenceError, match="differ"):
        ingest(Path("source.pdf"))
