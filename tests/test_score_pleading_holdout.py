import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts.prepare_pleading_holdout import prepare
from scripts.score_pleading_holdout import score


@pytest.fixture
def inputs(tmp_path: Path):
    path = tmp_path / "packet.zip"
    prepare(path, b"x" * 32)
    with ZipFile(path) as zip_file:
        manifest = zip_file.read("manifest.json")
        empty = zip_file.read("empty-submission.json")
    cases = json.loads(manifest)["cases"]
    digest = hashlib.sha256(manifest).hexdigest()
    baseline = b"Opaque synthetic unit-test baseline; not independent labels."
    run = json.dumps({
        "schema": "caseproof-holdout-run-v1", "packet_sha256": digest, "commit_sha": "1" * 40,
        "cases": [
            {"id": case["id"], "outputs": {"M1": "alert", "M2": "abstain", "M3": "alert",
                                           "M4": "cleared", "M5": "abstain"}}
            for case in cases
        ],
    }).encode()
    review = {
        "schema": "caseproof-holdout-adjudication-v1",
        "packet_sha256": hashlib.sha256(manifest).hexdigest(),
        "baseline_sha256": hashlib.sha256(baseline).hexdigest(),
        "run_sha256": hashlib.sha256(run).hexdigest(),
        "cases": [
            {
                "id": case["id"], "complete": True, "manual_seconds": 200, "assisted_seconds": 100,
                "targets": [
                    {"id": "T1", "expected": "issue", "observed": "alert", "output_id": "M1",
                     "exact_evidence": case["language"] == "fr"},
                    {"id": "T2", "expected": "abstain", "observed": "abstain", "output_id": "M2",
                     "exact_evidence": case["language"] == "nl"},
                    {"id": "T3", "expected": "issue", "observed": "no_output", "output_id": None,
                     "exact_evidence": False},
                    {"id": "T4", "expected": "abstain", "observed": "cleared", "output_id": "M4",
                     "exact_evidence": True},
                ],
                "unmatched_output_ids": ["M3", "M5"],
            }
            for case in cases
        ],
    }
    return path, review, empty, run, baseline


def test_separates_language_wrong_evidence_abstention_and_false_alerts(inputs):
    path, review, _, run, baseline = inputs
    result = score(path, json.dumps(review).encode(), run, baseline)
    assert result["scope"] == "synthetic_adjudicated_packet_only_not_a_release_decision"
    assert result["languages"]["fr"] == {
        "issue_found_with_exact_evidence": 4,
        "missing_or_unexplained_abstention": 4,
        "issue_missed": 4,
        "overclaim_on_abstention_target": 4,
        "case_count": 4,
        "adjudicated_targets": 16,
        "false_alerts_unmatched": 4,
        "other_unmatched_outputs": 4,
        "manual_seconds": 800,
        "assisted_seconds": 400,
    }
    assert result["languages"]["nl"]["issue_alert_wrong_evidence"] == 4
    assert result["languages"]["nl"]["correct_abstention"] == 4
    assert review["cases"][0]["id"] not in json.dumps(result)


def test_empty_form_and_cross_packet_review_do_not_produce_results(inputs):
    path, review, empty, run, baseline = inputs
    with pytest.raises(ValueError):
        score(path, empty, run, baseline)
    with pytest.raises(ValueError, match="baseline and run digests"):
        score(path, json.dumps(review).encode(), run, b"wrong baseline")
    with pytest.raises(ValueError, match="baseline and run digests"):
        score(path, json.dumps(review).encode(), run + b" ", baseline)
    review["packet_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="packet digest"):
        score(path, json.dumps(review).encode(), run, baseline)


@pytest.mark.parametrize("kind", ["omit_case", "duplicate_case", "duplicate_target", "omit_output", "bad_alert",
                                  "mixed_schema", "unreviewed", "false_evidence"])
def test_incomplete_or_inconsistent_adjudication_is_rejected(inputs, kind):
    path, review, _, run, baseline = inputs
    first = review["cases"][0]
    if kind == "omit_case":
        review["cases"].pop()
    elif kind == "duplicate_case":
        review["cases"].append(first)
    elif kind == "duplicate_target":
        first["targets"].append(first["targets"][0])
    elif kind == "omit_output":
        first["unmatched_output_ids"].pop()
    elif kind == "bad_alert":
        first["targets"][1]["observed"] = "alert"
    elif kind == "mixed_schema":
        first["reason"] = "Not part of the private score contract"
    elif kind == "unreviewed":
        first["complete"] = False
    else:
        first["targets"][2]["exact_evidence"] = True
    with pytest.raises(ValueError):
        score(path, json.dumps(review).encode(), run, baseline)


def test_detects_changed_original_despite_unchanged_manifest(inputs, tmp_path):
    path, review, _, run, baseline = inputs
    modified = tmp_path / "modified.zip"
    with ZipFile(path) as original, ZipFile(modified, "w") as new:
        for name in original.namelist():
            new.writestr(name, b"wrong bytes" if name.endswith("/conclusions.docx") else original.read(name))
    with pytest.raises(ValueError, match="packet content"):
        score(modified, json.dumps(review).encode(), run, baseline)


def test_cli_writes_new_summary_but_never_overwrites(inputs, tmp_path, monkeypatch):
    from scripts.score_pleading_holdout import main

    packet, review, _, run, baseline = inputs
    evidence = tmp_path / "baseline.json"
    frozen = tmp_path / "run.json"
    adjudication = tmp_path / "adjudication.json"
    out = tmp_path / "summary.json"
    evidence.write_bytes(baseline)
    frozen.write_bytes(run)
    adjudication.write_bytes(json.dumps(review).encode())
    monkeypatch.setattr("sys.argv", [
        "score_pleading_holdout", "--packet", str(packet), "--run", str(frozen), "--baseline",
        str(evidence), "--adjudication", str(adjudication), "--out", str(out),
    ])
    main()
    original = out.read_bytes()
    assert json.loads(original)["commit_sha"] == "1" * 40
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert out.read_bytes() == original
