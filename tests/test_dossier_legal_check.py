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
    assert [r.status for r in legal.rows if r.article] == ["UNVERIFIED", "FAIL", "UNDETERMINED"]
    assert parsed.findings and parsed.findings[0].literal == "pièce 7"
    assert legal.rows[1].source_sha256 == config.records[0].derived_sha256
    assert legal.rows[2].reason == "draft_version_not_resolved"
    assert legal.rows[2].source_sha256 is None
    assert hashlib.sha256(sent["serialized"].encode()).hexdigest() == sent["snapshot_hash"]
    assert "quotation_absent_from_corpus_article_text" in sent["serialized"]
    assert "draft_version_not_resolved" in render_dossier_export(
        {**report, "human_decisions": []},
        "markdown",
    )


def test_dossier_legal_check_distinguishes_unavailable_corpus_and_skipped_scope(tmp_path: Path) -> None:
    assert build_dossier_legal_check({}, None)["status"] == "not_configured"
    config = load_corpus_config(corpus(tmp_path))
    result = build_dossier_legal_check({"word/document.xml": "a" * 300_001}, config)
    assert result["status"] == "partial_scope"
    assert result["rows"] == [] and result["skipped_regions"] == ["word/document.xml"]
