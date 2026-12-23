"""Private measurement gates; disposable signed policy + fictional source, NOT a lawyer-reviewed benchmark."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest

from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.edition_resolution import resolve_edition
from application.litigation.private_statutory_scoring import private_target
from application.litigation.statutory_benchmark import digest, evaluate, freeze, input_id
from infrastructure.legal_sources.reviewed_access import from_environ
from scripts.run_statutory_benchmark import main
from tests.test_reviewed_publication_workflow import CASE, approve, install


@pytest.fixture
def sample(tmp_path):
    env, policy, ledger, _, _, _ = install(tmp_path, "fr", dated=True)
    release = next(iter(policy["releases"]))
    # The disposable operator key simulates approval/withdrawal. Nothing leaves tmp_path.
    # This is not a right to use real legislation or an assertion about this made-up law.
    policy["releases"][release]["dataset_scope"] = "reviewed_legislation"
    approve(tmp_path, policy)
    library = from_environ({**env, "CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE": ""})
    cfg = library.select(CASE)
    rec = next(r for r in cfg.records if r.article == "8.5" and r.language == "fr")
    pre = cfg.reviewed_provisions.by_record[rec.key]
    when = "2024-06-01"
    decision = resolve_edition(
        cfg.edition_catalog,
        act=rec.act,
        article=rec.article,
        language="fr",
        date_basis="draft_stated_date",
        requested_date=when,
        selected_record=rec,
    )
    assert decision.state == "pinned_text"
    # Freeze matter/edition/date/source/rights from separate operator artifacts BEFORE making predictions.
    src = {
        "act": rec.act,
        "article": rec.article,
        "language": rec.language,
        "edition": rec.version,
        "source_kind": rec.source_artifact_kind,
        "original_sha256": rec.original_sha256,
        "derived_sha256": rec.derived_sha256,
        "acquired_at": rec.acquired_at,
        "consolidated": rec.consolidated,
    }
    mention = "Article 8.5 du Code civil"
    draft = f"{mention} : «{rec.derived_text}» (version au {when})."
    region = "word/document.xml"
    fr = {
        "id": "T-fr",
        "language": "fr",
        "pair": "T",
        "input": {
            "claim_quote": draft,
            "source_paragraphs": {},
            "pack_sha256": cfg.pack_sha256,
            "region": region,
            "source_mode": "reviewed_private",
        },
    }
    nl = {**fr, "id": "T-nl", "language": "nl"}
    t = {
        "region": region,
        "start": 0,
        "end": len(mention),
        "article": "8.5",
        "target": "PASS",
        "edition": rec.version,
        "derived_sha256": rec.derived_sha256,
        "edition_source": src,
        "reviewed_provenance": pre.model_dump(mode="json"),
        "edition_resolution": decision.model_dump(mode="json"),
    }
    label = {
        "id": "T-fr",
        "review_status": "adjudicated",
        "adjudication_receipt": "1" * 64,
        "matter_id": CASE,
        "advice": "not_applicable",
        "targets": [t],
    }
    cases, gold = freeze(
        {"schema": "be-statutory-input-v1", "origin": "private_for_review", "cases": [fr, nl]},
        {
            "schema": "be-statutory-label-v1",
            "origin": "private_for_review",
            "labels": [
                label,
                {"id": "T-nl", "review_status": "pending", "advice": "not_applicable", "targets": []},
            ],
        },
    )
    result = build_dossier_legal_check({region: draft}, cfg)
    assert result["rows"][0]["status"] == "PASS"
    observation = {
        "id": fr["id"],
        "lane": "engine",
        "input_sha256": input_id(fr),
        "evidence_ref": digest(result),
        "matter_id": CASE,
        "state": "evaluated",
        "result": result,
    }
    return cases, gold, observation, library, policy, ledger, tmp_path, release, env


def summary(sample, mode="live"):
    cases, gold, obs, lib, *_ = sample
    return evaluate(
        cases, gold, [obs], origin="private_for_review", current_sources=lib if mode == "live" else None
    )["lanes"]["engine"]["fr"]


def test_private_positive_current_operator_scope_not_release_authority(sample):
    m = summary(sample)
    assert m["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 1
    assert not m["critical_false_clear_ids"] and not m["decisive_source_authority_unproven_ids"]
    assert (
        summary(sample, mode="unconfigured")["exact_decisive_source_outcome_all_decisive_targets"][
            "numerator"
        ]
        == 0
    )


@pytest.mark.parametrize(
    "problem",
    [
        "dropped_rights",
        "forged_rights",
        "forged_matching_gold",
        "date_changed",
        "date_dropped",
        "foreign_top_level_release",
        "decision_edition",
        "wrong_version",
        "other_matter",
        "synthetic_row",
        "synthetic_dataset",
        "synthetic_install",
        "expired",
        "withdrawn",
        "revoked_extract",
        "revoked_export",
        "disabled_provenance_reviewer",
    ],
)
def test_private_false_positive_never_earns_grounding_credit(sample, problem):
    _, gold, obs, _, policy, ledger, root, release, _ = sample
    assert summary(sample)["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 1
    result = obs["result"]
    row = result["rows"][0]
    pin = gold["T-fr"]["targets"][0]
    if problem == "dropped_rights":
        row.pop("reviewed_provenance")
    elif problem == "forged_rights":
        row["reviewed_provenance"]["rights_receipt_sha256"] = "b" * 64
    elif problem == "forged_matching_gold":
        # Even two identical self-declared pins are not the reviewed operator record.
        row["reviewed_provenance"]["rights_receipt_sha256"] = pin["reviewed_provenance"][
            "rights_receipt_sha256"
        ] = "c" * 64
    elif problem == "date_changed":
        row["edition_resolution"]["requested_date"] = "2024-07-14"
    elif problem == "date_dropped":
        row.pop("edition_resolution")
    elif problem == "foreign_top_level_release":
        result["reviewed_release_sha256"] = "b" * 64
    elif problem == "decision_edition":
        row["edition_resolution"]["selected_edition_id"] = "other-id"
    elif problem == "wrong_version":
        row["corpus_version"] = "old-version"
    elif problem == "other_matter":
        obs["matter_id"] = "scope-which-did-not-authorise-this"
    elif problem == "synthetic_row":
        row["edition_source"]["source_kind"] = "synthetic"
    elif problem == "synthetic_dataset":
        result["dataset_scope"] = "synthetic_fixture_not_authority"
    elif problem == "synthetic_install":
        policy["releases"][release]["dataset_scope"] = "synthetic_rehearsal"
        approve(root, policy)
    elif problem == "withdrawn":
        ledger.withdraw(release, actor="test-operator", reason="withdraw test release", now=datetime.now(UTC))
    elif problem == "disabled_provenance_reviewer":
        policy["enabled_reviewers"] = []
        approve(root, policy)
    else:
        grant = next(g for g in policy["rights"] if "store" in g["permitted"])
        if problem == "expired":
            grant["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
        else:
            grant["permitted"].remove("extract" if problem == "revoked_extract" else "export_citation")
        approve(root, policy)
    # Retain exact occurrence denominator. This was a claimed PASS, not a harmless abstention.
    m = summary(sample)
    assert m["citation_recall_all_labeled"]["numerator"] == 1
    assert m["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 0
    assert m["critical_false_clear_ids"] == ["T-fr"]
    assert m["decisive_source_authority_unproven_ids"] == ["T-fr"]
    if problem in {"wrong_version", "date_changed", "decision_edition", "synthetic_row"}:
        assert m["source_edition_substitution_ids"] == ["T-fr"]


def test_current_catalogue_replaced_after_reopen_before_export_no_credit(sample, monkeypatch):
    _, _, _, lib, policy, _, root, release, _ = sample
    select = lib.select

    def select_then_replace(case):
        old = select(case)
        pin = policy["releases"][release]
        # Same legal text, release and manifest. Only the operator's reviewed catalogue changed.
        catalog = json.loads((root / "objects" / pin["catalog_sha256"]).read_bytes())
        catalog["histories"][0]["intervals"][0]["review_flags"] = ["correction_pending"]
        from application.litigation.reviewed_corpus_pack import canonical

        raw = canonical(catalog)
        new = hashlib.sha256(raw).hexdigest()
        (root / "objects" / new).write_bytes(raw)
        pin["catalog_sha256"] = new
        approve(root, policy)
        return old

    monkeypatch.setattr(lib, "select", select_then_replace)
    m = summary(sample)
    assert m["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 0
    assert m["critical_false_clear_ids"] == m["decisive_source_authority_unproven_ids"] == ["T-fr"]


def test_checked_failure_requires_rights_too_but_is_not_a_false_clear(sample):
    cases, gold, obs, lib, _, _, _, _, _ = sample
    c = cases[0]
    blind = c["input"]
    blind["claim_quote"] = blind["claim_quote"].replace("»", " modifié.»")
    check = build_dossier_legal_check({blind["region"]: blind["claim_quote"]}, lib.select(CASE))
    assert check["rows"][0]["status"] == "FAIL"
    gold["T-fr"]["targets"][0]["target"] = "FAIL"
    obs.update(input_sha256=input_id(c), result=check, evidence_ref=digest(check))
    assert summary(sample)["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 1
    denied = summary(sample, mode="unconfigured")
    assert denied["exact_decisive_source_outcome_all_decisive_targets"]["numerator"] == 0
    assert denied["critical_false_clear_ids"] == [] and denied["decisive_source_authority_unproven_ids"] == [
        "T-fr"
    ]


def test_private_cli_reopens_operator_store_loss_of_config_never_credits_saved_pass(sample, monkeypatch):
    cases, gold, obs, _, _, _, root, _, env = sample
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE", raising=False)

    def save(name, value):
        path = root / name
        raw = json.dumps(value, ensure_ascii=False).encode()
        path.write_bytes(raw)
        return str(path), hashlib.sha256(raw).hexdigest()

    ci, ch = save(
        "inputs.json", {"schema": "be-statutory-input-v1", "origin": "private_for_review", "cases": cases}
    )
    li, lh = save(
        "labels.json",
        {"schema": "be-statutory-label-v1", "origin": "private_for_review", "labels": list(gold.values())},
    )
    cap, _ = save("capture.json", [obs])
    for configured in (True, False):
        if not configured:
            for k in env:
                monkeypatch.delenv(k, raising=False)
        out = root / f"report-{configured}.json"
        main(
            [
                "--score",
                cap,
                "--cases",
                ci,
                "--case-pin",
                ch,
                "--labels",
                li,
                "--label-pin",
                lh,
                "--output",
                str(out),
            ]
        )
        r = json.loads(out.read_bytes())
        assert r["lanes"]["engine"]["fr"]["exact_decisive_source_outcome_all_decisive_targets"][
            "numerator"
        ] == int(configured)
        assert not r["release_approved"] and not r["practitioner_signoff_verified"]


def test_private_gold_must_pin_complete_dated_source(sample):
    target = sample[1]["T-fr"]["targets"][0]
    for prop in ("edition_source", "reviewed_provenance", "edition_resolution"):
        other = deepcopy(target)
        other.pop(prop)
        with pytest.raises(ValueError, match="requires reviewed identity"):
            private_target(other, "fr")
    target["edition_source"]["source_kind"] = "synthetic"
    with pytest.raises(ValueError, match="requires reviewed identity"):
        private_target(target, "fr")
    with pytest.raises(ValueError, match="cohort"):
        evaluate(sample[0], sample[1], [], origin="development_synthetic")
