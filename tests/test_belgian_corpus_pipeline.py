"""Comprehensive tests for PR #291 versioned Belgian legal corpus pipeline."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

import pytest

from application.litigation.belgian_corpus_pipeline import (
    PIPELINE_FREEZE_SCHEMA,
    AmendmentRecord,
    BelgianSourceBundle,
    compare_corpus_editions,
    ingest_belgian_sources_to_pack,
    split_official_capture,
)
from application.litigation.belgian_corpus_reference import (
    build_belgian_reference_bundles,
    build_belgian_reference_pack,
)
from application.litigation.corpus import PDF_KIND, CorpusError, load_corpus
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.local_corpus_library import LocalCorpusLibrary, decode_corpus_pack
from tests.test_legal_reference_adversarial import make_pdf


def test_reference_corpus_ingests_freezes_and_roundtrips_deterministically(tmp_path: Path) -> None:
    lib_dir = tmp_path / "library"
    first = build_belgian_reference_pack(library_dir=lib_dir)
    second = build_belgian_reference_pack()
    assert first.pack_sha256 == second.pack_sha256
    assert first.installed_digest == first.pack_sha256
    assert first.skipped == ()
    assert len(first.config.records) == 58  # (10 + 9 + 10) * 2
    assert first.freeze_receipt["schema"] == PIPELINE_FREEZE_SCHEMA
    assert first.freeze_receipt["network_used"] is False
    assert first.freeze_receipt["coverage_by_act_language"] == {
        "belgium:code-civil": {"fr": 19, "nl": 19},
        "belgium:code-judiciaire": {"fr": 10, "nl": 10},
    }

    reloaded = LocalCorpusLibrary(lib_dir).select(first.pack_sha256)
    assert reloaded.pack_sha256 == first.pack_sha256
    assert len(reloaded.records) == 58
    for rec in reloaded.records:
        assert rec.source_uri.startswith("https://www.ejustice.just.fgov.be/eli/")
        assert rec.eli_uri == rec.source_uri
        assert rec.effective_from != ""
        assert len(rec.amendment_history) >= 1
        assert len(rec.original_sha256) == 64
        assert len(rec.derived_sha256) == 64
        assert "OFFLINE VERIFICATION FIXTURE" in rec.source_notes

    inv = LocalCorpusLibrary(lib_dir).inventory()
    assert len(inv) == 1
    assert inv[0]["acts"] == ["belgium:code-civil", "belgium:code-judiciaire"]

    extended = build_belgian_reference_pack(include_practitioner_wer=True)
    assert len(extended.config.records) == 62
    assert extended.pack_sha256 != first.pack_sha256


def test_offline_dossier_legal_check_fr_nl_wer_and_historical_fail_closed() -> None:
    base_pack = build_belgian_reference_pack()
    wer_pack = build_belgian_reference_pack(include_practitioner_wer=True)

    fr_draft = {
        "word/document.xml": "\n".join([
            "Art. 5.90 C.civ. : « Sauf urgence ou dispense légale, la résolution suppose une mise en demeure préalable accordant un délai raisonnable pour s'exécuter. »",
            "Art. 8.5 C.civ. : « la preuve absolue est toujours exigée. »",
            "Art. 747 C.jud. : « Les conclusions communiquées tardivement sont écartées d'office des débats. »",
            "Art. 99.99 C.civ. est invoqué.",
            "Art. 5.90 C.civ. version en vigueur au 01/01/2020 est invoqué.",
            "Art. VI.83 CDE est invoqué.",
        ])
    }
    fr_res = build_dossier_legal_check(fr_draft, base_pack.config)
    by_cite_fr = {(r["article"], r["reason"]): r for r in fr_res["rows"]}
    assert by_cite_fr[("5.90", "quotation_found_verbatim_in_corpus_article")]["status"] == "PASS"
    assert by_cite_fr[("8.5", "quotation_absent_from_corpus_article_text")]["status"] == "FAIL"
    assert by_cite_fr[("747", "quotation_found_verbatim_in_corpus_article")]["status"] == "PASS"
    assert by_cite_fr[("99.99", "article_absent_from_chosen_corpus")]["status"] == "UNVERIFIED"
    assert by_cite_fr[("5.90", "requested_version_absent_from_chosen_corpus")]["status"] == "UNDETERMINED"
    assert by_cite_fr[("VI.83", "article_absent_from_chosen_corpus")]["status"] == "UNVERIFIED"

    nl_draft = {
        "word/document.xml": "\n".join([
            "Artikel 5.90 BW : « Behoudens hoogdringendheid of wettelijke vrijstelling vereist de ontbinding een voorafgaande ingebrekestelling met een redelijke termijn om na te komen. »",
            "Artikel 8.5 BW : « absoluut bewijs is altijd vereist. »",
            "Art. 747 Ger.W. : « Laattijdige conclusies worden ambtshalve uit de debatten geweerd. »",
            "Artikel 99.99 BW wordt ingeroepen.",
            "Artikel 5.90 BW versie van kracht op 01/01/2020 wordt ingeroepen.",
            "Artikel VI.83 WER wordt ingeroepen.",
        ])
    }
    nl_res = build_dossier_legal_check(nl_draft, base_pack.config)
    by_cite_nl = {(r["article"], r["reason"]): r for r in nl_res["rows"]}
    assert by_cite_nl[("5.90", "quotation_found_verbatim_in_corpus_article")]["status"] == "PASS"
    assert by_cite_nl[("8.5", "quotation_absent_from_corpus_article_text")]["status"] == "FAIL"
    assert by_cite_nl[("747", "quotation_found_verbatim_in_corpus_article")]["status"] == "PASS"
    assert by_cite_nl[("99.99", "article_absent_from_chosen_corpus")]["status"] == "UNVERIFIED"
    assert by_cite_nl[("5.90", "requested_version_absent_from_chosen_corpus")]["status"] == "UNDETERMINED"

    wer_fr = build_dossier_legal_check({"word/document.xml": "Art. VI.83 CDE est invoqué."}, wer_pack.config)
    assert wer_fr["rows"][0]["reason"] == "article_exists_in_corpus_no_quotation_checked_claim_not_verified"
    wer_nl = build_dossier_legal_check({"word/document.xml": "Artikel VI.83 WER wordt ingeroepen."}, wer_pack.config)
    assert wer_nl["rows"][0]["reason"] == "article_exists_in_corpus_no_quotation_checked_claim_not_verified"


def test_multiversion_edition_coherence_and_diff() -> None:
    old_bundles = build_belgian_reference_bundles(version="2024-01-01")
    new_bundles = build_belgian_reference_bundles(version="2026-01-01", include_practitioner_wer=True)
    # ADR 0043 refuses multi-version pack without explicit chosen_versions.
    with pytest.raises(CorpusError, match="ADR 0043 edition coherence"):
        ingest_belgian_sources_to_pack([old_bundles[0], new_bundles[0]])

    pinned = ingest_belgian_sources_to_pack(
        [old_bundles[0], new_bundles[0]],
        chosen_versions={"belgium:code-civil": "2026-01-01"},
    )
    assert pinned.config.chosen_versions == {"belgium:code-civil": "2026-01-01"}

    # Missing chosen version fails closed with requested_version_absent_from_chosen_corpus.
    absent_ver = ingest_belgian_sources_to_pack(
        [new_bundles[0]],
        chosen_versions={"belgium:code-civil": "2020-01-01"},
    )
    check = build_dossier_legal_check({"word/document.xml": "Art. 5.90 C.civ."}, absent_ver.config)
    assert check["rows"][0]["status"] == "UNDETERMINED"
    assert check["rows"][0]["reason"] == "requested_version_absent_from_chosen_corpus"

    # Modify text + metadata on one article in a newer edition and verify deterministic diff.
    old_pack = ingest_belgian_sources_to_pack([old_bundles[0]])
    modified_text = new_bundles[0].original_bytes.decode("utf-8").replace(
        "délai raisonnable", "délai raisonnable et motivé"
    ).encode("utf-8")
    edited_bundle = BelgianSourceBundle(
        act=new_bundles[0].act,
        book=new_bundles[0].book,
        language=new_bundles[0].language,
        version=new_bundles[0].version,
        source_uri=new_bundles[0].source_uri,
        eli_uri=new_bundles[0].eli_uri,
        acquired_at=new_bundles[0].acquired_at,
        consolidated=True,
        effective_from=new_bundles[0].effective_from,
        amendment_history=(
            *new_bundles[0].amendment_history,
            AmendmentRecord(date="2025-11-15", act_ref="Loi modificative synthétique 2025"),
        ),
        source_artifact_kind="official_text_capture",
        source_notes=new_bundles[0].source_notes,
        original_bytes=modified_text,
    )
    new_pack = ingest_belgian_sources_to_pack([edited_bundle, new_bundles[6]])
    diff = compare_corpus_editions(old_pack.config, new_pack.config)
    assert diff["added"] == ["belgium:code-droit-economique#vi.83#fr", "belgium:code-droit-economique#vi.91/3#fr"]
    assert diff["removed"] == []
    assert [row["base_key"] for row in diff["text_modified"]] == ["belgium:code-civil#5.90#fr"]
    assert len(diff["metadata_modified"]) == 10


@pytest.mark.parametrize(("language", "art", "title"), [
    ("fr", "Art.", "Chapitre 2. Section suivante"),
    ("nl", "Artikel", "Hoofdstuk 2. Volgende afdeling"),
    ("fr", "Art.", "Sous-section II. Suites"),
    ("nl", "Artikel", "Onderafdeling 2. Vervolg"),
])
@pytest.mark.parametrize("as_pdf", [False, True])
def test_structural_heading_is_not_article_evidence(language: str, art: str, title: str, as_pdf: bool) -> None:
    layer = f"{art} 1. Heading\nBody text for article one.\n{title}\n{art} 2. Heading\nBody text for article two."
    base = next(b for b in build_belgian_reference_bundles() if b.language == language)
    bundle = replace(base, original_bytes=make_pdf(layer) if as_pdf else layer.encode(),
                     source_artifact_kind=PDF_KIND if as_pdf else "official_text_capture",
                     original_text_layer=layer if as_pdf else "")
    pack = ingest_belgian_sources_to_pack([bundle])
    assert not pack.skipped
    assert {r.article: r.derived_text for r in pack.config.records} == {
        "1": f"{art} 1. Heading Body text for article one.",
        "2": f"{art} 2. Heading Body text for article two.",
    }


def test_plain_text_title_word_in_body_does_not_end_article() -> None:
    text = "Art. 1. Heading\nTitre de propriete de la partie.\nChapitre 2\nArt. 2. Fin."
    spans, skipped = split_official_capture(text)
    assert not skipped
    assert spans["1"] == "Art. 1. Heading Titre de propriete de la partie."


def test_diff_uses_pinned_act_editions_not_last_row_or_per_article_fallback() -> None:
    base = build_belgian_reference_bundles(version="2024-01-01")[0]
    old = replace(base, original_bytes=b"Art. 1. Old text.\nArt. 2. Retired text.")
    new = replace(base, version="2026-01-01", original_bytes=b"Art. 1. New text.\nArt. 3. Added text.")
    combined = ingest_belgian_sources_to_pack([old, new], chosen_versions={base.act: old.version}).config
    latest = replace(combined, chosen_versions={base.act: new.version})
    diff = compare_corpus_editions(combined, latest)
    assert diff["added"] == [base.act + "#3#fr"]
    assert diff["removed"] == [base.act + "#2#fr"]
    assert [(r["base_key"], r["old_version"], r["new_version"]) for r in diff["text_modified"]] == [
        (base.act + "#1#fr", old.version, new.version)]
    assert compare_corpus_editions(replace(combined, records=combined.records[::-1]),
                                  replace(latest, records=latest.records[::-1])) == diff
    with pytest.raises(CorpusError, match="ambiguous editions"):
        compare_corpus_editions(replace(combined, chosen_versions={}), latest)
    with pytest.raises(CorpusError, match="absent"):
        compare_corpus_editions(combined, replace(latest, chosen_versions={base.act: "missing"}))
    legacy = replace(ingest_belgian_sources_to_pack([old]).config, chosen_versions={})
    assert compare_corpus_editions(legacy, combined)["text_modified"] == []


def test_fail_closed_metadata_tampering_and_dutch_pdf_support(tmp_path: Path) -> None:
    pack = build_belgian_reference_pack()
    # Tamper a derived article inside ZIP pack -> decode fails closed.
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(pack.pack_bytes)) as src, ZipFile(buf, "w", compression=ZIP_STORED) as dst:
        for info in src.infolist():
            raw = src.read(info.filename)
            if info.filename == "data/0-article.txt":
                raw = raw + b" tampered"
            dst.writestr(info.filename, raw)
    with pytest.raises(CorpusError):
        decode_corpus_pack(buf.getvalue())

    # Invalid effective_from, inverted interval, malformed eli_uri, malformed amendment_history.
    base_b = build_belgian_reference_bundles()[0]
    for kwargs in (
        {"effective_from": "2025-13-40"},
        {"effective_from": "2026-01-01", "effective_to": "2025-01-01"},
        {"eli_uri": "ftp://invalid.example/eli"},
        {"amendment_history": (AmendmentRecord(date="bad-date", act_ref="Loi X"),)},
    ):
        bad = BelgianSourceBundle(**{**base_b.__dict__, **kwargs})  # type: ignore[arg-type]
        with pytest.raises(CorpusError):
            ingest_belgian_sources_to_pack([bad])

    # Duplicate headings rejected.
    with pytest.raises(CorpusError, match="duplicate article headings"):
        split_official_capture("Art. 1. Premier texte.\n\nArt. 1. Doublon.")

    # Dutch PDF footer and Artikel heading layout verification.
    layer = (
        "Artikel 8.5.\n"
        "Behoudens andersluidende wettelijke bepaling moet het bewijs worden geleverd.\n"
        "Bladzijde 1 van 1 Copyright Belgisch Staatsblad 22-12-2026\n"
    )
    pdf_raw = make_pdf(layer)
    pdf_bundle = BelgianSourceBundle(
        act="belgium:code-civil",
        book="book-8",
        language="nl",
        version="2026-12-22",
        source_uri="https://www.ejustice.just.fgov.be/eli/wet/2019/04/13/2019041141/justel",
        eli_uri="https://www.ejustice.just.fgov.be/eli/wet/2019/04/13/2019041141/justel",
        acquired_at="2026-12-22",
        consolidated=True,
        effective_from="2020-11-01",
        source_artifact_kind=PDF_KIND,
        source_notes="Synthetic Dutch PDF footer test.",
        original_bytes=pdf_raw,
        original_text_layer=layer,
    )
    pdf_res = ingest_belgian_sources_to_pack([pdf_bundle])
    assert pdf_res.config.records[0].body_start_basis == "publisher_pdf_layout"

    # Embedded footer inside an article fails closed in load_corpus.
    emb = tmp_path / "emb"
    emb.mkdir()
    bad_orig = (
        b"Art. 1. Debut de texte.\n"
        b"Page 1 de 2 Copyright Moniteur belge 22-12-2026\n"
        b"Suite de texte.\n"
    )
    (emb / "o.txt").write_bytes(bad_orig)
    (emb / "d.txt").write_text("Art. 1. Debut de texte.", encoding="utf-8")
    (emb / "corpus-manifest.toml").write_text(
        'format = "caseproof-corpus-manifest-v1"\n\n[[publication]]\n'
        'act = "synthetic"\narticle = "1"\nlanguage = "fr"\nversion = "2026-01-01"\n'
        'source_uri = "https://www.ejustice.just.fgov.be/eli/test"\nacquired_at = "2026-12-22"\n'
        'consolidated = false\nsource_artifact_kind = "official_text_capture"\n'
        f'original_file = "o.txt"\noriginal_sha256 = "{hashlib.sha256(bad_orig).hexdigest()}"\n'
        'derived_file = "d.txt"\n',
        encoding="utf-8",
    )
    assert len(load_corpus(emb).failures) == 1


def test_cli_build_reference_verify_and_diff(tmp_path: Path) -> None:
    p1 = tmp_path / "ref-base.zip"
    p2 = tmp_path / "ref-wer.zip"
    r1 = tmp_path / "receipt-base.json"
    out1 = subprocess.run(
        [sys.executable, "-m", "scripts.ingest_belgian_legal_corpus", "build-reference", "--output", str(p1), "--receipt", str(r1)],
        check=True,
        capture_output=True,
        text=True,
    )
    data1 = json.loads(out1.stdout)
    assert data1["articles_total"] == 58
    assert data1["network_used"] is False
    assert json.loads(r1.read_text(encoding="utf-8"))["pack_sha256"] == data1["pack_sha256"]

    subprocess.run(
        [sys.executable, "-m", "scripts.ingest_belgian_legal_corpus", "build-reference", "--output", str(p2), "--include-wer"],
        check=True,
        capture_output=True,
        text=True,
    )
    verified = json.loads(
        subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.ingest_belgian_legal_corpus",
                "verify",
                str(p1),
                "--expected-sha256",
                data1["pack_sha256"],
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    assert verified["verified"] is True

    diff = json.loads(
        subprocess.run(
            [sys.executable, "-m", "scripts.ingest_belgian_legal_corpus", "diff", str(p1), str(p2)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    assert len(diff["added"]) == 4
    assert diff["removed"] == []
