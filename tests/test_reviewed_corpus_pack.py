"""Synthetic non-law; no publisher access, rights approvals or legal release implied."""

from __future__ import annotations

import io
import json
import tomllib
from dataclasses import replace
from types import SimpleNamespace
from zipfile import ZIP_STORED, ZipFile

import pytest

from application.litigation.belgian_corpus_pipeline import (
    BelgianSourceBundle,
    ingest_belgian_sources_to_pack,
    split_official_capture,
)
from application.litigation.belgian_corpus_reference import build_belgian_reference_bundles
from application.litigation.corpus import CorpusError
from application.litigation.local_corpus_library import decode_corpus_pack
from application.litigation.reviewed_corpus_pack import (
    ReviewedCandidate,
    build_reviewed_candidate,
    canonical,
    digest,
    reopen_reviewed_candidate,
)


def setup_case(rows=None, *, source_year="2024"):
    if rows is None:
        rows = [
            ("book-8", "fr", "8.5", "Fiction F: deux carrés ne sont pas rouges."),
            ("book-8", "nl", "8.5", "Fictie N: twee vierkanten zijn niet rood."),
            ("book-5", "fr", "5.5", "Fiction: cinq cercles restent verts."),
        ]
    objects = {}

    def store(value):
        raw = value if isinstance(value, bytes) else canonical(value)
        d = digest(raw)
        objects[d] = raw
        return d

    comps, bundles = [], []
    for book, lang, article, body in rows:
        resource = f"dummy.{book}.{lang}"
        uri = f"https://publisher.invalid/{resource}"
        edition = f"{book}-only-{source_year}"
        text = f"{'Article' if lang == 'fr' else 'Artikel'} {article}. {body}"
        raw = text.encode()
        loc = {
            "act": "belgium:code-civil",
            "subdivision": book,
            "language": lang,
            "edition_id": edition,
            "resource_id": resource,
        }
        source = {"source_uri": uri, "original_sha256": digest(raw)}
        pid = f"dummy:{book}:{article}"
        inv = store(
            {
                **loc,
                "schema": "caseproof-reviewed-inventory-v1",
                "reviewer": "operator-toc",
                "expected_articles": [article, "999"],
                "table_of_contents_sha256": store(b"separate synthetic TOC"),
            }
        )
        acq = store(
            {
                **loc,
                **source,
                "schema": "caseproof-reviewed-acquisition-v1",
                "reviewer": "operator-source",
                "basis": "local_import",
                "capture_receipt_sha256": store(
                    {
                        "schema": "caseproof-public-source-acquisition-v1",
                        "resource_id": resource,
                        "document_id": "dummy-doc-" + book,
                        "method": "local_import",
                        "language": lang,
                        "source_uri": uri,
                        "sha256": digest(raw),
                        "byte_count": len(raw),
                        "acquired_at": "2024-01-01T00:00:00Z",
                        "status": "identity_matched_pending_review",
                        "eligible_for_publication": False,
                        "media_type": "text/plain",
                    }
                ),
            }
        )
        rights = store(
            {
                **loc,
                **source,
                "schema": "caseproof-reviewed-pack-build-rights-v1",
                "reviewer": "operator-policy",
                "prepare_unpublished_candidate": True,
                "decision_evidence_sha256": store(b"synthetic rights"),
            }
        )
        rev = store(
            {
                **loc,
                **source,
                "schema": "caseproof-reviewed-span-v1",
                "reviewer": "operator-span",
                "article": article,
                "provision_id": pid,
                "article_sha256": digest(raw),
                "start": 0,
                "end": len(text),
                "span_sha256": digest(raw),
                "publication_digests": [],
            }
        )
        comps.append(
            {
                **loc,
                **source,
                "inventory_sha256": inv,
                "rights_receipt_sha256": rights,
                "acquisition_receipt_sha256": acq,
                "provisions": [
                    {
                        "article": article,
                        "provision_id": pid,
                        "state": "include",
                        "article_sha256": digest(raw),
                        "review_receipt_sha256": rev,
                        "publication_digests": [],
                    },
                    {
                        "article": "999",
                        "provision_id": f"dummy:{book}:999",
                        "state": "pending_review",
                        "reason": "not_visible",
                    },
                ],
            }
        )
        bundles.append(
            BelgianSourceBundle(loc["act"], book, lang, edition, uri, uri, "2024-01-01T00:00:00Z", True, raw)
        )
    return (
        bundles,
        {
            "schema": "caseproof-reviewed-input-v1",
            "pack_version": "pilot-components-001",
            "components": comps,
        },
        objects,
    )


def build(bundles, data, objects):
    def resolver(resource):
        c = next(i for i in data["components"] if i["resource_id"] == resource)
        return SimpleNamespace(
            document_id="dummy-doc-" + c["subdivision"],
            act=c["act"],
            language=c["language"],
            subdivision=c["subdivision"],
            url=c["source_uri"],
            representation="consolidated_text",
            permitted=lambda op, *, on: op in ("store", "extract"),
        )

    raw = canonical(data)
    return build_reviewed_candidate(
        bundles,
        plan_bytes=raw,
        expected_plan_sha256=digest(raw),
        read_evidence=objects.__getitem__,
        resolve_resource=resolver,
    )


def test_canonical_candidate_offset_and_edition_not_act_wide_fallback():
    b, p, obj = setup_case()
    out = build(b, p, obj)
    second = build(list(reversed(b)), {**p, "components": list(reversed(p["components"]))}, obj)
    assert out.pack_bytes == second.pack_bytes
    m = reopen_reviewed_candidate(out, trusted_manifest_sha256=out.manifest_sha256)
    assert m["state"] == "unpublished_candidate"
    assert {(c["subdivision"], c["edition_id"]) for c in m["components"]} == {
        ("book-5", "book-5-only-2024"),
        ("book-8", "book-8-only-2024"),
    }
    assert len({c["resource_id"] for c in m["components"]}) == 3
    assert {r.version for r in decode_corpus_pack(out.pack_bytes).records} == {p["pack_version"]}
    assert all(
        c["expected"] == 2 and c["loaded"] == 1 and c["not_included"][0]["article"] == "999"
        for c in m["coverage"]
    )
    assert all(row["end"] > 0 and row["basis"] == "consolidation_only" for row in m["provisions"])
    with pytest.raises(CorpusError):
        reopen_reviewed_candidate(
            ReviewedCandidate(out.pack_bytes + b"x", out.manifest_bytes),
            trusted_manifest_sha256=out.manifest_sha256,
        )
    with pytest.raises(CorpusError):
        reopen_reviewed_candidate(out, trusted_manifest_sha256="0" * 64)


@pytest.mark.parametrize(
    "bad",
    [
        "unknown",
        "number",
        "negation",
        "wrong-language",
        "unreviewed",
        "wrong-object",
        "missing-review",
        "not-authorized",
        "ignored-heading",
        "ambiguous",
    ],
)
def test_negative_controls(bad):
    b, p, obj = setup_case()
    c = p["components"][0]
    if bad == "unknown":
        c["provisions"][0]["article"] = "8.500"
    elif bad in ("number", "negation"):
        source = (
            b[0].original_bytes.replace(b"deux", b"trois")
            if bad == "number"
            else b[0].original_bytes.replace(b"ne sont pas", b"sont")
        )
        b[0] = replace(b[0], original_bytes=source)
    elif bad == "wrong-language":
        c["language"] = "nl"
    elif bad == "unreviewed":
        p["components"].pop()
    elif bad == "wrong-object":
        obj[c["inventory_sha256"]] = b"other"
    elif bad == "missing-review":
        del obj[c["provisions"][0]["review_receipt_sha256"]]
    elif bad == "not-authorized":
        r = json.loads(obj[c["rights_receipt_sha256"]])
        r["prepare_unpublished_candidate"] = False
        c["rights_receipt_sha256"] = digest(canonical(r))
        obj[c["rights_receipt_sha256"]] = canonical(r)
    elif bad == "ignored-heading":
        c["provisions"].pop()
    else:
        p["components"].append(c)
    with pytest.raises((CorpusError, KeyError)):
        build(b, p, obj)


def test_old_reference_summaries_do_not_become_law_even_if_relabelled():
    b, p, obj = setup_case()
    fake = build_belgian_reference_bundles()[0]
    c = p["components"][0]
    b[0] = replace(
        b[0],
        source_artifact_kind="official_text_capture",
        source_notes="",
        original_bytes=fake.original_bytes,
    )
    c["original_sha256"] = digest(fake.original_bytes)
    with pytest.raises(CorpusError, match="fixture"):
        build(b, p, obj)
    assert all(
        x.source_artifact_kind == "synthetic"
        for x in build_belgian_reference_bundles(include_practitioner_wer=True)
    )


def test_partial_language_named_as_pending_and_no_translation_or_current_alias():
    b, p, obj = setup_case()
    nl = p["components"][1]
    nl["provisions"][0] = {
        "article": "8.5",
        "provision_id": "dummy:book-8:8.5",
        "state": "pending_review",
        "reason": "nl_source_absent",
    }
    for field in ("rights_receipt_sha256", "acquisition_receipt_sha256", "original_sha256", "source_uri"):
        nl[field] = None
    del b[1]
    out = build(b, p, obj)
    m = json.loads(out.manifest_bytes)
    nlrow = next(c for c in m["coverage"] if c["language"] == "nl")
    assert nlrow["loaded"] == 0 and nlrow["pending_review"] == 2
    assert all(r.language == "fr" for r in decode_corpus_pack(out.pack_bytes).records)


def test_shared_original_transport_bounds_v1_compatibility_and_repeatable_bytes():
    b, _, _ = setup_case()
    # Many provisions from the same preserved text; stored only once.
    text = "\n".join(f"Art. {i}. Toren {i}." for i in range(1, 34))
    item = replace(b[0], original_bytes=text.encode())
    packed = ingest_belgian_sources_to_pack([item])
    with ZipFile(io.BytesIO(packed.pack_bytes)) as z:
        names = z.namelist()
        assert len([n for n in names if n.startswith("data/blob-")]) == 1
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist())
        # Construct historical v1 transport: separate original member per article.
        old = io.BytesIO()
        with ZipFile(old, "w", compression=ZIP_STORED) as target:
            manifest = z.read("corpus-manifest.toml").decode().split("[[publication]]")
            for idx, part in enumerate(manifest[1:]):
                source = tomllib.loads(part)["original_file"]
                name = f"data/{idx}-source.bin"
                target.writestr(name, z.read(source))
                manifest[idx + 1] = part.replace(source, name)
            target.writestr("corpus-manifest.toml", "[[publication]]".join(manifest))
            for n in names:
                if n.endswith("-article.txt") or n == "act-aliases.toml":
                    target.writestr(n, z.read(n))
    assert decode_corpus_pack(old.getvalue()).pack_sha256 == packed.pack_sha256
    assert len(old.getvalue()) > len(packed.pack_bytes)
    spans, skipped = split_official_capture(
        "Article 1bis. § 1. Texte.\nSous-section II. Titre\nArtikel 2ter. § 2. Ander."
    )
    assert spans.keys() == {"1bis", "2ter"} and not skipped


def test_large_source_is_not_duplicated_for_33_article_pack():
    b, _, _ = setup_case()
    raw = ("Q" * (1300 * 1024) + "\n" + "\n".join(f"Art. {i}. Rij {i}." for i in range(1, 34))).encode()
    assert len(raw) * 33 > 40 * 1024 * 1024  # old encoder rejected this
    result = ingest_belgian_sources_to_pack([replace(b[0], original_bytes=raw)])
    assert len(result.pack_bytes) < 2 * 1024 * 1024
    records = decode_corpus_pack(result.pack_bytes).records
    assert len(records) == 33 and all(r.original_bytes is records[0].original_bytes for r in records)


@pytest.mark.parametrize(
    "extra",
    [
        {"parser_aliases": {"C.civ.": "other-act"}},
        {"effective_from": "2022-01-01"},
        {"article_overrides": {"8.5": {"body_start": "wrong"}}},
    ],
)
def test_reviewed_input_does_not_import_unsigned_temporal_or_selection_overrides(extra):
    b, p, obj = setup_case()
    b[0] = replace(b[0], **extra)
    with pytest.raises(CorpusError, match="unapproved selectors"):
        build(b, p, obj)


def test_partial_fixture_summary_fails_even_with_new_surrounding_source_and_clean_labels():
    source = next(b for b in build_belgian_reference_bundles() if b.book == "book-8" and b.language == "fr")
    snippets, _ = split_official_capture(source.original_bytes.decode())
    body = snippets["8.5"].split("8.5. ", 1)[1]
    b, p, obj = setup_case([("book-8", "fr", "8.5", body)])
    # Simulate the legacy fixture exactly, but under changed surrounding bytes.
    b[0] = replace(b[0], original_bytes=("Independent header\n" + snippets["8.5"]).encode())
    orig = digest(b[0].original_bytes)
    c = p["components"][0]
    c["original_sha256"] = orig

    def add(data):
        raw = canonical(data)
        d = digest(raw)
        obj[d] = raw
        return d

    for field in ("rights_receipt_sha256", "acquisition_receipt_sha256"):
        rec = json.loads(obj[c[field]])
        rec["original_sha256"] = orig
        if field == "acquisition_receipt_sha256":
            cap = json.loads(obj[rec["capture_receipt_sha256"]])
            cap.update(sha256=orig, byte_count=len(b[0].original_bytes))
            rec["capture_receipt_sha256"] = add(cap)
        c[field] = add(rec)
    with pytest.raises(CorpusError, match="reference summary"):
        build(b, p, obj)


def test_separately_reviewed_html_layer_actually_bound_to_unchanged_source():
    b, p, obj = setup_case([("book-8", "fr", "8.5", "Fiction F: deux carrés ne sont pas rouges.")])
    c = p["components"][0]
    text = b[0].original_bytes.decode()
    original = f'<html lang="fr"><head><title>metadata only</title></head><body><main><p>{text}</p></main></body></html>'.encode()
    original_sha = digest(original)
    b[0] = replace(b[0], source_artifact_kind="official_static_html", original_bytes=original)
    c["original_sha256"] = original_sha

    def add(data):
        raw = canonical(data)
        d = digest(raw)
        obj[d] = raw
        return d

    for field in ("rights_receipt_sha256", "acquisition_receipt_sha256"):
        rec = json.loads(obj[c[field]])
        rec["original_sha256"] = original_sha
        if field == "acquisition_receipt_sha256":
            cap = json.loads(obj[rec["capture_receipt_sha256"]])
            cap.update(sha256=original_sha, byte_count=len(original), media_type="text/html")
            rec["capture_receipt_sha256"] = add(cap)
        c[field] = add(rec)
    row = c["provisions"][0]
    rev = json.loads(obj[row["review_receipt_sha256"]])
    rev["original_sha256"] = original_sha
    row["review_receipt_sha256"] = add(rev)
    out = build(b, p, obj)
    r = decode_corpus_pack(out.pack_bytes).records[0]
    assert r.original_bytes == original
    assert r.original_text_layer == text
    assert json.loads(out.manifest_bytes)["provisions"][0]["span_basis"] == "static_html_layer"


@pytest.mark.parametrize(
    "bad_html",
    [
        "<main lang='nl'><p>Art. 1. wrong language</p></main>",
        "<main lang='fr'><table><tr><td>column</td></tr></table></main>",
        "<main lang='fr'><p hidden>Art. 1. Invisible</p></main>",
        "<main lang='fr'><p>Fiction</p></main><main lang='fr'><p>other</p></main>",
        "<link rel='stylesheet'><main lang='fr'><p>Fiction</p></main>",
    ],
)
def test_unbounded_or_ambiguous_html_is_never_an_official_text_span(bad_html):
    b, _, _ = setup_case()
    with pytest.raises(CorpusError, match="HTML layout"):
        ingest_belgian_sources_to_pack(
            [replace(b[0], original_bytes=bad_html.encode(), source_artifact_kind="official_static_html")]
        )
