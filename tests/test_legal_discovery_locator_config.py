"""No database, network, lawyer signoff, or genuine grants. All operator files here are temporary."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

from application.litigation.legal_discovery_catalog import CatalogEntry, build_catalog
from application.litigation.legal_discovery_locators import (
    ResearchLocatorLink,
    ResearchLocatorRecord,
    ResearchScope,
    ResearchSelector,
)
from apps.api.legal_discovery_research_config import legal_discovery_research_ports
from tests.test_legal_discovery_research_config import _record

_PREFIX = "CASEPROOF_LEGAL_DISCOVERY_"
_KEYS = ("RESEARCH_LOCATORS_PATH", "RESEARCH_LOCATORS_SHA256", "LOCATOR_POLICY_PATH", "LOCATOR_POLICY_SHA256")


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return _digest(path)


def _environment(tmp_path):
    catalog, display = tmp_path / "catalog.sqlite", tmp_path / "catalog-policy.json"
    manifest, grant = tmp_path / "locator.json", tmp_path / "grant.json"
    doc = _record()
    build_catalog(catalog, [CatalogEntry(doc, ("60",))])
    csha = _digest(catalog)
    ds = _write(display, {
        "schema": "caseproof-discovery-display-policy-v1", "scope": "reviewed_metadata_display_only",
        "catalog_sha256": csha, "history_sha256": None, "mapping_sha256": None,
        "expires_on": "2027-01-01", "history_mappings": [],
        "records": [dict(numac=doc.numac, language=doc.language, blob_sha256=doc.blob_sha256,
                         review_id="test-only-catalog")],
    })
    # A real draft alias/target permits packaged routing; the publication link,
    # scope and grants are synthetic. No official source is read or claimed.
    link = ResearchLocatorLink("amending_publication", "https://www.ejustice.just.fgov.be/mopdf/2000/01/01_1.pdf#page=1")
    record = ResearchLocatorRecord(
        ResearchSelector(None, "1992041050", "nl", "344", 1, "act", "1992-04-10"),
        "1992041050", None, "document_not_indexed", "amending_publication", (link,),
        ResearchScope(None, None, None, None, None, "2000000001", "2", "3"),
    )
    ms = _write(manifest, {"schema": "caseproof-research-locators-v1", "catalog_sha256": csha, "records": [asdict(record)]})
    auth = {
        "schema": "caseproof-discovery-locator-display-policy-v1", "scope": "reviewed_locator_links_only",
        "catalog_sha256": csha, "locator_sha256": ms, "valid_from": "2026-12-01", "expires_on": "2027-01-01",
        "grants": [{"record_sha256": record.digest, "role": link.role, "url": link.url,
                    "review_id": "test-only-explicit-link-grant"}],
    }
    gs = _write(grant, auth)
    env = {_PREFIX + k: str(v) for k, v in dict(
        CATALOG_PATH=catalog, CATALOG_SHA256=csha, DISPLAY_POLICY_PATH=display, DISPLAY_POLICY_SHA256=ds,
        RESEARCH_LOCATORS_PATH=manifest, RESEARCH_LOCATORS_SHA256=ms, LOCATOR_POLICY_PATH=grant, LOCATOR_POLICY_SHA256=gs,
    ).items()}
    return env, record


@pytest.fixture(autouse=True)
def freeze_operator_clock(monkeypatch):
    monkeypatch.setattr("apps.api.legal_discovery_research_config._today", lambda: date(2026, 12, 25))


def test_absent_and_partial_locators_do_not_install_permissions(tmp_path):
    env, _ = _environment(tmp_path)
    assert legal_discovery_research_ports({}) == {}
    catalog_env = {k: v for k, v in env.items() if not any(k == _PREFIX + item for item in _KEYS)}
    assert set(legal_discovery_research_ports(catalog_env)) == {"legal_discovery_catalog", "legal_discovery_catalog_may_display"}
    for key in _KEYS:
        with pytest.raises(ValueError):
            legal_discovery_research_ports({k: v for k, v in env.items() if k != _PREFIX + key})
    with pytest.raises(ValueError):
        legal_discovery_research_ports({k: v for k, v in env.items() if k != _PREFIX + "DISPLAY_POLICY_SHA256"})


def test_pinned_ports_require_per_link_auth_and_check_revocation_at_display(tmp_path):
    env, r = _environment(tmp_path)
    with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
        ports = legal_discovery_research_ports(env)
        show = ports["legal_discovery_locator_may_display"]
        assert ports["legal_discovery_locators"].records == (r,)
        assert show(r, r.links[0])
        assert not show(replace(r, selector=replace(r.selector, article="98")), r.links[0])
        assert not show(r, replace(r.links[0], url=r.links[0].url.replace("page=1", "page=2")))
        with patch("apps.api.legal_discovery_research_config._today", return_value=date(2027, 1, 2)):
            assert not show(r, r.links[0])
        grant = Path(env[_PREFIX + "LOCATOR_POLICY_PATH"])
        before = grant.read_bytes()
        grant.unlink()
        assert not show(r, r.links[0])
        grant.write_bytes(before)
        assert not show(r, r.links[0])


@pytest.mark.parametrize("key", ["RESEARCH_LOCATORS_PATH", "DISPLAY_POLICY_PATH"])
def test_deleting_either_reviewed_input_immediately_denies_existing_callback(tmp_path, key):
    env, r = _environment(tmp_path)
    show = legal_discovery_research_ports(env)["legal_discovery_locator_may_display"]
    assert show(r, r.links[0])
    Path(env[_PREFIX + key]).unlink()
    assert not show(r, r.links[0])


@pytest.mark.parametrize("key", ["CATALOG_SHA256", "RESEARCH_LOCATORS_SHA256", "DISPLAY_POLICY_SHA256", "LOCATOR_POLICY_SHA256"])
def test_stale_digest_is_not_a_permission(tmp_path, key):
    env, _ = _environment(tmp_path)
    env[_PREFIX + key] = "0" * 64
    with pytest.raises(ValueError):
        legal_discovery_research_ports(env)


@pytest.mark.parametrize("invalid", [
    {"scope": "local_acceptance_only"}, {"verified": True}, {"valid_from": "2026-12-26"},
    {"expires_on": "2026-12-24"}, {"expires_on": "2036-12-01"}, {"catalog_sha256": "1" * 64},
    {"locator_sha256": "2" * 64}, {"grants": [{"role": "*"}]},
])
def test_even_a_pinned_malformed_or_wrong_scope_policy_is_not_authority(tmp_path, invalid):
    env, _ = _environment(tmp_path)
    grant = Path(env[_PREFIX + "LOCATOR_POLICY_PATH"])
    env[_PREFIX + "LOCATOR_POLICY_SHA256"] = _write(grant, json.loads(grant.read_bytes()) | invalid)
    with pytest.raises(ValueError):
        legal_discovery_research_ports(env)


def test_empty_grants_means_deny_all_and_unknown_exact_grants_are_errors(tmp_path):
    env, r = _environment(tmp_path)
    p = Path(env[_PREFIX + "LOCATOR_POLICY_PATH"])
    policy = json.loads(p.read_bytes())
    for grants in [[], [dict(policy["grants"][0], record_sha256="b" * 64)], policy["grants"] * 2]:
        env[_PREFIX + "LOCATOR_POLICY_SHA256"] = _write(p, policy | {"grants": grants})
        if not grants:
            assert not legal_discovery_research_ports(env)["legal_discovery_locator_may_display"](r, r.links[0])
        else:
            with pytest.raises(ValueError):
                legal_discovery_research_ports(env)


def test_repo_bundled_proposal_never_installed_as_protected_artifact(tmp_path):
    env, _ = _environment(tmp_path)
    p = Path(__file__).resolve().parents[1] / "docs/legal-sources/research-locators.proposed.v1.json"
    assert p.is_file()
    env[_PREFIX + "RESEARCH_LOCATORS_PATH"] = str(p)
    env[_PREFIX + "RESEARCH_LOCATORS_SHA256"] = _digest(p)
    with pytest.raises(ValueError, match="external protected storage"):
        legal_discovery_research_ports(env)


def test_packaged_operator_overlay_passes_only_pinned_metadata_and_read_only_directories():
    # JSON-form Compose is validated without adding a YAML parser to the API.
    top = Path(__file__).resolve().parents[1]
    overlay = json.loads((top / "docker/compose.legal-discovery.json").read_bytes())
    assert set(overlay) == {"services"} and set(overlay["services"]) == {"api"}
    service = overlay["services"]["api"]
    assert set(service) == {"environment", "volumes"}
    keys = {_PREFIX + key for key in (*_KEYS, "CATALOG_PATH", "CATALOG_SHA256", "DISPLAY_POLICY_PATH", "DISPLAY_POLICY_SHA256")}
    assert set(service["environment"]) == keys
    for key in keys:
        v = service["environment"][key]
        if key.endswith("_SHA256"):
            assert v.startswith("${" + key + ":?") and v.endswith("}")
        else:
            assert v.startswith("/run/caseproof-research") and "$" not in v and ".." not in v
    mounts = service["volumes"]
    assert len(mounts) == 2 and len({m["source"] for m in mounts}) == 2
    assert {m["target"] for m in mounts} == {"/run/caseproof-research", "/run/caseproof-research-policy"}
    assert all(m["type"] == "bind" and m["read_only"] is True and m["bind"] == {"create_host_path": False}
               and m["source"].startswith("${CASEPROOF_RESEARCH_") and ":?" in m["source"] for m in mounts)
