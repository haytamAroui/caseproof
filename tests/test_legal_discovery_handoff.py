from __future__ import annotations

from dataclasses import replace

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    SYNTHETIC_COMMIT,
    SYNTHETIC_SOURCE,
)
from application.litigation.legal_discovery_catalog import CatalogDocument, CatalogResult
from application.litigation.legal_discovery_handoff import prepare_registry_handoff
from application.litigation.legal_source_registry import SourceRegistry


def _doc() -> CatalogDocument:
    # Identity-only test, not a capture of an official article or legal approval.
    return CatalogDocument(LAWCODEX_SOURCE, LAWCODEX_COMMIT, "a" * 64,
        "fr/codes/code-civil/2019a12168-code-civil-livre-8-la-preuve.md", "2019A12168",
        "https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel",
        "fr", "be", "code", "2019-04-13", "Code civil Livre 8", LAWCODEX_SNAPSHOT_DATE,
        act="belgium:code-civil", subdivision="book-8")


def test_exact_registry_identity_does_not_grant_rights() -> None:
    registry = SourceRegistry.from_file()
    handoff = prepare_registry_handoff(CatalogResult("CANDIDATE", candidates=(_doc(),), article="8.5"), registry)
    assert handoff.status == "REGISTRY_MATCH"
    assert handoff.resource_id == "be.civil.book8.fr.justel"
    assert not handoff.source_verified and not handoff.rights_granted and not handoff.edition_established
    assert not registry.require(handoff.resource_id).permitted("acquire")


def test_unknown_registry_identity_and_no_eli_are_explicit() -> None:
    registry = SourceRegistry.from_file()
    doc = replace(_doc(), eli=None)
    handoff = prepare_registry_handoff(CatalogResult("CANDIDATE", candidates=(doc,), article="8.5"), registry)
    assert handoff.status == "REGISTRY_REVIEW_REQUIRED" and handoff.reason == "official_locator_missing"
    assert handoff.resource_id is None
    other = CatalogDocument(LAWCODEX_SOURCE, LAWCODEX_COMMIT, "b" * 64,
        "fr/constitution/1994021048-la-constitution-coordonnee.md", "1994021048",
        "https://www.ejustice.just.fgov.be/eli/constitution/1994/02/17/1994021048/justel",
        "fr", "be", "constitution", "1994-02-17", "Constitution", LAWCODEX_SNAPSHOT_DATE,
        act="belgium:constitution")
    handoff = prepare_registry_handoff(CatalogResult("CANDIDATE", candidates=(other,), article="1"), registry)
    assert handoff.status == "REGISTRY_REVIEW_REQUIRED" and handoff.reason == "registry_entry_missing"
    assert not handoff.rights_granted


def test_ambiguity_synthetic_and_conflicting_group_never_handoff() -> None:
    registry = SourceRegistry.from_file()
    assert prepare_registry_handoff(CatalogResult("AMBIGUOUS", "ambiguous_identity", article="8.5"), registry).status == "NO_HANDOFF"
    doc = replace(_doc(), source=SYNTHETIC_SOURCE, commit=SYNTHETIC_COMMIT)
    assert prepare_registry_handoff(CatalogResult("CANDIDATE", candidates=(doc,), article="8.5"), registry).reason == "synthetic_only"
    doc = replace(_doc(), act=None, subdivision=None)
    handoff = prepare_registry_handoff(CatalogResult("CANDIDATE", candidates=(doc,), article="8.5"), registry)
    assert handoff.reason == "registry_identity_conflict" and handoff.resource_id is None
