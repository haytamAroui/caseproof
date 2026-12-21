from __future__ import annotations

import hashlib
import json
from uuid import UUID

import pytest

from scripts import local_signed_original_acceptance as acceptance


def _status(url: str) -> dict[str, str]:
    return {"API_URL": url, "PUBLISHABLE_KEY": "sb_publishable_" + "a" * 24, "SECRET_KEY": "sb_secret_" + "b" * 24}


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:54321", "http://localhost:54321", "http://127.0.0.1:54321/",
    "http://127.0.0.1:54321@foreign.invalid", "http://foreign.invalid:54321",
    "http://127.0.0.1:54321?next=1", "http://[::1]:54321", "http://127.0.0.1",
])
def test_refuse_noncanonical_loopback_origin(url: str) -> None:
    with pytest.raises(acceptance.LocalSignedAcceptanceFailure):
        acceptance.LocalStackEndpoint.from_owned_cli_status(_status(url))


def test_endpoint_does_not_expose_keys_or_follow_redirects(monkeypatch) -> None:
    calls: list[tuple[str, int]] = []

    class Redirect:
        status = 302

        def read(self, length: int) -> bytes:
            return b"not disclosed"

    class Connection:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            calls.append((host, port))

        def request(self, *args, **kwargs) -> None:
            pass

        def getresponse(self) -> Redirect:
            return Redirect()

        def close(self) -> None:
            pass

    monkeypatch.setattr(acceptance.http.client, "HTTPConnection", Connection)
    config = _status("http://127.0.0.1:54321")
    endpoint = acceptance.LocalStackEndpoint.from_owned_cli_status(config)
    assert config["SECRET_KEY"] not in repr(endpoint)
    assert config["PUBLISHABLE_KEY"] not in repr(endpoint)
    with pytest.raises(acceptance.LocalSignedAcceptanceFailure, match="response refused"):
        endpoint.request("GET", "/auth/v1/user")
    assert calls == [("127.0.0.1", 54321)]


@pytest.mark.parametrize("revoke_works", [True, False])
def test_storage_workflow_separates_signed_actors_and_fails_if_revocation_is_ineffective(monkeypatch, revoke_works):
    endpoint = acceptance.LocalStackEndpoint.from_owned_cli_status(_status("http://127.0.0.1:54321"))
    users: dict[str, str] = {}
    tokens: dict[str, str] = {}
    revoked = False
    storage_actors: list[str | None] = []

    def request(self, method, path, *, payload=None, session=None, admin=False, media="application/json"):
        nonlocal revoked
        if not path.startswith("/storage"):
            body = json.loads(payload)
            if path == "/auth/v1/admin/users":
                assert admin and session is None and body["email_confirm"] is True
                actor = str(UUID(int=len(users) + 1))
                users[body["email"]] = actor
                return 200, json.dumps({"id": actor}).encode()
            if path.startswith("/auth/v1/token"):
                assert not admin
                actor = users[body["email"]]
                token = "local_test_token_" + str(len(tokens) + 1).zfill(12)
                tokens[token] = actor
                return 200, json.dumps({"user": {"id": actor}, "access_token": token}).encode()
            if path.endswith("_setup"):
                assert admin and session is None
                return 200, json.dumps({"org_id": str(UUID(int=4))}).encode()
            if path.endswith("_revoke"):
                assert admin and session is None
                revoked = revoke_works
                return 200, b"true"
            assert not admin and tokens[session] == str(UUID(int=1))
            if body["p_action"] == "create":
                return 200, json.dumps({"case_id": str(UUID(int=5))}).encode()
            assert body["p_action"] == "register"
            return 200, json.dumps({"document_id": str(UUID(int=6)), "version_id": str(UUID(int=7))}).encode()
        assert not admin and path.split("?")[0].endswith(hashlib.sha256(acceptance._FIXTURE).hexdigest())
        actor = tokens.get(session)
        storage_actors.append(actor)
        if method == "POST":
            assert actor == str(UUID(int=1)) and payload == acceptance._FIXTURE
            return 200, b"{}"
        allow = actor == str(UUID(int=1)) and not revoked
        return (200, acceptance._FIXTURE) if allow else (404, b"{}")

    monkeypatch.setattr(acceptance.LocalStackEndpoint, "request", request)
    if not revoke_works:
        with pytest.raises(acceptance.LocalSignedAcceptanceFailure, match="revocation did not deny"):
            acceptance.exercise_local_signed_original(endpoint)
        return
    assert all(acceptance.exercise_local_signed_original(endpoint).values())
    assert len(set(storage_actors)) == 4  # owner, ungranted, foreign, anonymous


@pytest.mark.parametrize("valid_origin", [True, False])
def test_profile_uses_its_own_status_only_after_success_and_always_stops(monkeypatch, valid_origin):
    import subprocess
    from types import SimpleNamespace

    from scripts import fresh_supabase_cli_profile as profile

    commands: list[list[str]] = []
    observed: list[int] = []
    config = _status("http://127.0.0.1:54321" if valid_origin else "https://foreign.invalid:54321")
    monkeypatch.setattr(profile, "os", SimpleNamespace(environ={"CI": "true", "GITHUB_ACTIONS": "true"}))
    monkeypatch.setattr(profile.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
        ["supabase", "--version"], 0, profile.CLI_VERSION, "",
    ))
    monkeypatch.setattr(profile, "verify_lineage", lambda: {"all_applied_sql_receipts_locatable": True})
    fixture = profile.SOURCE_DIR / "synthetic.sql"
    monkeypatch.setattr(profile, "temporary_aliases", lambda: [(fixture, "20261206000000_synthetic.sql")])
    monkeypatch.setattr(profile, "copy_exact_sources", lambda *args: "test-source-layout")

    def execute(args, workdir, env, timeout):
        commands.append(args)
        stdout = ""
        if args[:2] == ["supabase", "init"]:
            cfg = workdir / "supabase" / "config.toml"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text("[api]\nport = 54321\n[db]\nport = 54322\n", encoding="utf-8")
        elif args[:3] == ["supabase", "db", "reset"]:
            stdout = "Applying migration 20261206000000_synthetic.sql"
        elif args[:2] == ["supabase", "status"]:
            stdout = json.dumps(config)
        return subprocess.CompletedProcess(args, 0, stdout, "")

    def exercise(endpoint):
        observed.append(endpoint.port)
        return {"signed_original_readback": True}

    monkeypatch.setattr(profile, "execute", execute)
    monkeypatch.setattr(profile, "exercise_local_signed_original", exercise)
    report = profile.run_fresh_profile(signed_storage=True)
    assert commands[-1] == ["supabase", "stop", "--no-backup"]
    assert commands[-2] == ["supabase", "status", "--output", "json"]
    if valid_origin:
        assert observed == [54321]
        assert report["signed_storage_checks"] == {"signed_original_readback": True}
    else:
        assert observed == []
        assert report["status"] == "SIGNED_STORAGE_ACCEPTANCE_FAILED"
    assert config["SECRET_KEY"] not in json.dumps(report)
