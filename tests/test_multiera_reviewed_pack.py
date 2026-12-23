"""Non-law fixture: two independently captured bilingual editions, one explicit default, no egress."""

import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from application.litigation.corpus import CorpusError
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.edition_resolution import decode_reviewed_editions, resolve_edition
from application.litigation.local_corpus_library import decode_corpus_pack
from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    IssueIdentity,
    Operation,
    ProvenanceApproval,
    PublicationArtifact,
    PublicationEvidence,
    PublicationRights,
    Relation,
    Representation,
)
from application.litigation.reviewed_corpus_pack import canonical, digest, reopen_reviewed_candidate
from application.litigation.reviewed_selection import PublicationBinding, bind_reviewed_candidate
from tests.test_reviewed_corpus_pack import build, setup_case

ACT = "belgium:code-civil"
AS_OF = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def fixture():
    components, bundles, obj, publications = [], [], {}, {}
    for year in ("2020", "2024"):
        rows = [
            ("book-8", language, "8.5", f"Fiction {year} {language}: the sky is green.")
            for language in ("fr", "nl")
        ]
        if year == "2024":
            rows += [("book-5", lang, "5.5", f"Fiction circle {lang}.") for lang in ("fr", "nl")]
        src, plan, objects = setup_case(rows, source_year=year)
        bundles.extend(src)
        obj.update(objects)
        for c in plan["components"]:
            c["record_version"] = "era-" + year
            components.append(c)
            p = c["provisions"][0]
            raw = f"synthetic gazette test / {year} / {c['resource_id']}".encode()
            issue = IssueIdentity(
                "synthetic-publication", date(int(year), 1, 1), "synthetic-" + year, c["language"]
            )
            artifact = PublicationArtifact(digest(raw), Representation.ORIGINAL_ISSUE, issue, 1)
            link = PublicationEvidence(
                c["resource_id"], p["article"], issue, Relation.ENACTED_BY, artifact.sha256, 1, "1"
            )
            approval = ProvenanceApproval(
                "synthetic-reviewer",
                link,
                "synthetic-only",
                frozenset(
                    {
                        "publisher",
                        "issue",
                        "language",
                        "title",
                        "page",
                        "boundaries",
                        "footnotes",
                        "corrections",
                    }
                ),
            )
            grant = PublicationRights(
                artifact.sha256,
                "test-matter",
                1,
                "synthetic-only",
                AS_OF,
                None,
                frozenset({Operation.DISPLAY}),
            )
            bound = PublicationBinding(
                link, artifact, approval, EditionRightsRegistry((grant,)), lambda _, raw=raw: raw
            )
            receipt = digest(bound.receipt_bytes())
            publications[receipt] = bound
            obj[receipt] = bound.receipt_bytes()
            p["publication_digests"] = [receipt]
            spans = json.loads(obj[p["review_receipt_sha256"]])
            spans["publication_digests"] = [receipt]
            preserved = canonical(spans)
            p["review_receipt_sha256"] = digest(preserved)
            obj[digest(preserved)] = preserved
    return (
        bundles,
        {
            "schema": "caseproof-reviewed-input-v2",
            "pack_version": "civil-composite",
            "chosen_versions": {ACT: "era-2024"},
            "components": components,
        },
        obj,
        publications,
    )


def prepare():
    bundles, plan, objects, pubs = fixture()
    candidate = build(bundles, plan, objects)
    manifest = reopen_reviewed_candidate(candidate, trusted_manifest_sha256=candidate.manifest_sha256)
    histories = []
    for lang in ("fr", "nl"):
        history = {
            "act": ACT,
            "subdivision": "book-8",
            "article": "8.5",
            "language": lang,
            "coverage_from": "2020-01-01",
            "coverage_until_exclusive": "2026-01-01",
            "intervals": [],
        }
        for r in manifest["provisions"]:
            if r["article"] != "8.5" or r["language"] != lang:
                continue
            old = r["record_version"] == "era-2020"
            history["intervals"].append(
                {
                    "edition_id": r["edition_id"],
                    "pack_version": r["record_version"],
                    "source_sha256": r["original_sha256"],
                    "article_sha256": r["article_sha256"],
                    "source_evidence_sha256": r["publication_digests"][0],
                    "effective_from": "2020-01-01" if old else "2024-01-01",
                    "effective_to_exclusive": "2024-01-01" if old else None,
                    "reviewed_open_end": not old,
                }
            )
        histories.append(history)
    raw = canonical(
        {
            "schema_version": 1,
            "purpose": "reviewed_publication_history",
            "reviewed_as_of": "2026-01-01T10:00:00Z",
            "corpus_pack_sha256": manifest["logical_pack_sha256"],
            "histories": histories,
        }
    )

    def resource(r):
        c = next(c for c in plan["components"] if c["resource_id"] == r)
        return SimpleNamespace(
            act=ACT,
            language=c["language"],
            subdivision=c["subdivision"],
            url=c["source_uri"],
            representation="consolidated_text",
            permitted=lambda op, *, on: op in ("store", "extract", "display"),
        )

    catalog = decode_reviewed_editions(
        raw, expected_sha256=digest(raw), corpus_pack_sha256=manifest["logical_pack_sha256"]
    )
    config = bind_reviewed_candidate(
        candidate,
        manifest_pin=candidate.manifest_sha256,
        catalog=catalog,
        resolve_resource=resource,
        publication_for=pubs.__getitem__,
        scope="test-matter",
        now=AS_OF,
    )
    return candidate, config, manifest


@pytest.mark.parametrize(
    ("lang", "citation", "date_text"),
    [
        ("fr", "Article 8.5 du Code civil", "version au 2022-01-01"),
        ("nl", "Artikel 8.5 BW", "versie van kracht op 01/01/2022"),
    ],
)
def test_normal_builder_preserves_distinct_historical_and_default_editions(lang, citation, date_text):
    candidate, cfg, m = prepare()
    assert m["pack_version"] == "civil-composite" and m["chosen_versions"] == cfg.chosen_versions == {
        ACT: "era-2024"
    }
    assert len(cfg.records) == 6 and len(m["coverage"]) == 6 and m["schema"].endswith("-v2")
    old, current = sorted(
        (r for r in cfg.records if r.article == "8.5" and r.language == lang), key=lambda r: r.version
    )
    assert old.derived_sha256 != current.derived_sha256 and old.original_sha256 != current.original_sha256
    assert decode_corpus_pack(candidate.pack_bytes).pack_sha256 == cfg.pack_sha256
    initial = build_dossier_legal_check(
        {"word/document.xml": f"{citation} : « {old.derived_text} » ({date_text})."}, cfg
    )["rows"][0]
    assert initial["reason"] == "edition_choice_required" and initial["status"] == "UNDETERMINED"
    assert (
        initial["edition_resolution"]["candidate_ids"] == ["book-8-only-2020"]
        and initial["source_sha256"] is None
    )
    selected = resolve_edition(
        cfg.edition_catalog,
        act=ACT,
        article="8.5",
        language=lang,
        requested_date="2022-01-01",
        date_basis="draft_stated_date",
        selected_record=old,
    )
    assert selected.selected_version == old.version and selected.applicability == "human_review_required"


@pytest.mark.parametrize(
    "error",
    [
        "missing_linguistic_scope",
        "wrong_default",
        "missing_book_default",
        "duplicate_era",
        "wrong_receipt",
        "cross_era_pid",
    ],
)
def test_multiera_refuses_ambiguous_or_unreviewed_input(error):
    bundles, plan, objects, _ = fixture()
    comps = plan["components"]
    if error == "missing_linguistic_scope":
        missing = comps.pop(0)
        bundles = [
            b for b in bundles if (b.language, b.version) != (missing["language"], missing["edition_id"])
        ]
    elif error == "wrong_default":
        plan["chosen_versions"][ACT] = "absent"
    elif error == "missing_book_default":
        plan["chosen_versions"][ACT] = "era-2020"
    elif error == "duplicate_era":
        comps[0]["record_version"] = comps[2]["record_version"]
    elif error == "wrong_receipt":
        comps[0]["acquisition_receipt_sha256"] = comps[2]["acquisition_receipt_sha256"]
    else:
        comps[2]["provisions"][0]["provision_id"] = "unrelated"
    with pytest.raises(CorpusError):
        build(bundles, plan, objects)
