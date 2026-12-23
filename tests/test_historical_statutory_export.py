"""An existing signed file is not a request to certify today's law. Synthetic artifacts only."""

import io
import json
from copy import deepcopy
from uuid import uuid4

import pytest
from docx import Document

from application.litigation.corpus_release import ReleaseLedger, bind_reviewed_manifest
from application.litigation.dossier_legal_check import build_dossier_legal_check
from application.litigation.dossier_legal_findings import reviewable_legal_findings
from application.litigation.reviewed_corpus_pack import canonical, digest
from apps.api.signed_live_composition import legal_corpus_provider
from infrastructure.legal_sources.reviewed_access import from_environ
from tests import test_f6_reviewed_exports as mounted
from tests import test_reviewed_publication_workflow as fixture
from tests.test_f6_reviewed_exports import SNAPSHOT, base, client, header

CASE = fixture.CASE


def start(root, lang, monkeypatch):
    # The fixture account and issuer must select the very same matter as the signed HTTP router.
    monkeypatch.setattr(mounted, "CASE", CASE)
    env, policy, ledger, _, _, _ = fixture.install(root, lang, dated=True)
    release = json.loads(env["CASEPROOF_REVIEWED_LAW_MATTER_PINS"])[CASE]
    config = legal_corpus_provider(env)(CASE)
    text = (
        "Article 8.5 du Code civil version au 2024-06-01"
        if lang == "fr"
        else "Artikel 8.5 BW versie van kracht op 01/06/2024"
    )
    regions = {"word/document.xml": text}
    check = build_dossier_legal_check(regions, config)
    row = check["rows"][0]
    assert row["edition_resolution"]["state"] == "pinned_text"  # Automatic, not some earlier manual choice.
    api, store = client()
    store.reviewed_law_library = from_environ(env)
    store.report.update(legal_check=check, findings=reviewable_legal_findings(check, regions))
    store.decisions[0]["reference_id"] = row["reference_id"]
    assert not store.report.get("legal_edition_bindings")
    command = {"release_id": str(uuid4()), "snapshot_hash": SNAPSHOT}
    response = api.post(base(), headers=header(), json=command)
    assert response.status_code == 200, response.text
    return env, policy, ledger, release, api, store, command, response.json()


def downloaded(api, command, prior):
    path = base() + "/" + command["release_id"]
    assert api.get(path, headers=header()).json() == prior
    assert api.post(base(), headers=header(), json=command).json() == prior
    content = api.get(path + "/artifacts/docx", headers=header())
    assert content.status_code == 200
    assert digest(content.content) == prior["manifest"]["artifacts"]["docx"]["sha256"]
    assert Document(io.BytesIO(content.content)).paragraphs
    return content.content


@pytest.mark.parametrize("lang", ["fr", "nl"])
def test_corrected_catalogue_fences_new_signing_but_not_historical_download(tmp_path, lang, monkeypatch):
    env, policy, _, old, api, store, cmd, issued = start(tmp_path, lang, monkeypatch)
    before = downloaded(api, cmd, issued)
    pin = policy["releases"][old]
    prev = pin["catalog_sha256"]
    # Independently signed operator correction: same release, SAME manifest and article bytes.
    held = json.loads((tmp_path / "objects" / prev).read_bytes())
    held["histories"][0]["intervals"][0]["review_flags"] = ["correction_pending"]
    corrected = canonical(held)
    now = digest(corrected)
    (tmp_path / "objects" / now).write_bytes(corrected)
    pin["catalog_sha256"] = now
    fixture.approve(tmp_path, policy)
    env["CASEPROOF_EDITION_CATALOG_PINS"] = json.dumps({CASE: now})
    store.reviewed_law_library = from_environ(env)
    current = legal_corpus_provider(env)(CASE)
    assert current.edition_catalog.sha256 == now and current.edition_catalog.sha256 != prev
    assert (
        current.reviewed_manifest_sha256
        == issued["manifest"]["statutory_evidence"]["reviewed_manifest_sha256"]
    )
    assert api.post(base(), headers=header(), json={**cmd, "release_id": str(uuid4())}).status_code == 404
    for path in (base() + "/preview", base().rsplit("/", 1)[0] + "/export"):
        res = api.get(path, headers=header(), params={"snapshot_hash": SNAPSHOT})
        assert res.status_code == 404, res.text
    assert downloaded(api, cmd, issued) == before
    assert set(store.saved) == {cmd["release_id"]}


@pytest.mark.parametrize("revocation", ["source_right", "release_withdrawn", "matter_removed"])
def test_repin_does_not_destroy_old_signed_file_or_bypass_revocation(tmp_path, monkeypatch, revocation):
    env, policy, ledger, old, api, store, cmd, issued = start(tmp_path, "fr", monkeypatch)
    before = downloaded(api, cmd, issued)
    old_pin = policy["releases"][old]
    old_manifest = json.loads((tmp_path / "objects" / old_pin["manifest_sha256"]).read_bytes())
    updated = canonical({**old_manifest, "parser_build": "reviewed-parser-v2"})
    new_manifest = digest(updated)
    (tmp_path / "objects" / new_manifest).write_bytes(updated)
    candidate = bind_reviewed_manifest(
        manifest_bytes=updated,
        trusted_manifest_sha256=new_manifest,
        pack_sha256=old_pin["serialized_pack_sha256"],
        parser_build="reviewed-parser-v2",
        acquired_by="test-acquirer",
        rights_versions={
            s.resource_id: s.rights_version for s in ledger.require_published(old, now=fixture.NOW).sources
        },
        registry_contains=lambda key: key in {r["resource_id"] for r in old_manifest["provisions"]},
    )
    current = ReleaseLedger(
        tmp_path / "releases.sqlite3",
        authorize=lambda who, op: (
            (who, op)
            in {("test-acquirer", "acquire"), ("test-reviewer", "review"), ("test-publisher", "publish")}
        ),
        verify_reviewed_candidate=lambda c, basis, n: c == candidate and basis == old_pin["review_basis"],
    )
    new = current.stage(candidate, now=fixture.NOW)
    current.review(
        new,
        review_version=1,
        reviewer="test-reviewer",
        approved=True,
        basis=old_pin["review_basis"],
        expires=fixture.LATER,
        now=fixture.NOW,
    )
    current.publish(
        new,
        expected=current.pointer(),
        publisher="test-publisher",
        reason="reviewed second release",
        now=fixture.NOW,
    )
    policy["releases"][new] = dict(old_pin, manifest_sha256=new_manifest)
    fixture.approve(tmp_path, policy)
    env["CASEPROOF_REVIEWED_LAW_MATTER_PINS"] = json.dumps({CASE: new})
    store.reviewed_law_library = from_environ(env)
    assert legal_corpus_provider(env)(CASE).reviewed_manifest_sha256 == new_manifest
    assert downloaded(api, cmd, issued) == before
    assert api.post(base(), headers=header(), json={**cmd, "release_id": str(uuid4())}).status_code == 404
    if revocation == "source_right":
        removed = deepcopy(policy)
        removed["rights"][1]["permitted"] = ["store", "extract"]
        fixture.approve(tmp_path, removed)
    elif revocation == "release_withdrawn":
        ledger.withdraw(old, actor="test-operator", reason="withdrawn reviewed release", now=fixture.NOW)
    else:
        env["CASEPROOF_REVIEWED_LAW_MATTER_PINS"] = json.dumps({"other-case": new})
        store.reviewed_law_library = from_environ(env)
    path = base() + "/" + cmd["release_id"]
    for endpoint in (path, path + "/artifacts/docx", base()):
        assert api.get(endpoint, headers=header()).status_code == 404
    assert api.post(base(), headers=header(), json=cmd).status_code == 404
    assert set(store.saved) == {cmd["release_id"]}
