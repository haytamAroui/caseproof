"""Offline: normal reviewed builder -> release binder -> real dated dossier selection code."""

import json
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from application.litigation.corpus_release import Candidate, ReleaseRefused, bind_reviewed_manifest, observe
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.reviewed_corpus_pack import canonical, digest
from application.litigation.statutory_provenance import bind_provisions
from apps.api.dossier_edition_choice import EditionChoice, require_fresh_choices, selected_projection
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_multiera_reviewed_pack import prepare


def release(out, m, *, alter=None):
    if alter:
        alter(m)
    raw = canonical(m)
    known = {c["resource_id"] for c in m["components"]}
    return bind_reviewed_manifest(
        manifest_bytes=raw,
        trusted_manifest_sha256=digest(raw),
        pack_sha256=digest(out.pack_bytes),
        parser_build=m["parser_build"],
        acquired_by="synthetic-review",
        rights_versions=dict.fromkeys(known, 1),
        registry_contains=known.__contains__,
    )


def test_immutable_ledger_keeps_sibling_eras_and_unavailable_rows_separate():
    out, cfg, manifest = prepare()
    candidate = release(out, manifest)
    assert Candidate.from_payload(json.loads(canonical(candidate.payload()))).digest == candidate.digest
    assert len(candidate.sources) == len(cfg.records) == 6
    editions = {(r.resource_id, r.edition_id, r.record_version): r.original_sha256 for r in candidate.sources}
    assert editions == {
        (r["resource_id"], r["edition_id"], r["record_version"]): r["original_sha256"]
        for r in manifest["components"]
    }
    assert (
        len(candidate.coverage) == 12
        and len([entry for entry in candidate.coverage if json.loads(entry)[-1] == "pending_review"]) == 6
    )
    # Mutating one text/edition changes that observation only. Do not mask an archive change with its newer sibling.
    changed = replace(
        candidate, sources=(replace(candidate.sources[0], articles_sha256="3" * 64), *candidate.sources[1:])
    )
    diff = observe(candidate, changed)
    assert len(diff) == 6
    assert {key: changes for key, changes in diff.items() if changes} == {
        candidate.sources[0].observation_id: ("article_text",)
    }
    swapped = json.loads(out.manifest_bytes)
    swapped["provisions"][0]["original_sha256"] = "3" * 64
    with pytest.raises(ReleaseRefused, match="does not match"):
        release(out, swapped)


@pytest.mark.parametrize(
    ("lang", "label", "when"),
    [
        ("fr", "Article 8.5 du Code civil", "version au 2022-01-01"),
        ("nl", "Artikel 8.5 BW", "versie van kracht op 01/01/2022"),
    ],
)
def test_reviewed_old_source_is_actually_selectable_without_weakening_citation(lang, label, when):
    out, cfg, manifest = prepare()
    released = release(out, manifest)
    refs = bind_provisions(
        cfg.records, manifest, release_sha256=released.digest, manifest_sha256=out.manifest_sha256
    )
    cfg = replace(
        cfg,
        reviewed_provisions=refs,
        reviewed_manifest_sha256=out.manifest_sha256,
        synthetic_test_dataset=True,
    )
    records = sorted(
        [r for r in cfg.records if r.article == "8.5" and r.language == lang], key=lambda r: r.version
    )
    old, current = records
    assert refs.by_record[old.key].edition_id != refs.by_record[current.key].edition_id
    assert refs.by_record[old.key].publication_digests != refs.by_record[current.key].publication_digests
    for quoted, expected in [(old.derived_text, "PASS"), (current.derived_text, "FAIL")]:
        raw = docx_without_custom_xml([f"{label} : « {quoted} » ({when})."])
        regions = {r.part: r.text for r in extract_docx_text_regions(raw, count_paragraphs=True).regions}
        checked = build_dossier_legal_check(regions, cfg)
        parent = {"legal_check": checked, "findings": reviewable_legal_findings(checked, regions)}
        offered = checked["rows"][0]
        assert offered["status"] == "UNDETERMINED" and offered["reason"] == "edition_choice_required"
        selected, _ = selected_projection(
            parent,
            raw,
            cfg,
            EditionChoice(
                request_id=uuid4(),
                reference_id=offered["reference_id"],
                catalog_sha256=cfg.edition_catalog.sha256,
                edition_id="book-8-only-2020",
            ),
        )
        assert checked["reviewed_release_sha256"] == released.digest
        repinned = replace(cfg, reviewed_provisions=replace(refs, release_sha256="b" * 64))
        with pytest.raises(HTTPException, match="reviewed edition approval changed"):
            selected_projection(
                parent,
                raw,
                repinned,
                EditionChoice(
                    request_id=uuid4(),
                    reference_id=offered["reference_id"],
                    catalog_sha256=cfg.edition_catalog.sha256,
                    edition_id="book-8-only-2020",
                ),
            )
        assert selected["status"] == expected and selected["source_sha256"] == old.derived_sha256
        assert selected["reviewed_provenance"] == refs.by_record[old.key].model_dump(mode="json")
        assert selected["edition_resolution"]["applicability"] == "human_review_required"
        require_fresh_choices(
            {
                "legal_check": {**checked, "rows": [selected]},
                "legal_edition_bindings": {
                    selected["reference_id"]: {
                        "catalog_sha256": cfg.edition_catalog.sha256,
                        "edition_id": "book-8-only-2020",
                    }
                },
            },
            cfg,
        )
        assert parent["legal_check"]["rows"][0]["reason"] == "edition_choice_required"
