"""Mount real protected route composition without network, browser or accepted legal editions."""
from __future__ import annotations

import pytest

from apps.api.dossier_journey import create_dossier_router
from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.packaged_entry import create_packaged_app
from tests.test_legal_discovery_coverage_stage1 import _index
from tests.test_packaged_deployment import _valid_env

_PATH = "/v2/matters/{case_id}/briefs/{brief_id}/dossier/snapshots/{snapshot_hash}/legal-discovery"


def _packaged_env(tmp_path, monkeypatch):
    env = _valid_env(tmp_path)
    for k in ("CASEPROOF_SUPABASE_PROFILE", "CASEPROOF_SUPABASE_PROJECT_REF", "CASEPROOF_ORIGINALS_BUCKET"):
        monkeypatch.setenv(k, env[k])
    return env


def test_default_packaged_discovery_absent_and_partial_env_refused(tmp_path, monkeypatch):
    env = _packaged_env(tmp_path, monkeypatch)
    assert _PATH not in create_packaged_app(env).openapi()["paths"]
    with pytest.raises(ValueError, match="incomplete discovery"):
        create_packaged_app(env | {"CASEPROOF_LEGAL_DISCOVERY_HISTORY_PATH": "/unconfigured.sqlite"})


def test_packaged_factory_mounts_research_only_with_paired_ports(tmp_path, monkeypatch):
    env = _packaged_env(tmp_path, monkeypatch)
    index = _index(tmp_path / "synthetic-catalog.sqlite")

    class History:
        def lookup(self, *args, **kwargs):
            raise AssertionError("mounting a route must not query history")

    # Substitute only the operator's protected artifact loader. The factory,
    # real signed store, real rights gate and router binding are unmodified.
    def local_artifacts(received):
        assert received == env
        return dict(legal_discovery_catalog=index, legal_discovery_catalog_may_display=lambda _: False,
                    legal_discovery_history=History(), legal_discovery_history_may_display=lambda *_: False)

    monkeypatch.setattr("apps.api.packaged_entry.legal_discovery_research_ports", local_artifacts)
    paths = create_packaged_app(env).openapi()["paths"]
    assert set(paths[_PATH]) == {"get", "post"}
    assert not any(path == "/dev" or path.startswith("/dev/") for path in paths)


@pytest.mark.parametrize("key,gate", [(None, None), ("sb_publishable_testing123", None), (None, object())])
def test_unsafely_unsigned_composition_refused(tmp_path, key, gate):
    with pytest.raises(ValueError, match="signed storage and rights"):
        create_litigation_development_app(
            legal_discovery_catalog=_index(tmp_path / "catalog.sqlite"),
            legal_discovery_catalog_may_display=lambda _: True, publishable_key=key, rights_gate=gate,
        )


@pytest.mark.parametrize("injection", [
    {"legal_discovery_history": object()},
    {"legal_discovery_history_may_display": lambda *_: True},
    {"legal_discovery_history": object(), "legal_discovery_history_may_display": lambda *_: True},
])
def test_router_cannot_silently_drop_unpaired_history_configuration(injection):
    with pytest.raises(ValueError, match="requires a catalog and both display policies"):
        create_dossier_router(None, **injection)


def test_real_catalog_and_policy_loader_mount_catalog_mode_in_packaged_factory(tmp_path, monkeypatch):
    """No patched loader/factory. A local metadata-only fixture, not a released corpus."""
    import hashlib
    import json
    from datetime import UTC, datetime, timedelta

    from application.litigation.legal_discovery_catalog import CatalogEntry, build_catalog
    from tests.test_legal_discovery_research_config import _record

    env = _packaged_env(tmp_path, monkeypatch)
    catalog = tmp_path / "discovery-catalog.sqlite"
    record = _record()
    build_catalog(catalog, [CatalogEntry(record, ("60",))])
    catalog_sha = hashlib.sha256(catalog.read_bytes()).hexdigest()
    policy = tmp_path / "display-policy.json"
    policy.write_bytes(json.dumps({
        "schema": "caseproof-discovery-display-policy-v1", "scope": "reviewed_metadata_display_only",
        "catalog_sha256": catalog_sha, "history_sha256": None, "mapping_sha256": None,
        "expires_on": (datetime.now(UTC).date() + timedelta(days=1)).isoformat(),
        "records": [dict(numac=record.numac, language=record.language, blob_sha256=record.blob_sha256,
                         review_id="test-only-display")], "history_mappings": [],
    }).encode())
    env.update(CASEPROOF_LEGAL_DISCOVERY_CATALOG_PATH=str(catalog),
               CASEPROOF_LEGAL_DISCOVERY_CATALOG_SHA256=catalog_sha,
               CASEPROOF_LEGAL_DISCOVERY_DISPLAY_POLICY_PATH=str(policy),
               CASEPROOF_LEGAL_DISCOVERY_DISPLAY_POLICY_SHA256=hashlib.sha256(policy.read_bytes()).hexdigest())
    assert set(create_packaged_app(env).openapi()["paths"][_PATH]) == {"get", "post"}


def test_real_packaged_locator_composition_denies_unsigned_http_without_network(tmp_path, monkeypatch):
    from datetime import date
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    from tests.test_legal_discovery_locator_config import _environment
    from tests.test_packaged_deployment import PROXY_SECRET

    research, _ = _environment(tmp_path)
    env = _packaged_env(tmp_path, monkeypatch) | research
    monkeypatch.setattr("apps.api.legal_discovery_research_config._today", lambda: date(2026, 12, 25))
    # No replacement factory/port: mount the real packaged app and access a
    # protected route without a bearer. No dossier or source lookup may occur.
    with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
        app = create_packaged_app(env)
        assert set(app.openapi()["paths"][_PATH]) == {"get", "post"}
        client = TestClient(app, client=("172.29.10.3", 45678), base_url="https://testserver")
        path = _PATH.format(case_id="test-case", brief_id="test-brief", snapshot_hash="a" * 64)
        res = client.get(path, headers={"X-CaseProof-Proxy-Secret": PROXY_SECRET, "X-Forwarded-Proto": "https"})
        assert res.status_code == 401, res.text
        assert "ejustice.just.fgov.be" not in res.text


@pytest.mark.parametrize("injection", [
    {"legal_discovery_locators": object()},
    {"legal_discovery_locator_may_display": lambda *_: True},
    {"legal_discovery_locators": object(), "legal_discovery_locator_may_display": lambda *_: True},
])
def test_locator_injection_requires_signed_app_catalog_and_policy(injection):
    with pytest.raises(ValueError, match="requires signed storage and rights"):
        create_litigation_development_app(**injection)
    with pytest.raises(ValueError, match="Research locators require a catalog and both display policies"):
        create_dossier_router(None, **injection)


def test_packaged_post_returns_scoped_locator_then_hides_revoked_metadata(tmp_path, monkeypatch):
    """Replace only remote Supabase reads; never create a live credential or grant."""
    import hashlib
    import json
    from datetime import date
    from pathlib import Path
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    from application.data_rights import RightsPolicy
    from apps.api.data_rights_signed import SignedRightsPolicyReader
    from apps.api.dossier_journey import DossierStore
    from apps.api.litigation_live_journey import JourneyClient
    from apps.api.signed_supabase_source_library import SignedSourceLibrary
    from tests.test_legal_discovery_coverage_stage1 import _docx, _report
    from tests.test_legal_discovery_locator_config import _environment
    from tests.test_packaged_deployment import PROXY_SECRET

    research, r = _environment(tmp_path)
    env = _packaged_env(tmp_path, monkeypatch) | research
    monkeypatch.setattr("apps.api.legal_discovery_research_config._today", lambda: date(2026, 12, 25))
    raw = _docx("Voor de toepassing van artikel 344, §1 WIB’92.")
    report = _report(raw)
    report.pop("snapshot_hash")
    case, brief = report["case_id"], report["brief_id"]
    doc, who = "test-draft-document", "test-reviewed-bearer"
    sources = [{"role": "draft", "version_id": brief, "document_id": doc, "sha256": hashlib.sha256(raw).hexdigest(),
                "byte_length": len(raw)}]
    report["sources"] = sources
    signer = DossierStore(env["CASEPROOF_SUPABASE_PUBLISHABLE_KEY"], hmac_secret=env["CASEPROOF_RECEIPT_HMAC_SECRET"])
    report["server_receipt"] = signer.receipt(report)
    wire = json.dumps(report)
    snapshot = hashlib.sha256(wire.encode()).hexdigest()
    permitted = True

    def rpc(_self, bearer, case_id, action, data):
        assert (bearer, case_id, action, data) == (who, case, "read", {"snapshot_hash": snapshot})
        return {"serialized": wire}

    def manifest(_self, bearer, case_id):
        assert (bearer, case_id) == (who, case)
        return {"sources": sources}

    def policy(_self, *, bearer, case_id, document_id, version_id):
        assert (bearer, case_id, document_id, version_id) == (who, case, doc, brief)
        return RightsPolicy(1, "test-reviewed-process-only", {"process": permitted})

    def read(_self, *, bearer, case_id, document_id, version_id):
        assert permitted and (bearer, case_id, document_id, version_id) == (who, case, doc, brief)
        return raw

    monkeypatch.setattr(DossierStore, "rpc", rpc)
    monkeypatch.setattr(JourneyClient, "bundle_manifest", manifest)
    monkeypatch.setattr(SignedRightsPolicyReader, "read", policy)
    monkeypatch.setattr(SignedSourceLibrary, "read", read)
    with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
        app = create_packaged_app(env)
        client = TestClient(app, client=("172.29.10.3", 45678), base_url="https://testserver")
        path = _PATH.format(case_id=case, brief_id=brief, snapshot_hash=snapshot)
        headers = {"X-CaseProof-Proxy-Secret": PROXY_SECRET, "X-Forwarded-Proto": "https", "Authorization": "Bearer " + who}
        get = client.get(path, headers=headers)
        assert get.status_code == 200, get.text
        [anchor] = get.json()["locations"]
        request = {k: anchor[k] for k in ("region", "start", "end", "article")}
        allowed = client.post(path, headers=headers, json=request)
        assert allowed.status_code == 200, allowed.text
        body = allowed.json()
        assert body["status"] == "NOT_FOUND" and body["verified"] is False
        assert body["research_handoff"] == r.projection()
        Path(research["CASEPROOF_LEGAL_DISCOVERY_LOCATOR_POLICY_PATH"]).unlink()
        denied = client.post(path, headers=headers, json=request)
        assert denied.status_code == 200 and "research_handoff" not in denied.json()
        assert r.links[0].url not in denied.text and denied.json()["status"] == "NOT_FOUND"
        permitted = False
        revoked = client.post(path, headers=headers, json=request)
        assert revoked.status_code == 404 and r.links[0].url not in revoked.text
