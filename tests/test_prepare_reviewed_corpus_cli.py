"""Exercise the candidate CLI with invented FR/NL evidence, never actual publisher rights."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pytest

from application.litigation.legal_source_registry import DEFAULT_REGISTRY, SourceRegistry
from application.litigation.reviewed_corpus_pack import canonical, digest
from infrastructure.legal_sources.justel import acquire
from tests.test_reviewed_corpus_pack import setup_case

ROOT = Path(__file__).resolve().parents[1]


def _run(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "scripts.prepare_reviewed_corpus", *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
    )


@pytest.fixture
def candidate_inputs(tmp_path: Path):
    bundles, plan, objects = setup_case([
        ("book-8", "fr", "8.5", "Fiction: le triangle est bleu."),
        ("book-8", "nl", "8.5", "Fictie: de driehoek is blauw."),
    ])
    built_in = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    resources = []
    for bundle in bundles:
        resource_id = f"be.civil.book8.{bundle.language}.justel"
        source = next(r for r in built_in["resources"] if r["resource_id"] == resource_id)
        source.update(
            allowed_operations=["store", "extract"],
            rights_evidence="invented fixture permission for offline CLI regression",
            reviewed_on="2000-01-01",
            expires_on="2099-12-31",
        )
        resources.append(source)
    registry = {"schema": built_in["schema"], "resources": resources}
    resolved = SourceRegistry.from_json(canonical(registry).decode())
    spec = {"bundles": []}

    def save(value):
        data = canonical(value)
        sha = digest(data)
        objects[sha] = data
        return sha

    for bundle, component in zip(bundles, plan["components"], strict=True):
        lang = bundle.language
        source = resolved.require(f"be.civil.book8.{lang}.justel")
        title, number, toc = (
            ("Titre", "Num\u00e9ro", "Table des mati\u00e8res") if lang == "fr"
            else ("Titel", "Nummer", "Inhoudstafel")
        )
        raw = (
            f'<html lang="{lang}"><head><title>Synthetic fixture</title></head><body>'
            f"<h2>{title}</h2><div>{source.title}</div><p>{number}: {source.document_id}</p>"
            f"<p>{toc}</p><main><p>{bundle.original_bytes.decode()}</p></main></body></html>"
        ).encode()
        original = tmp_path / f"invented-{lang}.html"
        original.write_bytes(raw)
        receipt = acquire(
            resolved, source.resource_id, tmp_path / "quarantine", local_file=original,
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
        assert receipt.status == "identity_matched_pending_review" and not receipt.eligible_for_publication
        binding = dict(resource_id=source.resource_id, source_uri=source.url, original_sha256=digest(raw))
        component.update(binding)
        for field in ("inventory_sha256", "acquisition_receipt_sha256", "rights_receipt_sha256"):
            record = json.loads(objects[component[field]])
            record["resource_id"] = source.resource_id
            if field != "inventory_sha256":
                record.update(binding)
            if field == "acquisition_receipt_sha256":
                record["capture_receipt_sha256"] = save(asdict(receipt))
            component[field] = save(record)
        provision = component["provisions"][0]
        span = json.loads(objects[provision["review_receipt_sha256"]])
        span.update(binding)
        provision["review_receipt_sha256"] = save(span)
        spec["bundles"].append({
            "act": bundle.act,
            "book": bundle.book,
            "language": lang,
            "version": bundle.version,
            "source_uri": source.url,
            "eli_uri": source.url,
            "original_file": original.name,
            "acquired_at": receipt.acquired_at,
            "consolidated": True,
            "source_artifact_kind": "official_static_html",
        })
    spec_path, plan_path = tmp_path / "bundles.json", tmp_path / "plan.json"
    spec_path.write_bytes(canonical(spec))
    plan_data = canonical(plan)
    plan_path.write_bytes(plan_data)
    obj_dir = tmp_path / "objects"
    obj_dir.mkdir()
    for sha, payload in objects.items():
        (obj_dir / sha).write_bytes(payload)
    out = tmp_path / "candidate"
    argv = [
        "prepare", "--spec", spec_path, "--plan", plan_path,
        "--expected-plan-sha256", digest(plan_data), "--objects", obj_dir, "--out", out,
    ]
    return registry, out, argv


def test_prepare_and_verify_pinned_bilingual_registry(tmp_path: Path, candidate_inputs) -> None:
    registry, out, argv = candidate_inputs
    path = tmp_path / "operator-registry.json"
    raw = canonical(registry)
    path.write_bytes(raw)
    pin = digest(raw)
    result = _run(*argv, "--registry", path, "--expected-registry-sha256", pin)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["state"] == "unpublished_candidate" and receipt["published"] is False
    assert receipt["registry_sha256"] == pin
    manifest = json.loads((out / "manifest.json").read_bytes())
    assert digest((out / "manifest.json").read_bytes()) == receipt["manifest_sha256"]
    assert {row["language"] for row in manifest["provisions"]} == {"fr", "nl"}
    assert manifest["state"] == "unpublished_candidate"
    verify = _run("verify", "--candidate", out, "--trusted-manifest-sha256", receipt["manifest_sha256"])
    assert verify.returncode == 0, verify.stderr
    assert json.loads(verify.stdout)["published"] is False


@pytest.mark.parametrize(("mode", "message"), [
    ("default", "registry scope or operations not authorized"),
    ("unpaired_path", "registry and independent registry pin must be supplied together"),
    ("unpaired_hash", "registry and independent registry pin must be supplied together"),
    ("invalid_hash", "invalid registry pin"),
    ("old_pin", "registry pin mismatch"),
    ("invalid_json", "invalid operator registry"),
    ("oversized", "invalid bounded file"),
    ("expired", "registry scope or operations not authorized"),
    ("revoked", "registry scope or operations not authorized"),
    ("wrong_language_rights", "registry scope or operations not authorized"),
])
def test_prepare_denies_invalid_or_unapproved_registry(
    tmp_path: Path, candidate_inputs, mode: str, message: str,
) -> None:
    registry, out, argv = candidate_inputs
    raw = canonical(registry)
    pin = digest(raw)
    path = tmp_path / "operator-registry.json"
    if mode == "old_pin":
        raw += b"\n"
    elif mode == "invalid_json":
        raw = b"not json"
        pin = digest(raw)
    elif mode == "oversized":
        raw = b" " * 512_001
        pin = digest(raw)
    elif mode in {"expired", "revoked", "wrong_language_rights"}:
        if mode == "expired":
            registry["resources"][0]["expires_on"] = "2000-01-02"
        elif mode == "revoked":
            registry["resources"][0]["allowed_operations"] = []
            registry["resources"][0]["denied_operations"] = ["store", "extract"]
        else:
            registry["resources"][1]["allowed_operations"] = []
            registry["resources"][1]["denied_operations"] = ["store", "extract"]
        raw = canonical(registry)
        pin = digest(raw)
    path.write_bytes(raw)
    extra = []
    if mode not in {"default", "unpaired_hash"}:
        extra.extend(("--registry", path))
    if mode not in {"default", "unpaired_path"}:
        extra.extend(("--expected-registry-sha256", "NOT-A-SHA" if mode == "invalid_hash" else pin))
    result = _run(*argv, *extra)
    assert result.returncode != 0
    assert message in result.stderr
    assert not out.exists()


def test_prepare_refuses_symlinked_registry(tmp_path: Path, candidate_inputs) -> None:
    registry, out, argv = candidate_inputs
    raw = canonical(registry)
    target = tmp_path / "operator-registry.json"
    target.write_bytes(raw)
    alias = tmp_path / "redirected-registry.json"
    try:
        alias.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("host does not permit creating file symlinks")
    result = _run(*argv, "--registry", alias, "--expected-registry-sha256", digest(raw))
    assert result.returncode != 0
    assert "registry path must not use symlinks" in result.stderr
    assert not out.exists()
