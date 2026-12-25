from __future__ import annotations

from pathlib import Path

import pytest

from application.litigation.legal_discovery_catalog import CatalogQuery, CatalogResult
from application.litigation.legal_source_registry import SourceRegistry
from scripts import research_legal_reference as module
from scripts.research_legal_reference import ArtifactPin, research_reference


def test_other_source_leads_never_upgrade_missing_article(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module.CatalogIndex, "resolve", lambda _self, query: CatalogResult("NOT_FOUND", "article_not_indexed", article=query.article))
    monkeypatch.setattr(module, "lookup_manifest", lambda *_args, **_kwargs: {"status": "DOCUMENT_LEADS", "article": "NOT_INSPECTED", "verified": False})
    monkeypatch.setattr(module, "lookup_instrument_metadata", lambda *_args, **_kwargs: {"status": "DOCUMENT_LEADS", "article": None, "edition": "NOT_ESTABLISHED"})
    monkeypatch.setattr(module, "query_artifact", lambda *_args, **_kwargs: {"status": "HISTORICAL_LEAD", "research_only": True})
    pin = ArtifactPin(Path("unused"), "0" * 64)
    result = research_reference(CatalogQuery(language="fr", article="1", numac="2024000000", requested_date="2024-01-01"),
        lawcodex=pin, registry=SourceRegistry.from_file(), mirrors=pin, instruments=pin, history=pin,
        source_act="separate-native-key", source_article="art-001")
    assert result["primary_article_discovery"] == {"status": "NOT_FOUND", "reason": "article_not_indexed", "candidates": (), "article": "1", "edition": "NOT_ESTABLISHED", "verified": False}
    assert result["source_verified"] is False and result["edition_established"] is False
    assert result["rights_granted"] is False and result["historical_source_identity_binding"] == "NOT_ESTABLISHED"
    assert result["supplementary_mirror_documents"] == {"status": "DOCUMENT_LEADS", "article": "NOT_INSPECTED", "verified": False}


def test_unknown_inputs_do_not_guess_numac_or_native_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module.CatalogIndex, "resolve", lambda _self, query: CatalogResult("AMBIGUOUS", "ambiguous_identity", article=query.article))
    def unwanted(*_args: object, **_kwargs: object) -> dict[str, object]:
        pytest.fail("must not guess an identity")
    monkeypatch.setattr(module, "lookup_manifest", unwanted)
    monkeypatch.setattr(module, "lookup_instrument_metadata", unwanted)
    monkeypatch.setattr(module, "query_artifact", unwanted)
    pin = ArtifactPin(Path("unused"), "0" * 64)
    result = research_reference(CatalogQuery(language="nl", article="1", title="ambiguous"), lawcodex=pin,
        registry=SourceRegistry.from_file(), mirrors=pin, instruments=pin, history=pin)
    assert result["supplementary_mirror_documents"] == {"status": "EXACT_NUMAC_REQUIRED"}
    assert result["supplementary_lexifina_documents"] == {"status": "EXACT_NUMAC_REQUIRED"}
    assert result["native_historical_lead"] == {"status": "EXACT_NATIVE_KEYS_AND_DATE_REQUIRED"}


def test_companion_artifact_failure_does_not_replace_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module.CatalogIndex, "resolve", lambda _self, query: CatalogResult("NOT_FOUND", "index_unavailable", article=query.article))
    def unavailable(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise ValueError("private path must not be echoed")
    monkeypatch.setattr(module, "lookup_manifest", unavailable)
    monkeypatch.setattr(module, "lookup_instrument_metadata", unavailable)
    pin = ArtifactPin(Path("unused"), "0" * 64)
    result = research_reference(CatalogQuery(language="fr", article="1", numac="2024000000"), lawcodex=pin,
        registry=SourceRegistry.from_file(), mirrors=pin, instruments=pin)
    assert result["supplementary_mirror_documents"] == {"status": "UNAVAILABLE", "reason": "pinned_artifact_unavailable"}
    assert result["source_verified"] is False
