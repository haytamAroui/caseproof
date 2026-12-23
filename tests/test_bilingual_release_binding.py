"""Exercise the actual reviewed candidate -> release boundary, with synthetic-only fixtures."""

import json
from hashlib import sha256

import pytest

from application.litigation.corpus_release import Candidate, ReleaseRefused, bind_reviewed_manifest, observe
from application.litigation.reviewed_corpus_pack import canonical, digest
from tests.test_reviewed_corpus_pack import build, setup_case


def bind(raw, pack, installed, rights):
    return bind_reviewed_manifest(
        manifest_bytes=raw,
        trusted_manifest_sha256=digest(raw),
        pack_sha256=digest(pack),
        parser_build="test",
        acquired_by="fixture operator",
        rights_versions=rights,
        registry_contains=installed.__contains__,
    )


def test_shared_provision_id_is_not_duplicate_and_pending_language_never_adds_source():
    bundles, plan, objects = setup_case()
    raw = build(bundles, plan, objects)
    registered = {c["resource_id"] for c in plan["components"]}
    rights = dict.fromkeys(registered, 1)
    bilingual = bind(raw.manifest_bytes, raw.pack_bytes, registered, rights)
    coverage = {tuple(json.loads(x)) for x in bilingual.coverage}
    nl = plan["components"][1]
    fr = plan["components"][0]
    shared = fr["provisions"][0]["provision_id"]
    assert {(fr["resource_id"], shared, "loaded"), (nl["resource_id"], shared, "loaded")} <= coverage
    assert len(bilingual.sources) == 3
    assert bilingual.digest == Candidate.from_payload(bilingual.payload()).digest

    nl["provisions"][0] = {
        "article": "8.5",
        "provision_id": shared,
        "state": "pending_review",
        "reason": "not_obtained",
    }
    for k in ("original_sha256", "rights_receipt_sha256", "acquisition_receipt_sha256", "source_uri"):
        nl[k] = None
    del bundles[1]
    del rights[nl["resource_id"]]
    pending = build(bundles, plan, objects)
    next_release = bind(pending.manifest_bytes, pending.pack_bytes, registered, rights)
    assert (nl["resource_id"], shared, "pending_review") in {
        tuple(json.loads(x)) for x in next_release.coverage
    }
    assert nl["resource_id"] not in {s.resource_id for s in next_release.sources}
    assert observe(bilingual, next_release)[nl["resource_id"]] == ("source_removed",)
    assert observe(bilingual, next_release)["$coverage"] == ("coverage_changed",)
    assert bilingual.digest != next_release.digest
    # Existing immutable candidates still reopen verbatim; don't rewrite historical coverage.
    old_payload = {**bilingual.payload(), "coverage": ["8.5/fr"]}
    old_bytes = json.dumps(old_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    assert Candidate.from_payload(old_payload).digest == sha256(old_bytes).hexdigest()


@pytest.mark.parametrize("bad", ["duplicate", "missing_scope", "item_count", "pack", "invented_source"])
def test_scoped_shape_is_checked_before_release(bad):
    bundles, plan, objects = setup_case()
    if bad == "invented_source":
        nl = plan["components"][1]
        nl["provisions"][0] = {
            "article": "8.5",
            "provision_id": nl["provisions"][0]["provision_id"],
            "state": "pending_review",
            "reason": "absent",
        }
        for k in ("original_sha256", "rights_receipt_sha256", "acquisition_receipt_sha256", "source_uri"):
            nl[k] = None
        del bundles[1]
    raw = build(bundles, plan, objects)
    m = json.loads(raw.manifest_bytes)
    if bad == "duplicate":
        m["provisions"].append(m["provisions"][0])
    elif bad == "missing_scope":
        m["coverage"].pop()
    elif bad == "item_count":
        m["coverage"][0]["loaded"] += 1
    elif bad == "pack":
        m["serialized_pack_sha256"] = "b" * 64
    else:
        next(c for c in m["components"] if c["original_sha256"] is None)["original_sha256"] = "b" * 64
    registered = {c["resource_id"] for c in plan["components"]}
    with pytest.raises(ReleaseRefused):
        bind(canonical(m), raw.pack_bytes, registered, dict.fromkeys(registered, 1))
