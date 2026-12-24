"""Stateful regressions for scheduled DEV reconciliation (no live credentials)."""
from uuid import UUID

import pytest

from scripts import reap_stale_runs as cli
from scripts import reaper_recovery as recovery

RUN, ORG, CASE, DOC, VERSION, OWNER = [str(UUID(int=n)) for n in range(1, 7)]
PATH = "/".join((ORG, CASE, DOC, VERSION, "a" * 64))
EMAIL = f"owner:caseproof-ci-owner-{RUN}@example.com"


class Fixture:
    def __init__(self, monkeypatch):
        self.items = {("run", RUN), ("matter", CASE), ("auth_user", "owner:" + OWNER)}
        self.paths = [PATH]  # real owned object, intentionally absent in the old ledger
        self.absent = []
        self.absent_matters = []
        self.proven_matters = [CASE]
        self.prefixes_override = None
        self.absent_accounts = []
        self.retained_accounts = []
        self.deletable_accounts = ["owner:" + OWNER]
        self.receipt = True
        self.residual = False
        self.events = []
        monkeypatch.setattr(recovery, "call", self.rpc)
        monkeypatch.setattr(recovery, "rows", lambda *_: [
            {"run_id": RUN, "resource_type": kind, "resource_id": value}
            for kind, value in self.items
        ])
        monkeypatch.setattr(recovery, "_remove_original", self.remove)
        monkeypatch.setattr(recovery, "verify_storage_prefixes_empty", self.verify)
        monkeypatch.setattr(recovery, "forget", self.forget)
        monkeypatch.setattr(recovery, "GoTrueDevAdmin", lambda _: self)

    def rpc(self, _, action, run, *, owner=None):
        assert run == RUN
        if action == "cleanup_stale_journey":
            return self.journey(owner)
        self.events.append(action)
        if action == "recovery_manifest":
            return {
                "storage_paths": self.paths.copy(), "absent_email_reservations": self.absent.copy(),
                "storage_prefixes": ([f"{ORG}/{matter}" for matter in self.proven_matters]
                                     if self.prefixes_override is None else self.prefixes_override),
                "absent_matters": self.absent_matters.copy(), "absent_auth_accounts": self.absent_accounts.copy(),
                "deletable_auth_accounts": self.deletable_accounts.copy(),
                "retained_shared_auth": self.retained_accounts.copy(),
                "proven_matter_ids": self.proven_matters.copy(),
            }
        assert action == "finish_empty"
        assert self.items == {("run", RUN)}
        if self.residual:
            raise RuntimeError("sensitive provider detail")
        self.items.clear()
        return True

    def forget(self, _, run, kind, value):
        assert run == RUN and kind != "run"
        self.items.remove((kind, value))
        for entries in (self.absent, self.absent_matters, self.absent_accounts, self.deletable_accounts):
            if value in entries:
                entries.remove(value)

    def remove(self, _, ref):
        self.events.append("delete_storage")
        self.paths.remove(ref.path)

    def verify(self, _, prefixes):
        self.events.append("verify_storage")
        assert not self.paths
        assert prefixes == {f"{ORG}/{matter}/" for matter in self.proven_matters}

    def journey(self, owner):
        assert owner == OWNER
        self.events.append("journey")
        if self.receipt is True:
            for matter in self.proven_matters:
                self.items.discard(("matter", matter))
            self.proven_matters.clear()
            for resource in self.retained_accounts:
                self.items.remove(("auth_user", resource))
            self.retained_accounts.clear()
        return self.receipt

    def delete(self, identity):
        assert identity == OWNER
        self.events.append("delete_auth")
        resource = "owner:" + identity
        self.deletable_accounts.remove(resource)
        self.absent_accounts.append(resource)


def test_recover_unjournalled_exact_original(monkeypatch):
    fx = Fixture(monkeypatch)
    recovery.recover_stale_run(RUN, "fake")
    assert not fx.items
    assert fx.events == [
        "recovery_manifest", "delete_storage", "verify_storage", "recovery_manifest",
        "journey", "recovery_manifest", "recovery_manifest", "delete_auth", "recovery_manifest", "finish_empty",
    ]


def test_replay_absent_journalled_path_without_deleting_it(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.paths.clear()
    fx.items.add(("storage_file", PATH))
    recovery.recover_stale_run(RUN, "fake")
    assert "delete_storage" not in fx.events
    assert "verify_storage" in fx.events
    assert not fx.items


@pytest.mark.parametrize("receipt", [False, None, 1, {}, "true"])
def test_missing_cleanup_receipt_preserves_matter_auth_and_root(monkeypatch, receipt):
    fx = Fixture(monkeypatch)
    fx.receipt = receipt
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.MATTER
    assert ("matter", CASE) in fx.items and ("run", RUN) in fx.items
    assert "delete_auth" not in fx.events and "finish_empty" not in fx.events


def test_foreign_object_or_unproven_extra_matter_is_never_deleted(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.paths = [PATH.replace(CASE, ORG)]
    with pytest.raises(recovery.RecoveryFailure):
        recovery.recover_stale_run(RUN, "fake")
    assert fx.events == ["recovery_manifest"]
    fx.paths = [PATH]
    fx.items.add(("matter", DOC))
    with pytest.raises(recovery.RecoveryFailure):
        recovery.recover_stale_run(RUN, "fake")
    assert "delete_storage" not in fx.events


def test_exact_proven_absent_email_only(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.items = {("run", RUN), ("auth_user", EMAIL)}
    fx.proven_matters = []
    fx.deletable_accounts = []
    fx.paths = []
    with pytest.raises(recovery.RecoveryFailure):
        recovery.recover_stale_run(RUN, "fake")
    assert ("auth_user", EMAIL) in fx.items
    fx.absent = [EMAIL]
    recovery.recover_stale_run(RUN, "fake")
    assert not fx.items and "delete_auth" not in fx.events


def test_independent_finalize_failure_retains_retry_root(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.residual = True
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.FINALIZE
    assert fx.items == {("run", RUN)}
    assert "sensitive" not in str(fail.value)


def test_process_healthy_run_after_five_failures_without_logging_secrets(monkeypatch, capsys):
    ids = [str(UUID(int=n)) for n in range(7, 13)]
    processed = []

    def attempt(run, _):
        processed.append(run)
        if run in ids[:4]:
            raise recovery.RecoveryFailure(recovery.Stage.MATTER)
        if run == ids[4]:
            raise RuntimeError("secret diagnostic")

    monkeypatch.setenv("CASEPROOF_DEV_AUTH_ADMIN_KEY", "fake")
    monkeypatch.setattr(cli.sys, "argv", ["reaper"])
    monkeypatch.setattr(cli, "stale_runs", lambda *_: ids)
    monkeypatch.setattr(cli, "recover_stale_run", attempt)
    with pytest.raises(RuntimeError, match="5 owned stale runs not cleaned"):
        cli.main()
    output = capsys.readouterr()
    assert output.err.splitlines() == ["REAPER_RUN_FAILED:journey_cleanup"] * 4 + [
        "REAPER_RUN_FAILED:unexpected"
    ]
    assert not output.out
    assert processed == ids


def test_lost_journey_response_requires_independent_absence_before_retry(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.paths.clear()
    fx.receipt = False
    with pytest.raises(recovery.RecoveryFailure):
        recovery.recover_stale_run(RUN, "fake")
    assert fx.items == {("run", RUN), ("matter", CASE), ("auth_user", "owner:" + OWNER)}
    fx.events.clear()
    fx.absent_matters = [CASE]
    fx.proven_matters = []
    recovery.recover_stale_run(RUN, "fake")
    assert "journey" not in fx.events
    assert "delete_auth" in fx.events and not fx.items


def test_lost_auth_delete_response_is_not_a_blanket_404_success(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.paths.clear()

    def lost(_):
        raise RuntimeError("untrusted response")

    monkeypatch.setattr(fx, "delete", lost)
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.AUTH
    assert fx.items == {("run", RUN), ("auth_user", "owner:" + OWNER)}
    fx.events.clear()
    fx.absent_accounts = ["owner:" + OWNER]
    fx.deletable_accounts = []
    recovery.recover_stale_run(RUN, "fake")
    assert "journey" not in fx.events and not fx.items


def test_absence_evidence_for_unjournalled_identity_rejected_before_delete(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.absent_accounts = ["foreign:" + DOC]
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.MANIFEST
    assert fx.events == ["recovery_manifest"]


def test_shared_reviewer_identity_is_never_deleted(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.deletable_accounts = []
    fx.retained_accounts = ["owner:" + OWNER]
    recovery.recover_stale_run(RUN, "fake")
    assert "journey" in fx.events and "delete_auth" not in fx.events and not fx.items


@pytest.mark.parametrize("retained", [[], ["owner:" + OWNER]])
def test_unknown_or_double_classified_account_stops_before_writes(monkeypatch, retained):
    fx = Fixture(monkeypatch)
    fx.deletable_accounts = retained.copy()
    fx.retained_accounts = retained
    with pytest.raises(recovery.RecoveryFailure):
        recovery.recover_stale_run(RUN, "fake")
    assert fx.events == ["recovery_manifest"]


def test_extra_case_must_have_independent_server_proof(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.proven_matters.append(DOC)
    fx.paths.append(PATH.replace(CASE, DOC))

    recovery.recover_stale_run(RUN, "fake")
    assert fx.events.count("delete_storage") == 2
    assert not fx.items


@pytest.mark.parametrize("prefixes", [[], [f"{CASE}/{ORG}"], [f"{ORG}/{CASE}/"], [f"{ORG}/{CASE}", f"{DOC}/{CASE}"]])
def test_unproved_storage_prefixes_block_recovery_before_any_write(monkeypatch, prefixes):
    fx = Fixture(monkeypatch)
    fx.paths.clear()
    fx.prefixes_override = prefixes
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.MANIFEST
    assert fx.events == ["recovery_manifest"]
    assert ("run", RUN) in fx.items


def test_replay_after_unjournalled_delete_always_lists_exact_matter_prefix(monkeypatch):
    fx = Fixture(monkeypatch)
    original_remove = fx.remove

    def lost_response(key, ref):
        original_remove(key, ref)
        raise RuntimeError("interrupted after delete")

    monkeypatch.setattr(recovery, "_remove_original", lost_response)
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.OBJECTS
    assert not fx.paths and ("storage_file", PATH) not in fx.items and ("run", RUN) in fx.items
    fx.events.clear()
    monkeypatch.setattr(recovery, "_remove_original", original_remove)
    recovery.recover_stale_run(RUN, "fake")
    assert "delete_storage" not in fx.events
    assert fx.events[:3] == ["recovery_manifest", "verify_storage", "recovery_manifest"]
    assert not fx.items


def test_failed_independent_listing_for_empty_manifest_stops_replay(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.paths.clear()

    def unexpected_object(_, prefixes):
        assert prefixes == {f"{ORG}/{CASE}/"}
        raise RuntimeError("independent result not empty")

    monkeypatch.setattr(recovery, "verify_storage_prefixes_empty", unexpected_object)
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.EMPTY
    assert ("run", RUN) in fx.items and "journey" not in fx.events


def test_reclassified_auth_after_cleanup_stops_before_auth_delete(monkeypatch):
    fx = Fixture(monkeypatch)
    journey = fx.journey

    def changed(owner):
        result = journey(owner)
        fx.deletable_accounts.clear()
        fx.absent_accounts = ["owner:" + OWNER]
        return result

    monkeypatch.setattr(fx, "journey", changed)
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.AUTH
    assert ("run", RUN) in fx.items
    assert "delete_auth" not in fx.events and "finish_empty" not in fx.events


def test_unexpected_post_cleanup_ledger_row_blocks_auth_delete(monkeypatch):
    fx = Fixture(monkeypatch)
    journey = fx.journey

    def changed(owner):
        result = journey(owner)
        fx.items.add(("auth_user", "foreign:" + DOC))
        return result

    monkeypatch.setattr(fx, "journey", changed)
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.AUTH
    assert ("run", RUN) in fx.items
    assert "delete_auth" not in fx.events and "finish_empty" not in fx.events


def test_acknowledged_auth_delete_without_exact_absence_preserves_identity(monkeypatch):
    fx = Fixture(monkeypatch)
    fx.paths.clear()

    def false_success(_):
        fx.events.append("delete_auth")

    monkeypatch.setattr(fx, "delete", false_success)
    with pytest.raises(recovery.RecoveryFailure) as fail:
        recovery.recover_stale_run(RUN, "fake")
    assert fail.value.stage is recovery.Stage.AUTH
    assert fx.items == {("run", RUN), ("auth_user", "owner:" + OWNER)}
    assert "finish_empty" not in fx.events
