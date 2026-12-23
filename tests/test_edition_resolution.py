"""Fictional test data only. No official law, database, network or model calls."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from application.litigation.corpus import CorpusError
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.edition_resolution import (
    decode_reviewed_editions,
    install_reviewed_editions,
    resolve_edition,
)
from application.litigation.frontend_contract import DossierView
from application.litigation.legal_references import LegalCorpusConfig, load_corpus_config
from apps.api.dossier_journey import DossierStore
from apps.api.signed_live_composition import legal_corpus_provider
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_legal_reference_adversarial import DERIVED, corpus


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def fixture(tmp: Path) -> tuple[Path, LegalCorpusConfig]:
    d = corpus(tmp)
    manifest = d / "corpus-manifest.toml"
    # Both captures are fictional; use a controlled stand-in for an independently reviewed origin.
    fr = manifest.read_text(encoding="utf-8").replace("urn:synthetic:capture", "https://fixture.invalid/fr")
    nl = fr.split("[[publication]]", 1)[1].replace('language = "fr"', 'language = "nl"')
    nlt = "Art. 8.5. De blauwe testlamp brandt in de werkplaats."
    (d / "nl.txt").write_bytes(nlt.encode())
    (d / "nl-capture.txt").write_bytes((nlt + "\nArt. 8.6. Ander artikel.").encode())
    nl = nl.replace("fixture.invalid/fr", "fixture.invalid/nl").replace('"art.txt"', '"nl.txt"')
    nl = nl.replace('"capture.txt"', '"nl-capture.txt"').replace("Hormis les cas", "De blauwe testlamp")
    nl = nl.replace(digest((d / "capture.txt").read_bytes()), digest((d / "nl-capture.txt").read_bytes()))
    manifest.write_text(fr + "\n[[publication]]" + nl, encoding="utf-8")
    (d / "act-aliases.toml").write_text('[act_aliases]\n"C.civ."="be-civ"\n"BW"="be-civ"\n[chosen_versions]\n"be-civ"="v1"\n')
    cfg = load_corpus_config(d)
    assert not cfg.failures
    return d, cfg


def doc(cfg: LegalCorpusConfig) -> dict[str, Any]:
    return {
        "schema_version": 1, "purpose": "reviewed_publication_history",
        "corpus_pack_sha256": cfg.pack_sha256, "reviewed_as_of": "2026-03-01T10:00:00Z",
        "histories": [{
            "act": r.act, "article": r.article, "language": r.language, "subdivision": "book-8",
            "coverage_from": "2024-01-01", "coverage_until_exclusive": "2026-03-01",
            "intervals": [{
                "edition_id": f"book8-{r.language}-source-1", "pack_version": r.version,
                "source_sha256": r.original_sha256, "article_sha256": r.derived_sha256,
                "source_evidence_sha256": "f" * 64, "effective_from": "2024-01-01",
                "effective_to_exclusive": None, "reviewed_open_end": True, "review_flags": [],
            }]
        } for r in cfg.records],
    }


def attach(cfg: LegalCorpusConfig, data: dict[str, Any]) -> LegalCorpusConfig:
    raw = json.dumps(data).encode()
    return replace(cfg, edition_catalog=decode_reviewed_editions(
        raw, expected_sha256=digest(raw), corpus_pack_sha256=cfg.pack_sha256,
    ))


def row(cfg: LegalCorpusConfig, text: str) -> dict[str, Any]:
    return build_dossier_legal_check({"word/document.xml": text}, cfg)["rows"][0]


@pytest.mark.parametrize(("lang", "citation", "suffix"), [
    ("fr", "Article 8.5 du Code civil", "version au 2024-02-29"),
    ("nl", "Artikel 8.5 BW", "versie van kracht op 29/02/2024"),
])
def test_actual_dossier_quotes_compare_only_the_resolved_edition(tmp_path, lang, citation, suffix):
    _, cfg = fixture(tmp_path)
    r = next(r for r in cfg.records if r.language == lang)
    selected = attach(cfg, doc(cfg))
    for quote, expected in ((r.derived_text, "PASS"), (r.derived_text + " XYZ", "FAIL")):
        result = row(selected, f"{citation} : « {quote} » ({suffix}).")
        assert result["status"] == expected, result
        evidence = result["edition_resolution"]
        assert evidence["state"] == "pinned_text" and evidence["requested_date"] == "2024-02-29"
        assert evidence["selected_edition_id"] == f"book8-{lang}-source-1"
        assert evidence["date_basis"] == "draft_stated_date" and evidence["applicability"] == "human_review_required"
        assert result["source_sha256"] == r.derived_sha256


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("effective_from", "2025-01-02", "edition_gap"), ("effective_from", None, "unknown_interval"),
    ("reviewed_open_end", False, "unknown_interval"), ("review_flags", ["transition"], "transition_review_required"),
    ("review_flags", ["deferred_commencement"], "transition_review_required"),
    ("review_flags", ["retroactivity"], "transition_review_required"),
    ("review_flags", ["uncertain_repeal"], "transition_review_required"),
    ("pack_version", "other", "edition_choice_required"), ("article_sha256", "0" * 64, "source_binding_mismatch"),
    ("source_sha256", "1" * 64, "source_binding_mismatch"),
])
def test_unresolved_never_leaks_current_text(tmp_path, field, value, expected):
    _, cfg = fixture(tmp_path)
    data = doc(cfg)
    data["histories"][0]["intervals"][0][field] = value
    finding = row(attach(cfg, data), "Article 8.5 du Code civil en vigueur au 2025-01-01")
    assert finding["status"] == "UNDETERMINED" and finding["reason"] == expected
    assert finding["source_sha256"] is finding["article_excerpt"] is finding["corpus_version"] is None
    assert finding["edition_resolution"]["selected_version"] is None


def test_boundaries_coverage_gap_overlap_and_no_sibling_substitution(tmp_path):
    _, cfg = fixture(tmp_path)
    data = doc(cfg)
    hist = data["histories"][0]
    a = hist["intervals"][0]
    b = dict(a, edition_id="older", effective_to_exclusive="2025-01-01", reviewed_open_end=False, pack_version="old")
    a["effective_from"] = "2025-01-01"
    hist["intervals"].append(b)
    def lookup(day: str) -> dict[str, Any]:
        return row(attach(cfg, data), f"Article 8.5 du Code civil en vigueur au {day}")["edition_resolution"]
    assert lookup("2024-12-31")["candidate_ids"] == ["older"]  # Never read v1 as if it were the old edition.
    assert lookup("2025-01-01")["selected_edition_id"] == a["edition_id"]
    assert lookup("2024-01-01")["reason"] == "edition_choice_required"
    assert lookup("2026-03-01")["reason"] == "outside_reviewed_coverage"
    assert lookup("2025-02-29")["reason"] == "invalid_requested_date"
    b["effective_to_exclusive"] = "2025-01-02"
    assert lookup("2025-01-01")["reason"] == "edition_overlap"
    b["effective_to_exclusive"] = "2024-12-31"
    assert lookup("2024-12-31")["reason"] == "edition_gap"
    dup = dict(hist, subdivision="another-book")
    data["histories"].append(dup)
    assert lookup("2025-01-01")["reason"] == "ambiguous_subdivision"
    data["histories"] = [data["histories"][1]]  # NL alone does not satisfy FR.
    assert lookup("2025-01-01")["reason"] == "provision_or_language_not_reviewed"


def test_relevant_date_is_not_inferred_from_an_invoice_or_unbound_parallel_qualifier(tmp_path):
    _, cfg = fixture(tmp_path)
    cfg = attach(cfg, doc(cfg))
    normal = row(cfg, "Article 8.5 du Code civil. Facture du 2025-06-05.")
    assert "edition_resolution" not in normal
    for wording in ("à la date des faits (facture du 2025-06-05)", "version au 2025-01-01 ou au 2024-01-01",
                    "version applicable en 2025"):
        ambiguous = row(cfg, f"Article 8.5 du Code civil {wording}.")
        assert ambiguous["reason"] == "date_required" and ambiguous["source_sha256"] is None


def test_unpinned_sidecar_is_ignored_and_pins_are_case_scoped(tmp_path):
    d, cfg = fixture(tmp_path)
    raw = json.dumps(doc(cfg)).encode()
    p = d / "reviewed-editions" / f"{digest(raw)}.json"
    for _ in range(2):
        install_reviewed_editions(d, raw, expected_sha256=digest(raw), corpus_pack_sha256=cfg.pack_sha256)
    provider = legal_corpus_provider({
        "CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE": "synthetic-only", "CASEPROOF_SUPABASE_PROFILE": "disposable-test",
        "CASEPROOF_SUPABASE_PROJECT_REF": "abcdefghijklmnopqrst", "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-ci",
        "CASEPROOF_LEGAL_CORPUS_BY_CASE": json.dumps({"a": str(d), "b": str(d)}),
        "CASEPROOF_EDITION_CATALOG_PINS": json.dumps({"a": digest(raw)}),
    })
    assertion = "Article 8.5 du Code civil en vigueur au 2025-01-01"
    assert row(provider("a"), assertion)["edition_resolution"]["state"] == "pinned_text"
    assert row(provider("b"), assertion)["reason"] == "requested_version_absent_from_chosen_corpus"
    assert provider("unknown") is None
    p.write_bytes(raw + b"\n")
    with pytest.raises(CorpusError, match="pin"):
        provider("a")
    p.unlink()
    with pytest.raises(CorpusError, match="unavailable"):
        provider("a")


def test_catalogue_refuses_bad_dates_duplicates_inverted_intervals_or_mismatched_pack(tmp_path):
    _, cfg = fixture(tmp_path)
    data = doc(cfg)
    raw = json.dumps(data).encode()
    with pytest.raises(CorpusError, match="different corpus"):
        decode_reviewed_editions(raw, expected_sha256=digest(raw), corpus_pack_sha256="b" * 64)
    dup = raw.replace(b'"schema_version": 1', b'"schema_version": 0, "schema_version": 1')
    with pytest.raises(CorpusError):
        decode_reviewed_editions(dup, expected_sha256=digest(dup), corpus_pack_sha256=cfg.pack_sha256)
    data["histories"][0]["intervals"][0].update(effective_to_exclusive="2024-01-01", reviewed_open_end=False)
    with pytest.raises(CorpusError):
        attach(cfg, data)
    data["histories"][0]["intervals"][0].update(effective_to_exclusive="2025-02-29")
    with pytest.raises(CorpusError):
        attach(cfg, data)


def test_backdated_correction_creates_a_new_knowledge_snapshot_without_rewriting_old_report(tmp_path):
    d, cfg = fixture(tmp_path)
    data = doc(cfg)
    body = docx_without_custom_xml([f"Article 8.5 du Code civil : « {DERIVED} » (version au 2025-01-01)."])
    class LocalDossier(DossierStore):
        def __init__(self) -> None:
            self.receipt_key = b"fixture-secret"
            self.snapshots: dict[str, Any] = {}

        def rpc(self, bearer, case, action, data=None):
            if action == "context":
                return {"bundle_signature": "fixture"}
            if action == "snapshot":
                self.snapshots[data["snapshot_hash"]] = json.loads(data["serialized"])
                return {}
            raise AssertionError(action)

        def sources(self, bearer, case, *, inspect_pdf=True):
            return ([{"role": "draft", "version_id": "draft", "sha256": digest(body)}], {"draft": body})

    store = LocalDossier()
    def apply():
        raw = json.dumps(data).encode()
        # Real DEV composition input, synthetic data; snapshots alone are in-memory for this test.
        install_reviewed_editions(d, raw, expected_sha256=digest(raw), corpus_pack_sha256=cfg.pack_sha256)
        store.legal_corpus_for = legal_corpus_provider({
        "CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE": "synthetic-only", "CASEPROOF_SUPABASE_PROFILE": "disposable-test",
        "CASEPROOF_SUPABASE_PROJECT_REF": "abcdefghijklmnopqrst", "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-ci",
            "CASEPROOF_LEGAL_CORPUS_BY_CASE": json.dumps({"test": str(d)}),
            "CASEPROOF_EDITION_CATALOG_PINS": json.dumps({"test": digest(raw)}),
        })
        result, _ = store.load("bearer", "test", "draft")
        checked = DossierView.model_validate(result)
        assert checked.legal_check and checked.legal_check.rows[0].edition_resolution
        return checked.snapshot_hash, checked.legal_check.rows[0]
    old_hash, old_row = apply()
    assert old_row.status == "PASS"
    first_candidate = old_row.edition_resolution.catalog_sha256
    data["reviewed_as_of"] = "2026-03-05T12:00:00Z"
    data["histories"][0]["intervals"][0]["review_flags"] = ["correction_pending"]
    new_hash, new_row = apply()
    assert new_hash != old_hash and new_row.status == "UNDETERMINED"
    assert new_row.edition_resolution.catalog_sha256 != first_candidate
    assert new_row.reason == "transition_review_required"
    assert store.snapshots[old_hash]["legal_check"]["rows"][0]["edition_resolution"]["catalog_sha256"] == first_candidate
    cold = legal_corpus_provider({
        "CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE": "synthetic-only", "CASEPROOF_SUPABASE_PROFILE": "disposable-test",
        "CASEPROOF_SUPABASE_PROJECT_REF": "abcdefghijklmnopqrst", "CASEPROOF_ORIGINALS_BUCKET": "caseproof-originals-ci",
        "CASEPROOF_LEGAL_CORPUS_BY_CASE": json.dumps({"test": str(d)}),
        "CASEPROOF_EDITION_CATALOG_PINS": json.dumps({"test": first_candidate}),
    })
    old = cold("test")
    assert old.edition_catalog.sha256 == first_candidate
    assert row(old, f"Article 8.5 du Code civil : « {DERIVED} » (version au 2025-01-01).")["status"] == "PASS"


def test_manual_date_is_only_a_basis_for_reading_text_not_a_legal_decision(tmp_path):
    _, cfg = fixture(tmp_path)
    approved = attach(cfg, doc(cfg))
    fr = cfg.records[0]
    manual = resolve_edition(approved.edition_catalog, act=fr.act, article=fr.article, language="fr",
                             requested_date="2025-01-01", date_basis="lawyer_selected_date", selected_record=fr)
    assert manual.state == "pinned_text" and manual.applicability == "human_review_required"
    for record in [replace(fr, source_artifact_kind="synthetic"),
                   replace(fr, source_notes="OFFLINE VERIFICATION FIXTURE")]:
        result = resolve_edition(approved.edition_catalog, act=fr.act, article=fr.article, language="fr",
                                 requested_date="2025-01-01", date_basis="draft_stated_date", selected_record=record)
        assert result.reason == "source_binding_mismatch"
