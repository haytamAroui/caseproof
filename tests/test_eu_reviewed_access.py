"""Real on-disk signed EUR-Lex startup and route, synthetic evidence only."""
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.local_corpus_library import encode_corpus_pack
from application.litigation.reviewed_corpus_pack import canonical, digest
from apps.api.access_control import AccessRejected
from apps.api.eu_dossier_routes import create_eu_dossier_router
from apps.api.eu_reviewed_composition import PREFIX, from_environ
from infrastructure.legal_sources.eu_reviewed_access import EULibraryUnavailable
from tests.test_eu_dossier_routes import ALLOWED, CASE, FR, HASH, PATH, _bind_draft, _client, _docx
from tests.test_eu_reviewed_handoff import FR as REVIEWED_TEXT
from tests.test_eu_reviewed_handoff import PDF
from tests.test_eu_reviewed_handoff import setup as reviewed_setup  # noqa: F401


@pytest.fixture
def installed(tmp_path, request):
    _, bindings, config, (cat, _, _) = request.getfixturevalue('reviewed_setup')
    root = tmp_path / "protected-eu"
    (root / "objects").mkdir(parents=True)
    (root / "signatures").mkdir()
    pin = tmp_path / "active-eu.pin"
    key = Ed25519PrivateKey.generate()
    now = datetime.now(UTC)

    def put(raw):
        sha = digest(raw)
        (root / "objects" / sha).write_bytes(raw)
        return sha

    def sign(policy, *, wrong_key=False):
        raw = canonical(policy)
        sha = put(raw)
        selected = Ed25519PrivateKey.generate() if wrong_key else key
        (root / "signatures" / sha).write_bytes(selected.sign(raw))
        pin.write_text(sha, encoding="ascii")

    pack = put(encode_corpus_pack(config))
    catalog = put(canonical({
        "schema_version": 1, "purpose": "reviewed_publication_history",
        "corpus_pack_sha256": config.pack_sha256,
        "reviewed_as_of": (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "histories": [h.model_dump(mode="json") for group in config.edition_catalog.histories.values() for h in group],
    }))
    approvals, provisions = {}, []
    put(PDF)
    for (receipt, binding), provision in zip(bindings.items(), cat.provisions, strict=True):
        assert put(binding.receipt_bytes()) == receipt
        put(binding.link.quote.encode())
        approvals[receipt] = {
            "reviewer_id": binding.approval.reviewer_id, "checks": sorted(binding.approval.checks),
            "receipt_reference": binding.approval.receipt_reference,
        }
        provisions.append({
            "resource_id": provision.edition.resource_id,
            "locator": "article 5, paragraphe 1" if provision.edition.language == "fr" else "artikel 5, lid 1",
            "receipt": receipt,
        })
    editions = [
        {"celex": e.edition_celex, "language": e.language, "representation": str(e.representation),
         "resource_id": e.resource_id, "eli": e.eli, "original_sha256": e.original_sha256,
         "supported_from": e.supported_from.isoformat(), "supported_to": e.supported_to.isoformat()}
        for e in cat.editions
    ]
    release = put(canonical({
        "schema_version": 1, "dataset_scope": "reviewed_eu_legislation", "instrument": cat.instrument.celex,
        "logical_pack_sha256": config.pack_sha256, "serialized_pack_sha256": pack,
        "edition_catalog_sha256": catalog, "editions": editions, "provisions": provisions,
    }))
    sample = next(iter(bindings.values()))
    item = asdict(sample.rights.decisions[0])
    item.update({
        "scope": CASE, "starts_at": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=1)).isoformat(), "permitted": ["store", "display", "extract"],
    })
    policy = {
        "schema_version": 1, "cases": {CASE: release}, "enabled_reviewers": ["legal-reviewer"],
        "approvals": approvals, "rights": [item, {**item, "scope": "other-case"}],
        "expires_at": (now + timedelta(days=1)).isoformat(),
    }
    sign(policy)
    env = {
        PREFIX + "ENABLED": "YES", PREFIX + "ROOT": str(root), PREFIX + "POLICY_PIN_FILE": str(pin),
        PREFIX + "POLICY_PUBLIC_KEY": key.public_key().public_bytes_raw().hex(),
        "CASEPROOF_SUPABASE_PROFILE": "development", "CASEPROOF_DEV_PUBLISHABLE_KEY": "unused-test-only",
        "ENFORCE_DOCUMENT_RIGHTS": "true",
    }
    return env, policy, sign, root


def test_disabled_and_wrong_target_never_mount():
    assert from_environ({}) is None
    for target in ("staging", "pilot", "disposable-test"):
        with pytest.raises(EULibraryUnavailable):
            from_environ({PREFIX + "ENABLED": "YES", "CASEPROOF_SUPABASE_PROFILE": target})
    with pytest.raises(EULibraryUnavailable):
        from_environ({PREFIX + "ROOT": "untrusted"})


def test_real_startup_and_signed_route_withdrawal(installed):
    env, policy, sign, _ = installed
    service = from_environ(env)
    assert service is not None
    _, store, _, _ = _client()
    _bind_draft(store, _docx(FR.replace("Texte exact.", REVIEWED_TEXT)))
    app = FastAPI()
    @app.exception_handler(AccessRejected)
    async def masked(_request: Request, error: AccessRejected):
        return JSONResponse({}, status_code=error.http_status)

    app.include_router(create_eu_dossier_router(store, service))
    client = TestClient(app)
    first = client.get(PATH, headers=ALLOWED)
    assert first.status_code == 200 and first.json()["rows"][0]["status"] == "PASS", first.text
    # Fresh independent signed policy removes this release's source permission, no reboot.
    policy["rights"][0]["permitted"] = ["store", "extract"]
    sign(policy)
    store.source_original.reset_mock()
    assert client.get(PATH, headers=ALLOWED).status_code == 404
    store.source_original.assert_not_called()
    with pytest.raises(EULibraryUnavailable):
        from_environ(env)


@pytest.mark.parametrize("failure", ["forged", "expired", "malformed", "bad_reviewer", "damaged_pack", "no_signed_rights"])
def test_startup_rejects_bad_operator_bundle(installed, failure):
    import json
    from pathlib import Path

    env, policy, sign, root = installed
    if failure == "forged":
        sign(policy, wrong_key=True)
    elif failure == "expired":
        sign({**policy, "expires_at": "2000-01-01T00:00:00Z"})
    elif failure == "malformed":
        Path(env[PREFIX + "POLICY_PIN_FILE"]).write_text("not-a-pin", encoding="ascii")
    elif failure == "bad_reviewer":
        sign({**policy, "enabled_reviewers": ["somebody-else"]})
    elif failure == "damaged_pack":
        release = json.loads((root / "objects" / policy["cases"][CASE]).read_bytes())
        (root / "objects" / release["serialized_pack_sha256"]).write_bytes(b"malformed")
    elif failure == "no_signed_rights":
        env.pop("ENFORCE_DOCUMENT_RIGHTS")
    with pytest.raises(EULibraryUnavailable):
        from_environ(env)


@pytest.mark.parametrize("enabled", [True, False], ids=["configured", "disabled"])
def test_standalone_entry_mounts_real_loader_without_network(installed, monkeypatch, enabled):
    import os
    from pathlib import Path
    from runpy import run_path

    env, _, _, _ = installed
    # Never inherit real operator settings in a synthetic startup test.
    for name in tuple(os.environ):
        if name.startswith("CASEPROOF_") or name == "ENFORCE_DOCUMENT_RIGHTS":
            monkeypatch.delenv(name)
    for name, value in env.items():
        if enabled or not name.startswith(PREFIX):
            monkeypatch.setenv(name, value)
    monkeypatch.setenv("CASEPROOF_DEV_PUBLISHABLE_KEY", "sb_publishable_disposable")
    monkeypatch.setenv("CASEPROOF_RECEIPT_HMAC_SECRET", "synthetic-operator-test-receipt-secret")
    entry = Path(__file__).resolve().parents[1] / "apps/api/dev_live_entry.py"
    standalone = run_path(str(entry))
    # Assert dispatch, not FastAPI's private representation of included routers.
    # When mounted, both requests stop before a dossier or network read.
    with TestClient(standalone["app"], client=("127.0.0.1", 50000)) as client:
        malformed = client.get(PATH.replace(HASH, "invalid"))
        unauthenticated = client.get(PATH)
    if enabled:
        assert (malformed.status_code, malformed.json()) == (422, {"detail": "invalid snapshot identity"})
        assert (unauthenticated.status_code, unauthenticated.json()) == (401, {"error": "authentication_required"})
    else:
        assert malformed.status_code == unauthenticated.status_code == 404
