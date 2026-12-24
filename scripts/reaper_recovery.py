"""Exact-owned stale DEV recovery. Active dossier teardown is a separate path."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum
from uuid import UUID

from apps.api.signed_supabase_originals import OriginalRef
from scripts.m05_registry import call, forget, rows
from scripts.teardown_test_run import verify_storage_prefixes_empty
from scripts.verify_dev_ephemeral_auth import GoTrueDevAdmin
from scripts.verify_m1_live_positive_original import _remove_original


class Stage(Enum):
    MANIFEST = "ownership_manifest"
    OBJECTS = "storage_delete"
    EMPTY = "storage_absence"
    MATTER = "journey_cleanup"
    AUTH = "auth_cleanup"
    FINALIZE = "atomic_zero_residual"


class RecoveryFailure(RuntimeError):
    def __init__(self, stage: Stage) -> None:
        self.stage = stage
        super().__init__(stage.value)


@contextmanager
def _at(stage: Stage) -> Iterator[None]:
    try:
        yield
    except Exception:
        # Never surface provider bodies, UUIDs, addresses, paths, or credentials.
        raise RecoveryFailure(stage) from None


def _strings(value: object) -> set[str]:
    if not isinstance(value, list) or not all(type(s) is str for s in value):
        raise ValueError("invalid manifest list")
    result = set(value)
    if len(result) != len(value):
        raise ValueError("duplicate manifest entry")
    return result


def _original(path: str) -> OriginalRef:
    org, matter, doc, ver, digest = path.split("/")
    ref = OriginalRef(UUID(org), UUID(matter), UUID(doc), UUID(ver), digest, "application/pdf")
    if ref.path != path:
        raise ValueError("noncanonical object path")
    return ref


def _prefixes(value: object, matters: set[str]) -> set[str]:
    prefixes = _strings(value)
    cases: set[str] = set()
    for prefix in prefixes:
        org, case = prefix.split("/")
        if f"{UUID(org)}/{UUID(case)}" != prefix or case in cases:
            raise ValueError("ambiguous or noncanonical matter prefix")
        cases.add(case)
    if cases != matters:
        raise ValueError("missing or unrelated matter prefix")
    return prefixes


def _check_auth_plan(
    key: str,
    run_id: str,
    fields: set[str],
    deletable: set[str],
    absent: set[str],
    pending: set[str],
) -> None:
    # The earlier proof may be obsolete after transactional journey cleanup.
    # Obtain a fresh service-verified exact account disposition before any Auth
    # mutation. Unexpected remaining matters/shared identities stop the run.
    plan = call(key, "recovery_manifest", run_id)
    expected: dict[str, set[str]] = {field: set() for field in fields}
    expected["deletable_auth_accounts"] = deletable
    expected["absent_auth_accounts"] = absent
    expected["absent_email_reservations"] = pending
    if not isinstance(plan, dict) or set(plan) != fields:
        raise ValueError("invalid post-cleanup manifest")
    if any(_strings(plan[field]) != expected[field] for field in fields):
        raise ValueError("post-cleanup ownership changed")
    entries = rows(key, run_id)
    expected_rows = {("run", run_id)} | {
        ("auth_user", resource) for resource in deletable | absent | pending
    }
    if (not isinstance(entries, list) or len(entries) != len(expected_rows)
            or any(row["run_id"] != run_id for row in entries)
            or {(row["resource_type"], row["resource_id"]) for row in entries} != expected_rows):
        raise ValueError("post-cleanup ledger changed")


def recover_stale_run(run_id: str, key: str) -> None:
    with _at(Stage.MANIFEST):
        if str(UUID(run_id)) != run_id:
            raise ValueError("noncanonical run")
        # This RPC verifies stale age, ownership and absence of unexpected data
        # independently; it MUST succeed before any destructive operation.
        plan = call(key, "recovery_manifest", run_id)
        fields = {
            "storage_paths", "storage_prefixes", "absent_email_reservations", "absent_auth_accounts",
            "absent_matters", "deletable_auth_accounts", "retained_shared_auth", "proven_matter_ids",
        }
        if not isinstance(plan, dict) or set(plan) != fields:
            raise ValueError("invalid recovery manifest")
        existing = _strings(plan["storage_paths"])
        absent_emails = _strings(plan["absent_email_reservations"])
        proven_matters = _strings(plan["proven_matter_ids"])
        absent_accounts = _strings(plan["absent_auth_accounts"])
        absent_matters = _strings(plan["absent_matters"])
        deletable_accounts = _strings(plan["deletable_auth_accounts"])
        retained_accounts = _strings(plan["retained_shared_auth"])
        entries = rows(key, run_id)
        if not isinstance(entries, list) or any(row["run_id"] != run_id for row in entries):
            raise ValueError("wrong ledger")
        kinds = {"run", "auth_user", "matter", "storage_file"}
        if any(row["resource_type"] not in kinds for row in entries):
            raise ValueError("invalid resource")
        owned = {kind: {r["resource_id"] for r in entries if r["resource_type"] == kind} for kind in kinds}
        if (owned["run"] != {run_id} or any(str(UUID(m)) != m for m in proven_matters | absent_matters)
                or proven_matters & absent_matters or not owned["matter"] <= proven_matters | absent_matters):
            raise ValueError("ambiguous root or matter")

        prefixes = _prefixes(plan["storage_prefixes"], proven_matters)
        refs = {p: _original(p) for p in existing | owned["storage_file"]}
        if any("/".join(ref.path.split("/")[:2]) not in prefixes for ref in refs.values()):
            raise ValueError("object outside registered matter")

        accounts: dict[str, str] = {}
        owners: list[str] = []
        pending = set()
        for resource in sorted(owned["auth_user"]):
            role, identity = resource.split(":", 1)
            if role not in {"owner", "ungranted", "foreign"}:
                raise ValueError("unknown fixture role")
            if "@" in identity:
                if identity != f"caseproof-ci-{role}-{run_id}@example.com":
                    raise ValueError("unscoped reservation")
                pending.add(resource)
            else:
                if str(UUID(identity)) != identity:
                    raise ValueError("invalid fixture identity")
                if any(old.startswith(role + ":") for old in accounts) or identity in accounts.values():
                    raise ValueError("ambiguous fixture account")
                accounts[resource] = identity
                if role == "owner":
                    owners.append(identity)
        dispositions = (absent_accounts, deletable_accounts, retained_accounts)
        if (set.union(*dispositions) != set(accounts)
                or sum(len(items) for items in dispositions) != len(accounts)):
            raise ValueError("unclassified or ambiguous account")
        if not absent_matters <= owned["matter"] or (absent_matters and (proven_matters or retained_accounts)):
            raise ValueError("unexpected absence proof")
        if (existing or owned["storage_file"]) and absent_matters:
            raise ValueError("unexpected artifacts for absent matter")
        if absent_accounts and proven_matters:
            raise ValueError("absent account with unconfirmed matter")
        if pending != absent_emails or ((proven_matters or retained_accounts) and len(owners) != 1):
            raise ValueError("unproved ownership")

    with _at(Stage.OBJECTS):
        for path in sorted(existing):
            # Never mutate a merely journalled path not proven by the server.
            _remove_original(key, refs[path])
    with _at(Stage.EMPTY):
        # Even if the prior run deleted every object before crashing, the
        # independently proven matter set still has exact Storage prefixes.
        verify_storage_prefixes_empty(key, {p + "/" for p in prefixes})
        # The second database read is independent of the Storage list receipt.
        again = call(key, "recovery_manifest", run_id)
        if not isinstance(again, dict) or set(again) != set(plan) or again["storage_paths"] != []:
            raise ValueError("owned objects still exist")
        if any(again[k] != plan[k] for k in fields - {"storage_paths"}):
            raise ValueError("absence proof changed")
        for path in sorted(owned["storage_file"]):
            forget(key, run_id, "storage_file", path)

    with _at(Stage.MATTER):
        # A lost response after a committed cleanup may leave the ledger intact.
        # Only the manifest's independent identity-bound absence proof permits
        # replay without a new positive deletion receipt.
        if owners and not absent_matters and ("owner:" + owners[0]) not in absent_accounts:
            receipt = call(key, "cleanup_stale_journey", run_id, owner=owners[0])
            if receipt is not True:
                raise ValueError("unconfirmed cleanup")
        # Present matter and shared-actor receipts are retired atomically with
        # their DB teardown, not by the client. Never delete a shared identity.
        for matter in absent_matters:
            forget(key, run_id, "matter", matter)

    with _at(Stage.AUTH):
        _check_auth_plan(key, run_id, fields, deletable_accounts, absent_accounts, absent_emails)
        for resource in sorted(absent_emails):
            forget(key, run_id, "auth_user", resource)
        absent_emails.clear()
        # Frozen historical fixtures reused identities across runs. Keep those
        # accounts; only explicit, server-verified per-run users can be deleted.
        live_accounts = {k: v for k, v in accounts.items() if k in deletable_accounts}
        if live_accounts:
            admin = GoTrueDevAdmin(key)
            for resource, identity in live_accounts.items():
                _check_auth_plan(key, run_id, fields, deletable_accounts, absent_accounts, absent_emails)
                admin.delete(identity)
                deletable_accounts.remove(resource)
                absent_accounts.add(resource)
                # A successful HTTP delete alone is not independent proof.
                # Keep the exact UUID journalled until it is proved absent.
                _check_auth_plan(key, run_id, fields, deletable_accounts, absent_accounts, absent_emails)
                forget(key, run_id, "auth_user", resource)
                absent_accounts.remove(resource)

        for resource in sorted(absent_accounts):
            forget(key, run_id, "auth_user", resource)

    with _at(Stage.FINALIZE):
        # The root must remain discoverable across a crash or a failed proof.
        # Only the protected transaction checks residuals and releases it.
        if call(key, "finish_empty", run_id) is not True:
            raise ValueError("run not finalized")
