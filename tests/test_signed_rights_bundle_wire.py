"""Atomic 52-source rights evidence at the real signed report/export boundary.

Synthetic TLS ports only: no database, no network, no paid calls, no writes.
Legacy per-source read is supported by this wire so red tests distinguish an
unbounded RPC fan-out from a correct report that nevertheless costs 52 calls.
"""
from __future__ import annotations

import copy
import http.client
import json
from collections import Counter
from hashlib import sha256
from threading import Lock
from uuid import uuid4

import pytest

from application.data_rights import Action, Decision
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.dossier_journey import canonical
from apps.api.export_rights_manifest import attest_export_rights
from tests.test_scale_signed_bulk_library import Wire

KEY = "sb_publishable_fake"
ACTOR = "synthetic-actor"
RPC = "/rest/v1/rpc/caseproof_rights_bundle_snapshot"
LEGACY = "/rest/v1/rpc/caseproof_rights_current"
AUTH = {"Authorization": "Bearer " + ACTOR}
HIDDEN = "synthetic-private-diagnostic-never-returned"


def _policy(version):
    return {
        "policy_status": "present", "policy_version": version, "origin": "CLIENT_UPLOAD",
        "classification": "CLIENT_CONFIDENTIAL", "authorization_reference_present": True,
        "process": True, "export": True, "indexForSearch": False, "useAcrossMatters": False,
    }


def _rows():
    return [
        {"document_id": str(uuid4()), "version_id": str(uuid4()), "sha256": sha256(str(i).encode()).hexdigest(),
         "role": ("draft" if i == 0 else "inventory" if i == 1 else "exhibit")}
        for i in range(52)
    ]


def _encoding(reply, status=200):
    return status, json.dumps(reply).encode()


class RightsWire:
    def __init__(self, monkeypatch, *, case=None, sources=None, synthetic_originals=False):
        self.case = case or str(uuid4())
        self.rows = sources or _rows()
        self.idpairs = [{"document_id": r["document_id"], "version_id": r["version_id"]} for r in self.rows]
        self.policies = {r["version_id"]: _policy(i + 1) for i, r in enumerate(self.rows)}
        self.calls = []
        self.read_limits = []
        self.fault = lambda reply: _encoding(reply)
        self.lock = Lock()
        self.gate = SignedRightsGate(SignedRightsPolicyReader(KEY))
        rights = self
        other_connection = http.client.HTTPSConnection

        class Connection:
            def __init__(self, host, timeout):
                self.host, self.timeout = host, timeout
                self.other = None

            def request(self, method, path, body=None, headers=None):
                if path not in {RPC, LEGACY}:
                    assert synthetic_originals, "Unexpected wire destination; this test is offline"
                    self.other = other_connection(self.host, self.timeout)
                    return self.other.request(method, path, body=body, headers=headers)
                assert self.host.endswith(".supabase.co") and 0 < self.timeout <= 10
                assert method == "POST"
                assert headers["Authorization"] == AUTH["Authorization"] and headers["apikey"] == KEY
                assert headers["Cache-Control"] == "no-store"
                assert headers["Content-Type"] == "application/json"
                payload = json.loads(body)
                assert payload["p_case"] == rights.case
                with rights.lock:
                    rights.calls.append((path, payload))
                if path == RPC:
                    assert set(payload) == {"p_case", "p_sources"}
                    requested = payload["p_sources"]
                    assert requested == rights.idpairs
                    reply = {
                        "case_id": rights.case,
                        "sources": [
                            row | {"policy": copy.deepcopy(rights.policies[row["version_id"]])}
                            for row in requested
                        ],
                    }
                    self.status, self.body = rights.fault(reply)
                else:
                    assert set(payload) == {"p_case", "p_document", "p_version"}
                    assert {"document_id": payload["p_document"], "version_id": payload["p_version"]} in rights.idpairs
                    self.status, self.body = _encoding(rights.policies[payload["p_version"]])

            def getresponse(self):
                return self.other.getresponse() if self.other is not None else self

            def read(self, size):
                assert type(size) is int and 0 < size <= 32769
                rights.read_limits.append(size)
                return self.body[:size]

            def close(self):
                if self.other is not None:
                    self.other.close()

        monkeypatch.setattr(http.client, "HTTPSConnection", Connection)

    def evaluate(self, action=Action.PROCESS, *, same_matter=True):
        return self.gate.require_bundle(bearer=ACTOR, case_id=self.case, sources=self.rows,
                                        action=action, same_matter=same_matter)


def test_one_fresh_signed_statement_covers_52_policies_with_independent_versions_and_actions(monkeypatch):
    wire = RightsWire(monkeypatch)
    evaluations = wire.evaluate(Action.PROCESS)
    assert len(evaluations) == 52 and all(e.decision is Decision.ALLOW for e in evaluations)
    assert [e.policy_version for e in evaluations] == list(range(1, 53))
    assert [path for path, _ in wire.calls] == [RPC]
    attested = attest_export_rights(wire.gate, bearer=ACTOR, case_id=wire.case, sources=wire.rows)
    assert [path for path, _ in wire.calls] == [RPC, RPC]
    assert [r["version_id"] for r in attested["sources"]] == [row["version_id"] for row in wire.rows]
    assert [r["policy_version"] for r in attested["sources"]] == list(range(1, 53))
    assert [r["original_sha256"] for r in attested["sources"]] == [r["sha256"] for r in wire.rows]
    # The next operation must query anew; no request-independent policy cache.
    last = wire.rows[-1]["version_id"]
    wire.policies[last].update(policy_version=55, export=False)
    assert wire.evaluate(Action.PROCESS)[-1].policy_version == 55
    with pytest.raises(AccessRejected) as exc:
        attest_export_rights(wire.gate, bearer=ACTOR, case_id=wire.case, sources=wire.rows)
    assert exc.value.code is AccessFailure.RESOURCE_MASKED
    assert [path for path, _ in wire.calls] == [RPC] * 4


@pytest.mark.parametrize(("change", "action"), [
    ({"policy_status": "missing"}, Action.PROCESS),
    ({"process": False}, Action.PROCESS),
    ({"authorization_reference_present": False}, Action.PROCESS),
    ({"export": False}, Action.EXPORT),
])
def test_one_missing_or_denied_effective_policy_blocks_entire_bundle(monkeypatch, change, action):
    wire = RightsWire(monkeypatch)
    target = wire.rows[43]["version_id"]
    if "policy_status" in change:
        wire.policies[target] = change
    else:
        wire.policies[target].update(change)
    with pytest.raises(AccessRejected) as exc:
        wire.evaluate(action)
    assert exc.value.code is AccessFailure.RESOURCE_MASKED
    assert [path for path, _ in wire.calls] == [RPC]


@pytest.mark.parametrize("kind", [
    "missing_row", "extra_row", "duplicate_row", "other_case", "other_document", "other_version",
    "null_row", "reordered", "item_extra", "policy_extra", "duplicate_json", "unknown", "bad_policy_version", "zero_policy_version", "non_bool", "bad_origin",
    "bad_classification", "missing_flag", "top_level_extra", "oversize", "malformed_json",
    "forbidden", "not_installed", "temporarily_unavailable", "unknown_transport", "timeout",
])
def test_wrong_or_incomplete_projection_never_falls_back_to_single_reads(monkeypatch, kind, caplog):
    wire = RightsWire(monkeypatch)

    def fault(reply):
        rows = reply["sources"]
        policy = rows[-1]["policy"]
        if kind == "missing_row":
            rows.pop()
        elif kind == "extra_row":
            rows.append({"document_id": str(uuid4()), "version_id": str(uuid4()), "policy": _policy(99)})
        elif kind == "duplicate_row":
            rows[-1] = rows[0]
        elif kind == "other_case":
            reply["case_id"] = str(uuid4())
        elif kind == "other_document":
            rows[-1]["document_id"] = str(uuid4())
        elif kind == "other_version":
            rows[-1]["version_id"] = str(uuid4())
        elif kind == "null_row":
            rows[-1] = None
        elif kind == "reordered":
            rows[0], rows[-1] = rows[-1], rows[0]
        elif kind == "item_extra":
            rows[-1]["secret"] = HIDDEN
        elif kind == "policy_extra":
            policy["secret"] = HIDDEN
        elif kind == "duplicate_json":
            encoded = json.dumps(reply).encode()
            return 200, encoded.replace(b'"export": true', b'"export": false, "export": true', 1)
        elif kind == "unknown":
            policy["policy_status"] = "unknown"
        elif kind in {"bad_policy_version", "zero_policy_version"}:
            policy["policy_version"] = True if kind == "bad_policy_version" else 0
        elif kind == "non_bool":
            policy["export"] = "true"
        elif kind == "bad_origin":
            policy["origin"] = "OTHER"
        elif kind == "bad_classification":
            policy["classification"] = "PUBLIC"
        elif kind == "missing_flag":
            policy.pop("export")
        elif kind == "top_level_extra":
            reply["secret"] = HIDDEN
        elif kind == "oversize":
            # A syntactically complete valid JSON document with trailing legal
            # whitespace tests the size bound independently of JSON parsing.
            return 200, json.dumps(reply).encode() + b" " * (1024 * 1024)
        elif kind == "malformed_json":
            return 200, b'{"'
        elif kind in {"forbidden", "not_installed", "temporarily_unavailable", "unknown_transport"}:
            return _encoding({"message": HIDDEN}, {"forbidden": 403, "not_installed": 404,
                             "temporarily_unavailable": 503, "unknown_transport": 500}[kind])
        elif kind == "timeout":
            raise TimeoutError(HIDDEN)
        else:
            raise AssertionError(kind)
        return _encoding(reply)

    wire.fault = fault
    with pytest.raises(AccessRejected) as exc:
        wire.evaluate(Action.EXPORT)
    assert exc.value.code is AccessFailure.SERVICE_UNAVAILABLE
    assert [path for path, _ in wire.calls] == [RPC]
    assert HIDDEN not in caplog.text and HIDDEN not in str(exc.value)


@pytest.mark.parametrize("invalid", ["duplicate", "malformed_version", "malformed_document", "zero_uuid", "over_count"])
def test_invalid_scope_is_rejected_before_signed_rights_io(monkeypatch, invalid):
    wire = RightsWire(monkeypatch)
    if invalid == "duplicate":
        wire.rows[-1]["version_id"] = wire.rows[0]["version_id"]
    elif invalid == "malformed_version":
        wire.rows[-1]["version_id"] = "not-a-uuid"
    elif invalid == "malformed_document":
        wire.rows[-1]["document_id"] = "not-a-uuid"
    elif invalid == "zero_uuid":
        wire.rows[-1]["version_id"] = "00000000-0000-0000-0000-000000000000"
    elif invalid == "over_count":
        wire.rows.append(_rows()[0])
    with pytest.raises(AccessRejected) as exc:
        wire.evaluate()
    assert exc.value.code is AccessFailure.SERVICE_UNAVAILABLE and not wire.calls


def test_cross_matter_export_stays_denied_even_with_all_export_flags(monkeypatch):
    wire = RightsWire(monkeypatch)
    with pytest.raises(AccessRejected) as exc:
        wire.evaluate(Action.EXPORT, same_matter=False)
    assert exc.value.code is AccessFailure.RESOURCE_MASKED
    assert [path for path, _ in wire.calls] in ([], [RPC])


def test_actual_signed_export_get_reopens_exact_snapshot_and_never_replays_mutations(monkeypatch):
    transport = Wire(monkeypatch)
    b = transport.bundle
    rights = RightsWire(monkeypatch, case=b.case, sources=b.rows, synthetic_originals=True)
    b.store.rights_gate = rights.gate
    report = json.loads(b.serialized)
    report.pop("server_receipt")
    report.update(schema="caseproof-dossier-v1", coverage={"checked": 0, "unresolved": 1})
    report["server_receipt"] = b.store.receipt(report)
    b.serialized = canonical(report)
    b.snapshot = sha256(b.serialized.encode()).hexdigest()
    commands = []
    original_rpc = b.store.rpc

    def rpc(bearer, case, action, data):
        assert (bearer, case, data) == (ACTOR, b.case, {"snapshot_hash": b.snapshot})
        commands.append(action)
        assert action in {"read", "decisions"}
        return {"decisions": []} if action == "decisions" else original_rpc(bearer, case, action, data)

    b.store.rpc = rpc
    url = f"/v2/matters/{b.case}/briefs/{b.brief}/dossier/export?snapshot_hash={b.snapshot}"
    first = b.client.get(url, headers=AUTH)
    assert first.status_code == 200 and first.json()["snapshot_hash"] == b.snapshot
    assert first.json()["sources"] == b.rows
    assert first.headers["X-CaseProof-Export-SHA256"] == sha256(first.content).hexdigest()
    assert commands == ["read", "decisions"]
    assert transport.gets == Counter(range(52)) and len(transport.lookups) == 2
    assert [path for path, _ in rights.calls] == [RPC]
    rights.policies[b.rows[51]["version_id"]].update(policy_version=80, export=False)
    denied = b.client.get(url, headers=AUTH)
    assert denied.status_code == 404 and denied.json() == {"error": "not_found"}
    assert commands == ["read", "decisions"] * 2
    assert transport.gets == Counter({i: 2 for i in range(52)})
    assert len(set(transport.nonces)) == 104 and len(transport.lookups) == 4
    assert [path for path, _ in rights.calls] == [RPC, RPC]

    # Even all-positive policies cannot authorize a now-different active
    # manifest. The exact role/version fence must reject before rights RPC.
    rights.policies[b.rows[51]["version_id"]]["export"] = True
    manifest_count = [0]

    def manifest(bearer, case):
        manifest_count[0] += 1
        snapshot = b.manifest(bearer, case)
        if manifest_count[0] == 2:
            snapshot = {"sources": [dict(row) for row in snapshot["sources"]]}
            snapshot["sources"][-1]["role"] = "inventory"
        return snapshot

    b.store.client.bundle_manifest = manifest
    drifted = b.client.get(url, headers=AUTH)
    assert drifted.status_code == 409 and "source snapshot changed" in drifted.text
    assert commands == ["read", "decisions"] * 2 + ["read"]
    assert transport.gets == Counter({i: 3 for i in range(52)})
    assert len(set(transport.nonces)) == 156 and len(transport.lookups) == 6
    assert [path for path, _ in rights.calls] == [RPC, RPC]

def test_two_versions_of_same_document_are_distinct_and_no_process_reference_does_not_invent_export_denial(monkeypatch):
    sources = _rows()[:2]
    sources[1]["document_id"] = sources[0]["document_id"]
    wire = RightsWire(monkeypatch, sources=sources)
    wire.policies[sources[1]["version_id"]]["authorization_reference_present"] = False
    with pytest.raises(AccessRejected) as exc:
        wire.evaluate(Action.PROCESS)
    assert exc.value.code is AccessFailure.RESOURCE_MASKED
    # Match the existing per-action contract, do not add authorization by
    # copying a source policy from the first version to the second.
    assert [r.policy_version for r in wire.evaluate(Action.EXPORT)] == [1, 2]
    assert [path for path, _ in wire.calls] == [RPC, RPC]


def test_one_source_keeps_existing_signed_transport(monkeypatch):
    wire = RightsWire(monkeypatch, sources=_rows()[:1])
    assert wire.evaluate()[0].policy_version == 1
    assert [path for path, _ in wire.calls] == [LEGACY]
