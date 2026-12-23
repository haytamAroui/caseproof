"""Network-free release gates through the signed host composition and real HTTP routes.

Only dossier storage/identity, the host's records of consent and the remote provider
are fixtures. This is not a real Supabase login, paid call, OCR run or signature test.
The claims and exhibits are invented; the test never reads API keys from the environment.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Lock
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from application.litigation.content_release import ContentRelease
from application.litigation.dossier_contracts import assess_fidelity
from apps.api import litigation_development_app as development
from apps.api.requesty_legal_review import CHAT_ENDPOINT, DECISION_ENDPOINT, DOSSIER_REQUESTY_DESTINATION
from apps.api.signed_live_composition import signed_dev_app_ports
from tests.test_dossier_journey import assess
from tests.test_luna_multipass_api import MultipassFixtureStore

CASE, BRIEF, SNAP = "case-1", "brief-v1", "1" * 64
NEXT_BRIEF, NEXT_SNAP = "brief-v2", "2" * 64
TOKEN = "signed"  # accepted only by the fixture store
FIRST = "Pièce 1, PDF p. 1 : la dette est de 340 euros."
SECOND = "Pièce 2, PDF p. 1 : le paiement a eu lieu en juin."
SELECTED_EVIDENCE = "Le paiement de juin figure dans le registre B."
UNSELECTED_EVIDENCE = "Registre A : une dette de 340 euros."


def _base(brief: str = BRIEF, snap: str = SNAP) -> str:
    return f"/v2/matters/{CASE}/briefs/{brief}/dossier/snapshots/{snap}/deep-review"


def _headers(snap: str = SNAP) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}", "If-Match": f"snapshot_id:{snap}"}


@dataclass
class Gate:
    env: dict[str, str]
    store: MultipassFixtureStore
    grants: dict[str | None, ContentRelease] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    lock: Lock = field(default_factory=Lock)
    time_out_at_decision: bool = False

    def grant(self, ref: str | None = None) -> None:
        self.grants[ref] = ContentRelease(
            case_id=CASE,
            brief_id=BRIEF,
            snapshot_hash=SNAP,
            destination=DOSSIER_REQUESTY_DESTINATION,
            caller_digest=hashlib.sha256(TOKEN.encode()).hexdigest(),
            expires_at=datetime.now(UTC) + timedelta(seconds=120),
            reference_id=ref,
        )

    def lookup(
        self, bearer: str, case: str, brief: str, snap: str, ref: str | None, destination: str
    ) -> ContentRelease | None:
        assert (bearer, case, destination) == (TOKEN, CASE, DOSSIER_REQUESTY_DESTINATION)
        # Simulate a host which may mistakenly return a v1 grant for v2. The adapter,
        # not just the host, is responsible for binding that grant to the exact revision.
        return self.grants.get(ref)

    def provider(self, key: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
        assert key == self.env["CASEPROOF_REQUESTY_EU_KEY"]
        with self.lock:
            self.calls.append((url, copy.deepcopy(body)))
        if url == CHAT_ENDPOINT:
            paragraphs = json.loads(body["messages"][1]["content"])["paragraphs"]
            claims = [
                {
                    "paragraph_ordinal": i,
                    "exact_quote": p["text"],
                    "invoked_reference_raw": f"Pièce {i}",
                    "claim_kind": "factual",
                }
                for i, p in enumerate(paragraphs, 1)
            ]
            return {"choices": [{"message": {"content": json.dumps({"claims": claims})}}]}
        assert url == DECISION_ENDPOINT
        if self.time_out_at_decision:
            raise TimeoutError("synthetic: dispatched, no response")
        assert "semantic_risk_category" in body["questions"]
        option = next(iter(body["state"]["source_options"]))
        return {
            "answers": {
                q: {"type": "choice", "choice": choice}
                for q, choice in [
                    ("finding", "no_issue_suggested"),
                    ("semantic_risk_category", "none_detected"),
                    ("anchor", option),
                    ("direct_evidence", option),
                ]
            }
        }

    def client(self) -> TestClient:
        ports = signed_dev_app_ports(
            self.env, content_release_lookup=self.lookup, deep_review_post=self.provider
        )
        app = development.create_litigation_development_app(
            publishable_key=self.env["CASEPROOF_DEV_PUBLISHABLE_KEY"], **ports
        )
        return TestClient(app, client=("127.0.0.1", 50000))


@pytest.fixture()
def gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Gate:
    store = MultipassFixtureStore([FIRST, SECOND], ["Révision corrigée : 120 euros."])
    report = store.reports[(BRIEF, SNAP)]
    entries: list[dict[str, Any]] = []
    layers: dict[str, str] = {}
    for i, text in enumerate((UNSELECTED_EVIDENCE, SELECTED_EVIDENCE), 1):
        output = io.BytesIO()
        pdf = Canvas(output, invariant=True)
        pdf.drawString(40, 750, text)
        pdf.save()
        version = f"version-{i}"
        pages = PdfReader(io.BytesIO(output.getvalue())).pages
        layers[version] = pages[0].extract_text().strip()
        report["sources"].append(
            {
                "role": "exhibit",
                "document_id": f"exhibit-{i}",
                "version_id": version,
                "filename": f"piece-{i}.pdf",
                "page_count": len(pages),
                "sha256": hashlib.sha256(output.getvalue()).hexdigest(),
            }
        )
        entries.append({"label": "piece", "number": str(i), "source_version_id": version, "pages": []})
    # Never invent a reference ID, matching Word span, page mapping or PDF digest in
    # order to make a positive gate pass. Use the same functions as DossierStore.load.
    findings = assess(
        store.raw_by_brief[BRIEF],
        report["sources"],
        {"payload": {"inventory_complete": True, "entries": entries}},
    )["findings"]
    assert len(findings) == 2
    for finding in findings:
        finding.update(
            quoted_text=None, translation_review_required=False, visual_assessment={"state": "not_assessed"}
        )
        assess_fidelity(finding, {"layer_text": layers[finding["version_id"]]})
    report["findings"] = findings
    # Exercise the actual development app & signed host factory, not a bespoke test router.
    monkeypatch.setattr(development, "DossierStore", lambda *args, **kwargs: store)
    env = {
        "CASEPROOF_SIGNED_WORKBENCH_DEV": "YES",
        "CASEPROOF_DEV_PUBLISHABLE_KEY": "sb_publishable_release_gate_fixture",
        "CASEPROOF_LUNA_DEEP_REVIEW": "signed-local-v1",
        "CASEPROOF_LUNA_LEDGER_PATH": str(tmp_path / "ledger.sqlite3"),
        "CASEPROOF_LUNA_LEDGER_FERNET_KEY": Fernet.generate_key().decode("ascii"),
        "CASEPROOF_REQUESTY_EU_KEY": "fixture-no-network",
    }
    return Gate(env, store)


def _queue(client: TestClient, brief: str = BRIEF, snap: str = SNAP) -> dict[str, Any]:
    response = client.post(
        _base(brief, snap) + "/luna-queue", headers=_headers(snap), json={"enable_pass2": False}
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_signed_gate_requires_actual_matching_grant_and_current_revision(gate: Gate) -> None:
    with gate.client() as client:
        denied = _queue(client)
        assert denied["unavailable_reason"] == "authorization_missing"
        assert denied["metrics"]["budget_calls_used_total"] == 0
        assert not gate.calls
        gate.grant()
        assert len(_queue(client)["claims"]) == 2  # a denied probe must not poison an authorized run
        assert len(gate.calls) == 1
        gate.store.current = NEXT_BRIEF
        stale_request = client.post(_base() + "/luna-queue", headers=_headers(), json={"enable_pass2": False})
        assert stale_request.status_code == 412
        denied = _queue(client, NEXT_BRIEF, NEXT_SNAP)
        assert denied["unavailable_reason"] == "authorization_missing"
        assert denied["metrics"]["budget_calls_used_total"] == 0
        assert denied["coverage"]["analyzed_by_luna_count"] == 0
        assert len(gate.calls) == 1


def test_signed_gate_one_extraction_per_revision_even_across_two_hosts(gate: Gate) -> None:
    gate.grant()
    start = Barrier(2)
    with gate.client() as first, gate.client() as second:

        def run(client: TestClient) -> dict[str, Any]:
            start.wait(timeout=10)
            return _queue(client)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(run, [first, second]))
        assert any(len(result["claims"]) == 2 for result in responses)
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT]
    # A newly constructed host must replay the authorized stored result and the
    # original call count; a changed option is not a new implied authorization.
    with gate.client() as restarted:
        replay = _queue(restarted)
        assert replay["idempotent_replay"] is True
        assert {r["exact_quote"] for r in replay["claims"]} == {FIRST, SECOND}
        assert replay["metrics"]["budget_calls_used_total"] == 1
        changed = restarted.post(_base() + "/luna-queue", headers=_headers(), json={"enable_pass2": True})
        assert changed.status_code in {200, 409, 412}
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT]


def test_signed_gate_only_selected_claim_and_its_source_reach_decision(gate: Gate) -> None:
    gate.grant()
    frozen = copy.deepcopy(gate.store.reports[(BRIEF, SNAP)])
    with gate.client() as client:
        rows = _queue(client)["claims"]
        selected = next(row for row in rows if row["exact_quote"] == SECOND)
        assert selected["decision1_eligibility"] == "eligible_on_selection"
        qid = selected["queue_item_id"]
        endpoint = _base() + f"/claims/{qid}/model-advisory"
        # The selection-specific grant alone cannot revive revoked analysis consent.
        gate.grant(qid)
        del gate.grants[None]
        refused = client.post(endpoint, headers=_headers(), json={})
        assert refused.status_code in {403, 404, 409, 412} or (
            refused.status_code == 200 and refused.json().get("advisory", {}).get("state") == "not_evaluated"
        )
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT]
        gate.grant()
        # A misspelled item is never resolved to the first/same-paragraph candidate.
        unknown = _base() + "/claims/lclaim-" + "0" * 32 + "/model-advisory"
        assert client.post(unknown, headers=_headers(), json={}).status_code in {404, 409, 412, 422}
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT]
        ok = client.post(endpoint, headers=_headers(), json={})
        assert ok.status_code == 200, ok.text
        actual = ok.json()
        assert actual["queue_item_id"] == qid
        assert actual["source_kind"] == "exhibit"
        expected_finding = next(f for f in frozen["findings"] if f["literal"] == "Pièce 2")
        assert actual["reference_id"] == expected_finding["reference_id"]
        assert actual["advisory"]["state"] == "advisory_only"
        assert actual["advisory"]["decision_rubric"] == "legal-finding-v6"
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]
        state = gate.calls[-1][1]["state"]
        assert state["draft_claim"] == SECOND
        assert SELECTED_EVIDENCE in state["source_options"].values()
        disclosed = json.dumps(state, ensure_ascii=False)
        assert FIRST not in disclosed and UNSELECTED_EVIDENCE not in disclosed
        assert gate.store.reports[(BRIEF, SNAP)] == frozen


def test_signed_gate_selected_decision_timeout_cannot_charge_twice(gate: Gate) -> None:
    gate.grant()
    gate.time_out_at_decision = True
    with gate.client() as first:
        selected = next(row for row in _queue(first)["claims"] if row["exact_quote"] == SECOND)
        qid = selected["queue_item_id"]
        gate.grant(qid)
        endpoint = _base() + f"/claims/{qid}/model-advisory"
        first_result = first.post(endpoint, headers=_headers(), json={})
        assert first_result.status_code in {200, 409, 502, 503, 504}
        if first_result.status_code == 200:
            assert first_result.json()["advisory"]["state"] == "not_evaluated"
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]
    # The remote provider might have processed the call. A refresh/new worker is
    # not explicit approval for a second dispatch, even if it would now succeed.
    gate.time_out_at_decision = False
    with gate.client() as restarted:
        repeated = restarted.post(endpoint, headers=_headers(), json={})
        assert repeated.status_code in {200, 409, 502, 503, 504}
        if repeated.status_code == 200:
            assert repeated.json()["advisory"]["state"] == "not_evaluated"
        assert [url for url, _ in gate.calls] == [CHAT_ENDPOINT, DECISION_ENDPOINT]
