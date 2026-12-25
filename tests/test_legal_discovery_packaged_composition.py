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
