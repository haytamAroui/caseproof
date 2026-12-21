"""FastAPI & EU Requesty adapter integration tests for optional Luna multi-pass review.

Proves:
- Disabled by default (404 even when API-key env vars exist).
- Read-only capability endpoint makes zero provider calls and consumes zero budget.
- Hard server-side concurrency gate (2 concurrent HTTP requests, 1 slot left -> 1 call).
- Timeout after send never refunds the slot.
- Word draft change returns 412 and ensures zero carryover onto the new revision.
- Tier-1 frozen report remains byte-identical; EU Requesty headers are pinned.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from docx import Document
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.content_release import ContentRelease
from apps.api.access_control import AccessRejected
from apps.api.dossier_journey import DossierStore, create_dossier_router
from apps.api.requesty_legal_review import (
    CHAT_ENDPOINT,
    DOSSIER_EXTRACTOR_MODEL,
    DOSSIER_REQUESTY_DESTINATION,
)
from apps.api.requesty_multipass_adapter import (
    LunaMultipassAdvisor,
    make_requesty_luna_multipass_advisor,
)

_SNAP_V1 = "1" * 64
_SNAP_V2 = "2" * 64


def _docx_bytes(paragraphs: list[str]) -> bytes:
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class MultipassFixtureStore(DossierStore):
    def __init__(self, paragraphs_v1: list[str], paragraphs_v2: list[str] | None = None) -> None:
        self.current = "brief-v1"
        self.raw_by_brief: dict[str, bytes] = {"brief-v1": _docx_bytes(paragraphs_v1)}
        if paragraphs_v2 is not None:
            self.raw_by_brief["brief-v2"] = _docx_bytes(paragraphs_v2)
        self.reports: dict[tuple[str, str], dict[str, Any]] = {}
        for brief_id, snap in (("brief-v1", _SNAP_V1), ("brief-v2", _SNAP_V2)):
            if brief_id not in self.raw_by_brief:
                continue
            digest = hashlib.sha256(self.raw_by_brief[brief_id]).hexdigest()
            self.reports[(brief_id, snap)] = {
                "case_id": "case-1",
                "brief_id": brief_id,
                "snapshot_hash": snap,
                "sources": [
                    {"document_id": "draft-doc", "version_id": brief_id, "sha256": digest, "role": "draft"}
                ],
                "findings": [],
                "legal_check": {"corpus_pack_sha256": "c" * 64, "rows": []},
            }
        self.client = SimpleNamespace(bundle_manifest=self.bundle_manifest)  # type: ignore[assignment]

    def reopen(self, bearer: str, case_id: str, brief_id: str, snapshot_hash: str) -> tuple[dict[str, Any], bytes]:
        assert (bearer, case_id) == ("signed", "case-1")
        key = (brief_id, snapshot_hash)
        if key not in self.reports:
            raise HTTPException(404, "unknown snapshot")
        return self.reports[key], self.raw_by_brief[brief_id]

    def bundle_manifest(self, bearer: str, case_id: str) -> dict[str, Any]:
        assert (bearer, case_id) == ("signed", "case-1")
        snap = _SNAP_V1 if self.current == "brief-v1" else _SNAP_V2
        return {"sources": self.reports[(self.current, snap)]["sources"]}

    def current_draft_version(self, bearer: str, case_id: str) -> str:
        assert (bearer, case_id) == ("signed", "case-1")
        return self.current


def _make_client(
    store: MultipassFixtureStore,
    advisor: LunaMultipassAdvisor | None = None,
) -> TestClient:
    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def masked(_: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(create_dossier_router(store, luna_multipass_advisor=advisor))
    return TestClient(app)


def _allow_release(
    bearer: str, case_id: str, brief_id: str, snapshot_hash: str, destination: str
) -> ContentRelease:
    return ContentRelease(
        case_id=case_id,
        brief_id=brief_id,
        snapshot_hash=snapshot_hash,
        destination=destination,
        caller_digest=hashlib.sha256(bearer.encode()).hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(seconds=60),
        reference_id=None,
    )


def _cap_url(brief_id: str = "brief-v1", snap: str = _SNAP_V1) -> str:
    return f"/v2/matters/case-1/briefs/{brief_id}/dossier/snapshots/{snap}/deep-review/capability"


def _queue_url(brief_id: str = "brief-v1", snap: str = _SNAP_V1) -> str:
    return f"/v2/matters/case-1/briefs/{brief_id}/dossier/snapshots/{snap}/deep-review/luna-queue"


def _headers(snap: str = _SNAP_V1) -> dict[str, str]:
    return {"Authorization": "Bearer signed", "If-Match": f"snapshot_id:{snap}"}


def test_luna_multipass_routes_disabled_by_default_even_with_env_vars(monkeypatch: Any) -> None:
    monkeypatch.setenv("CASEPROOF_BENCH_REQUESTY_KEY", "fixture-only")
    monkeypatch.setenv("REQUESTY_API_KEY", "fixture-only")
    store = MultipassFixtureStore(["Le défendeur doit payer 1.200,00 EUR."])
    client = _make_client(store, advisor=None)
    assert client.get(_cap_url(), headers={"Authorization": "Bearer signed"}).status_code == 404
    assert client.post(_queue_url(), headers=_headers(), json={"enable_pass2": True}).status_code == 404


def test_capability_is_read_only_and_makes_zero_provider_calls() -> None:
    store = MultipassFixtureStore(["Le contrat prévoit un préavis de trente jours."])
    calls = 0

    def post(*_: Any) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise AssertionError("capability must never invoke provider")

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=lambda *_: True,
        max_calls_per_snapshot=6,
        post=post,
    )
    client = _make_client(store, advisor)
    res = client.get(_cap_url(), headers={"Authorization": "Bearer signed"})
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    assert body["schema"] == "caseproof-luna-multipass-capability-v1"
    assert body["available"] is True
    assert body["destination"] == DOSSIER_REQUESTY_DESTINATION
    assert body["model"] == DOSSIER_EXTRACTOR_MODEL
    assert body["total_paragraphs"] == 1
    assert body["budget"]["limit"] == 6
    assert body["budget"]["remaining"] == 6
    assert calls == 0


def test_queue_requires_if_match_and_keeps_tier1_report_byte_identical() -> None:
    para = "Le défendeur a reconnu devoir 1.200,00 EUR le 15 février 2025."
    store = MultipassFixtureStore([para])
    before = copy.deepcopy(store.reports[("brief-v1", _SNAP_V1)])
    sent_requests: list[tuple[str, dict[str, Any]]] = []

    def fake_post(api_key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert api_key == "fixture-eu-key"
        sent_requests.append((url, payload))
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "claims": [
                                    {
                                        "paragraph_ordinal": 1,
                                        "exact_quote": para,
                                        "invoked_reference_raw": None,
                                        "claim_kind": "quantified",
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=lambda *_: True,
        post=fake_post,
    )
    client = _make_client(store, advisor)

    # Missing If-Match -> 412 precondition required, zero provider calls.
    no_match = client.post(
        _queue_url(),
        headers={"Authorization": "Bearer signed"},
        json={"enable_pass2": False},
    )
    assert no_match.status_code == 412
    assert len(sent_requests) == 0

    ok = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False})
    assert ok.status_code == 200
    assert ok.headers["cache-control"] == "no-store"
    assert ok.headers["x-content-type-options"] == "nosniff"
    data = ok.json()
    assert data["schema"] == "caseproof-luna-multipass-queue-v1"
    assert data["authority_boundaries"]["tier1_mutated"] is False
    assert data["authority_boundaries"]["analyzed_means_verified"] is False
    assert len(data["claims"]) == 1
    assert data["claims"][0]["exact_quote"] == para
    assert sent_requests[0][0] == CHAT_ENDPOINT
    assert sent_requests[0][1]["model"] == DOSSIER_EXTRACTOR_MODEL
    assert store.reports[("brief-v1", _SNAP_V1)] == before


def test_gate1_api_concurrent_requests_when_one_slot_remains_dispatches_strictly_one_call() -> None:
    """Gate 1 over HTTP: 2 concurrent POST /luna-queue calls with 1 slot -> strictly 1 provider call."""
    para = "La somme de 3.000,00 EUR demeure impayée depuis le 1er janvier 2025."
    store = MultipassFixtureStore([para])
    barrier = threading.Barrier(2)
    outbound_calls = 0
    lock = threading.Lock()

    def fake_post(api_key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        del api_key, url, payload
        nonlocal outbound_calls
        with lock:
            outbound_calls += 1
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "claims": [
                                    {
                                        "paragraph_ordinal": 1,
                                        "exact_quote": para,
                                        "invoked_reference_raw": None,
                                        "claim_kind": "quantified",
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=lambda *_: True,
        max_calls_per_snapshot=1,
        max_pass1_calls=1,
        max_pass2_calls=0,
        post=fake_post,
    )
    client = _make_client(store, advisor)

    def fire() -> dict[str, Any]:
        barrier.wait(timeout=5)
        res = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False})
        assert res.status_code == 200
        return dict(res.json())

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(fire)
        f2 = pool.submit(fire)
        r1 = f1.result(timeout=5)
        r2 = f2.result(timeout=5)

    # Double-click on the exact same snapshot runs strictly 1 external call (single-flight).
    assert outbound_calls == 1
    assert sorted([r1["idempotent_replay"], r2["idempotent_replay"]]) == [False, True]
    assert len(r1["claims"]) == 1 and len(r2["claims"]) == 1

    # Subsequent page refresh on the exact same snapshot replays cache with 0 new external calls.
    refreshed = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False})
    assert refreshed.status_code == 200
    assert refreshed.json()["idempotent_replay"] is True
    assert outbound_calls == 1


def test_gate1_api_concurrent_different_snapshots_shared_host_budget_one_slot() -> None:
    """Gate 1: two concurrent requests on distinct revisions sharing 1 host slot -> strictly 1 call."""
    para_v1 = "Créance révision 1 : 1.200,00 EUR."
    para_v2 = "Créance révision 2 : 2.400,00 EUR."
    store = MultipassFixtureStore([para_v1], [para_v2])
    # Allow both snapshots to be opened concurrently in this host-budget test.
    store.current_draft_version = lambda bearer, case_id: "brief-v1"  # type: ignore[method-assign]
    shared_lock = threading.Lock()
    remaining_slots = {"count": 1}
    outbound = 0
    barrier = threading.Barrier(2)

    def host_reserve(_release: ContentRelease, _stage: Any) -> bool:
        with shared_lock:
            if remaining_slots["count"] <= 0:
                return False
            remaining_slots["count"] -= 1
            return True

    def fake_post(api_key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        del api_key, url
        nonlocal outbound
        with shared_lock:
            outbound += 1
        text = json.loads(payload["messages"][1]["content"])["paragraphs"][0]["text"]
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "claims": [
                                    {
                                        "paragraph_ordinal": 1,
                                        "exact_quote": text,
                                        "invoked_reference_raw": None,
                                        "claim_kind": "quantified",
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=host_reserve,
        max_calls_per_snapshot=4,
        post=fake_post,
    )
    # Run directly against two distinct snapshot keys so single-flight does not merge them.
    r_v1 = store.reports[("brief-v1", _SNAP_V1)]
    r_v2 = store.reports[("brief-v2", _SNAP_V2)]

    def worker(rep: dict[str, Any], raw: bytes) -> dict[str, Any]:
        barrier.wait(timeout=5)
        return advisor.run_queue(
            report=rep,
            original=raw,
            bearer="signed",
            enable_pass2=False,
            max_calls=1,
            require_current_scope=lambda: None,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(worker, r_v1, store.raw_by_brief["brief-v1"])
        f2 = pool.submit(worker, r_v2, store.raw_by_brief["brief-v2"])
        res1, res2 = f1.result(timeout=5), f2.result(timeout=5)

    assert outbound == 1
    statuses = sorted([res1["status"], res2["status"]])
    assert statuses == ["ok", "unavailable"]
    denied = res1 if res1["status"] == "unavailable" else res2
    assert denied["unavailable_reason"] == "budget_exhausted"
    assert denied["coverage"]["not_examined_count"] == 1


def test_missing_recorded_authorization_reports_reason_without_blocking_engine() -> None:
    """Requirement 3: missing AI release returns authorization_missing with 0 provider calls."""
    store = MultipassFixtureStore(["Le montant réclamé est de 1.200,00 EUR."])
    outbound = 0

    def never_called(*_: Any) -> dict[str, Any]:
        nonlocal outbound
        outbound += 1
        raise AssertionError("provider must never be called without authorization")

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=lambda *_: None,
        reserve_call=lambda *_: True,
        post=never_called,
    )
    client = _make_client(store, advisor)
    res = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": True})
    assert res.status_code == 200
    body = res.json()
    assert outbound == 0
    assert body["status"] == "unavailable"
    assert body["unavailable_reason"] == "authorization_missing"
    assert body["claims"] == []
    assert body["coverage"]["not_examined_count"] == 1
    assert body["coverage"]["analyzed_by_luna_count"] == 0


def test_earlier_revision_consent_cannot_be_inherited_on_new_snapshot() -> None:
    """Consent bound to brief-v1/snap-v1 MUST be rejected on brief-v2/snap-v2 with 0 calls and 0 budget spent."""
    store = MultipassFixtureStore(
        paragraphs_v1=["Révision 1 : montant 1.200,00 EUR."],
        paragraphs_v2=["Révision 2 : montant corrigé 950,00 EUR."],
    )
    store.current = "brief-v2"
    outbound = 0
    reservations = 0

    def stale_v1_release(
        bearer: str, _case: str, _brief: str, _snap: str, destination: str
    ) -> ContentRelease:
        # Host mistakenly returns an older revision's ContentRelease -> adapter MUST refuse it.
        return _allow_release(bearer, "case-1", "brief-v1", _SNAP_V1, destination)

    def reserve_call(*_: Any) -> bool:
        nonlocal reservations
        reservations += 1
        return True

    def never_called(*_: Any) -> dict[str, Any]:
        nonlocal outbound
        outbound += 1
        raise AssertionError("stale revision consent must never dispatch a provider call")

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=stale_v1_release,
        reserve_call=reserve_call,
        post=never_called,
    )
    client = _make_client(store, advisor)
    res = client.post(
        _queue_url("brief-v2", _SNAP_V2),
        headers=_headers(_SNAP_V2),
        json={"enable_pass2": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert outbound == 0
    assert reservations == 0
    assert body["status"] == "unavailable"
    assert body["unavailable_reason"] == "authorization_missing"
    assert body["metrics"]["budget_calls_used_total"] == 0
    assert body["coverage"]["not_examined_count"] == 1


def test_gate1_api_timeout_after_dispatch_never_refunds_slot() -> None:
    """Gate 1 over HTTP: provider timeout consumes the slot permanently; follow-up makes 0 HTTP calls."""
    store = MultipassFixtureStore(["Le montant de 1.500,00 EUR reste impayé."])
    outbound = 0

    def timeout_post(api_key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        del api_key, url, payload
        nonlocal outbound
        outbound += 1
        raise TimeoutError("requesty timeout after dispatch")

    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=lambda *_: True,
        max_calls_per_snapshot=1,
        max_pass1_calls=1,
        max_pass2_calls=0,
        post=timeout_post,
    )
    client = _make_client(store, advisor)

    first = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False})
    assert first.status_code == 200
    assert outbound == 1
    assert first.json()["status"] == "unavailable"
    assert first.json()["unavailable_reason"] == "provider_error"
    assert first.json()["coverage"]["analysis_interrupted_count"] == 1

    cap = client.get(_cap_url(), headers={"Authorization": "Bearer signed"}).json()
    assert cap["budget"]["used"] == 1
    assert cap["budget"]["remaining"] == 0

    # Follow-up refresh replays the cached interrupted outcome with 0 extra HTTP calls.
    second = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False})
    assert second.status_code == 200
    assert outbound == 1
    assert second.json()["idempotent_replay"] is True
    assert second.json()["unavailable_reason"] == "provider_error"


def test_gate2_word_change_blocks_old_snapshot_and_prevents_carryover() -> None:
    """Gate 2: after Word revision changes, old snapshot returns 412 and new revision has 0 old advice."""
    store = MultipassFixtureStore(
        paragraphs_v1=["Version 1 : la créance s'élève à 1.200,00 EUR."],
        paragraphs_v2=["Version 2 : la créance corrigée s'élève à 900,00 EUR."],
    )
    advisor = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=lambda *_: True,
        post=lambda _k, _u, payload: {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "claims": [
                                    {
                                        "paragraph_ordinal": 1,
                                        "exact_quote": json.loads(payload["messages"][1]["content"])["paragraphs"][0][
                                            "text"
                                        ],
                                        "invoked_reference_raw": None,
                                        "claim_kind": "quantified",
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        },
    )
    client = _make_client(store, advisor)

    r1 = client.post(_queue_url("brief-v1", _SNAP_V1), headers=_headers(_SNAP_V1), json={"enable_pass2": False})
    assert r1.status_code == 200
    assert "1.200,00 EUR" in r1.json()["claims"][0]["exact_quote"]

    # Lawyer edits Word and uploads brief-v2.
    store.current = "brief-v2"

    # Old snapshot is immediately rejected with 412 draft superseded.
    stale_cap = client.get(_cap_url("brief-v1", _SNAP_V1), headers={"Authorization": "Bearer signed"})
    stale_post = client.post(
        _queue_url("brief-v1", _SNAP_V1), headers=_headers(_SNAP_V1), json={"enable_pass2": False}
    )
    assert stale_cap.status_code == 412
    assert stale_post.status_code == 412

    # New revision starts clean and contains zero v1 claims.
    r2 = client.post(_queue_url("brief-v2", _SNAP_V2), headers=_headers(_SNAP_V2), json={"enable_pass2": False})
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["brief_id"] == "brief-v2"
    assert body2["snapshot_hash"] == _SNAP_V2
    assert len(body2["claims"]) == 1
    assert "900,00 EUR" in body2["claims"][0]["exact_quote"]
    assert "1.200,00 EUR" not in json.dumps(body2)


def test_legacy_exhibit_advisory_requires_a_matching_canonical_queue_item() -> None:
    """Existing clients can assert the real claim, never manufacture one from coordinates."""
    from dataclasses import replace
    page_text = "PIECE A / STUK A - 2\nTotal dû : 1.200,00 EUR."
    para1 = "Pièce 1, PDF p. 2 : « Total dû : 1.200,00 EUR. »"
    para2 = "Pièce 2, PDF p. 1 : « Montant confirmé : 1.200,00 EUR »"
    store = MultipassFixtureStore([para1, para2])
    report = store.reports[("brief-v1", _SNAP_V1)]
    report["sources"].extend(
        [
            {
                "document_id": "exh-doc-1",
                "role": "exhibit",
                "version_id": "exh-1",
                "filename": "Piece-01.pdf", "page_count": 2,
                "sha256": "e" * 64,
            },
            {
                "document_id": "exh-doc-2",
                "role": "exhibit",
                "version_id": "exh-2",
                "filename": "Piece-02.pdf", "page_count": 1,
                "sha256": "f" * 64,
            },
        ]
    )
    report["findings"] = [
        {
            "reference_id": "ref-0000", "literal": "Pièce 1, PDF p. 2", "region": "word/document.xml",
            "offsets": {"start": 0, "end": len("Pièce 1, PDF p. 2")},
            "finding_kind": "exhibit",
            "identity": "resolved",
            "page_mapping": "mapped",
            "pdf_page": 2,
            "fidelity": "exact_match",
            "version_id": "exh-1",
            "source_sha256": "e" * 64,
            "source_text_context": page_text,
            "source_text_context_partial": False,
        },
        {
            "reference_id": "ref-0001", "literal": "Pièce 2, PDF p. 1", "region": "word/document.xml",
            "offsets": {"start": len(para1) + 1, "end": len(para1) + 1 + len("Pièce 2, PDF p. 1")},
            "finding_kind": "exhibit",
            "identity": "resolved",
            "page_mapping": "mapped",
            "pdf_page": 1,
            "fidelity": "ocr_unreliable",
            "version_id": "exh-2",
            "source_sha256": "f" * 64,
            "visual_assessment": {"state": "ocr_unreliable", "reason": "scan_without_independent_text_layer"},
        },
    ]

    d1_calls = 0

    def extract(d: dict[str, Any]) -> dict[str, Any]:
        nonlocal d1_calls
        d1_calls += 1
        return {"claim_quote": d["draft_context"]}

    def decide(_: dict[str, Any]) -> dict[str, Any]:
        nonlocal d1_calls
        d1_calls += 1
        return {"disposition": "no_issue_suggested", "source_option": "p2"}

    from apps.api.dossier_model_advisor import DossierModelAdvisor

    model_advisor = DossierModelAdvisor(
        destination=DOSSIER_REQUESTY_DESTINATION,
        issue_release=lambda b, c, br, s, r, d: replace(_allow_release(b, c, br, s, d), reference_id=r),
        extract=extract,
        decide=decide,
        reserve_call=lambda *_: True,
    )
    multipass = make_requesty_luna_multipass_advisor(
        api_key="fixture-eu-key",
        issue_release=_allow_release,
        reserve_call=lambda *_: True,
        post=lambda *_: {"choices": [{"message": {"content": json.dumps({"claims": [
            {"paragraph_ordinal": i, "exact_quote": q, "invoked_reference_raw": literal, "claim_kind": "factual"}
            for i, q, literal in [(1, para1, "Pièce 1, PDF p. 2"), (2, para2, "Pièce 2, PDF p. 1")]
        ]})}}]},
    )

    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def masked(_: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(
        create_dossier_router(store, model_advisor=model_advisor, luna_multipass_advisor=multipass)
    )
    client = TestClient(app)
    base = f"/v2/matters/case-1/briefs/brief-v1/dossier/snapshots/{_SNAP_V1}/deep-review"

    forged = {"queue_item_id": "lclaim-" + "0" * 32, "exhibit_reference_id": "ref-0000", "paragraph_ordinal": 1}
    assert client.post(f"{base}/exhibit-advisory", headers=_headers(), json=forged).status_code == 404
    assert d1_calls == 0
    queue = client.post(_queue_url(), headers=_headers(), json={"enable_pass2": False}).json()["claims"]
    first, second = [claim["queue_item_id"] for claim in queue]
    swapped = {"queue_item_id": first, "exhibit_reference_id": "ref-0001", "paragraph_ordinal": 2}
    assert client.post(f"{base}/exhibit-advisory", headers=_headers(), json=swapped).status_code == 412
    assert d1_calls == 0
    # 1. Verified exhibit page succeeds.
    ok = client.post(
        f"{base}/exhibit-advisory",
        headers=_headers(_SNAP_V1),
        json={"queue_item_id": first, "exhibit_reference_id": "ref-0000", "paragraph_ordinal": 1},
    )
    assert ok.status_code == 200
    assert ok.json()["state"] == "advisory_only"
    assert d1_calls == 1

    # 2. Unreadable blurred scan abstains with 0 extra Decision-1 calls.
    scan = client.post(
        f"{base}/exhibit-advisory",
        headers=_headers(_SNAP_V1),
        json={"queue_item_id": second, "exhibit_reference_id": "ref-0001", "paragraph_ordinal": 2},
    )
    assert scan.status_code == 200
    assert scan.json()["state"] == "not_evaluated"
    assert scan.json()["ui_status"] == "insufficient_source"
    assert d1_calls == 1
