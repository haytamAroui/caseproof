"""Comprehensive PR #289 tests: scalable processing, priority OCR, cache & quality gate."""

from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from application.capacity_envelope import (
    CAPACITY_POLICY,
    MAX_SNAPSHOT_VISUAL_CROP_BYTES,
    MAX_TOTAL_DOSSIER_PAGES,
)
from application.extraction.contracts import ExtractionError, Scope
from application.extraction.journal import MemoryJournal
from application.litigation.content_release import ContentRelease
from application.litigation.dossier_contracts import assess_fidelity
from application.litigation.exhibit_claim_review import run_exhibit_claim_decision1
from application.litigation.luna_multipass_orchestrator import (
    IndexedParagraph,
    resolve_claim_tier1_context,
)
from application.litigation.ocr_cache import InMemoryOCRPageCache, OCRCacheKey
from application.litigation.ocr_quality_gate import assess_ocr_passage_quality
from application.litigation.regional_fidelity import select_visual_assessment
from application.runtime.pages import PageCoordinator, PageInput, PagePlan, prioritize_page_inputs
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import DossierStore, _budget_snapshot_crops, create_dossier_router
from apps.api.signed_ocr_cache import SignedSupabaseOCRCache
from apps.api.signed_page_jobs import SignedPageJobs, compute_page_job_progress
from apps.ocr_worker.server import TOKEN_HEADER, create_ocr_worker_app
from apps.worker import signed_page_worker as worker_module
from infrastructure.parsers.pdf_ocr import OCRPage, OCRWord
from infrastructure.parsers.remote_ocr_client import RemotePDFOCR, slice_single_pdf_page
from packages.evidence_kernel.domain.source_versions import SourceVersion

_SHA = "a" * 64
_SNAP = "b" * 64
_DEST = "Requesty EU / Azure France Central"
_WORKER_TOKEN = "w" * 40


def _make_pdf(pages: int = 3) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _reliable_scan_page(
    *,
    sha: str = _SHA,
    page_number: int = 1,
    words: list[str] | None = None,
    scores: list[str] | None = None,
    complete: bool = True,
    edit_candidate: bool = False,
    bbox: list[int] | None = None,
    crop_b64: str | None = None,
) -> dict[str, Any]:
    tokens = words or ["Facture", "numero", "2026", "montant", "paye", "Belgique"]
    confs = scores or ["96.0"] * len(tokens)
    regions: list[dict[str, Any]] = []
    pos = 0
    for idx, (tok, conf) in enumerate(zip(tokens, confs, strict=True)):
        region: dict[str, Any] = {
            "region_id": hashlib.sha256(f"{sha}:{page_number}:{idx}:{tok}".encode()).hexdigest(),
            "original_sha256": sha,
            "representation_id": f"rep-{sha[:8]}-{page_number}",
            "page_number": page_number,
            "text_start": pos,
            "text_end": pos + len(tok),
            "bbox": bbox if bbox is not None else [10 + idx * 15, 20, 22 + idx * 15, 40],
            "image_size": [1000, 1400],
            "extracted_text": "",
            "visual_text": tok,
            "state": "representation_conflict" if edit_candidate and idx == 0 else "not_assessed",
            "reason": "scan_without_independent_text_layer",
            "edit_candidate": edit_candidate and idx == 0,
            "quality": {"ocr_min_score": conf, "text_agreement": False, "probability": None},
            "crop_sha256": hashlib.sha256(b"png").hexdigest(),
            "crop_base64": crop_b64 if crop_b64 is not None else base64.b64encode(b"png").decode(),
        }
        regions.append(region)
        pos += len(tok) + 1
    return {
        "schema": "caseproof.visual-page.v2",
        "original_sha256": sha,
        "page_number": page_number,
        "representation_id": f"rep-{sha[:8]}-{page_number}",
        "layer_text": "",
        "visual_text": " ".join(tokens),
        "regions": regions,
        "page_context": {
            "region_id": hashlib.sha256(f"ctx-{sha}-{page_number}".encode()).hexdigest(),
            "original_sha256": sha,
            "representation_id": f"rep-{sha[:8]}-{page_number}",
            "page_number": page_number,
            "visual_text": " ".join(tokens),
            "state": "ocr_unreliable",
            "reason": "page_context_only_no_text_layer",
            "anchor_scope": "page_context_only",
            "crop_sha256": hashlib.sha256(b"png").hexdigest(),
            "crop_base64": base64.b64encode(b"png").decode(),
        },
        "processed_words": len(tokens) if complete else len(tokens) - 1,
        "total_words": len(tokens),
        "complete": complete,
        "vector_geometry_supported": True,
    }


def _release(reference_id: str | None = None) -> ContentRelease:
    return ContentRelease(
        case_id="case-1",
        brief_id="brief-1",
        snapshot_hash=_SNAP,
        destination=_DEST,
        caller_digest=hashlib.sha256(b"signed").hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(seconds=60),
        reference_id=reference_id,
    )


def test_page_plan_supports_1000_pages_and_prioritizes_cited_pages() -> None:
    # Use 4 distinct version_ids of 250 pages each for unique (version_id, pdf_page)
    pages = tuple(
        PageInput(f"v{(i // 250) + 1}", _SHA, (i % 250) + 1, cited=(i in (749, 999)))
        for i in range(MAX_TOTAL_DOSSIER_PAGES)
    )
    ordered = prioritize_page_inputs(pages)
    assert ordered[0].cited and ordered[1].cited
    assert not ordered[2].cited
    plan = PagePlan(pages, "engine-v2", concurrency=4)
    assert len(plan.pages) == 1_000
    with pytest.raises(ExtractionError):
        PagePlan(pages + (PageInput("v5", _SHA, 1),), "engine-v2", concurrency=4)
    with pytest.raises(ExtractionError):
        PagePlan(pages[:2], "engine-v2", concurrency=5)

    # Interruption & resume across a 1,000-page plan runs cited pages first with no duplicate work.
    journal = MemoryJournal()
    scope = Scope(uuid4(), uuid4())
    seen: list[tuple[str, int]] = []
    cancelled = {"flag": False}

    def work(page: PageInput) -> dict[str, Any]:
        seen.append((page.version_id, page.pdf_page))
        if len(seen) == 2:
            cancelled["flag"] = True
        return {"artifact_sha256": "c" * 64, "uncertain": False}

    first = PageCoordinator(journal, authorize=lambda: None, cancelled=lambda: cancelled["flag"])
    with pytest.raises(ExtractionError, match="page_job_cancelled"):
        first.run(scope, "run-1000", PagePlan(pages, "engine-v2", concurrency=1), work)
    assert seen == [("v3", 250), ("v4", 250)]

    cancelled["flag"] = False
    resumed = PageCoordinator(journal, authorize=lambda: None, cancelled=lambda: False)
    result = resumed.run(
        scope,
        "run-1000",
        PagePlan(pages, "engine-v2", concurrency=1),
        lambda p: (seen.append((p.version_id, p.pdf_page)), {"artifact_sha256": "c" * 64, "uncertain": False})[1],
    )
    assert result["completed"] == 1_000 and result["coverage_complete"] is True
    assert seen.count(("v3", 250)) == 1


def test_signed_page_worker_prioritizes_cited_caches_ocr_and_bounds_workers(monkeypatch: Any) -> None:
    pdf = _make_pdf(3)
    sha = hashlib.sha256(pdf).hexdigest()
    state: dict[str, Any] = {"results": {}, "state": "queued", "lease": None, "claims": 0}
    manifest_store: dict[str, Any] = {}
    lock = threading.Lock()
    ocr_calls: list[int] = []
    active = {"now": 0, "peak": 0}

    class Jobs(SignedPageJobs):
        def __init__(self) -> None:
            super().__init__(SimpleNamespace(), "dedicated-synthetic-worker-secret-2026")
            self.dossier = SimpleNamespace(
                rpc=lambda *_: {"bundle_signature": "s" * 64},
                sources=lambda *_, **__: (
                    [{"document_id": "d1", "version_id": "v1", "role": "exhibit", "media_type": "application/pdf", "sha256": sha}],
                    {"v1": pdf},
                ),
            )

        def call(self, bearer: str, case: str, request: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
            with lock:
                if action == "enqueue":
                    manifest_store["manifest"] = data["manifest"]  # type: ignore[index]
                    manifest_store["hash"] = data["manifest_hash"]  # type: ignore[index]
                elif action == "claim":
                    state["claims"] += 1
                    state["lease"] = f"lease-{state['claims']}"
                    state["state"] = "running"
                    return {"lease_token": state["lease"], "org_id": "org-a", "actor_id": "actor-1"}
                elif action == "put":
                    assert data is not None
                    state["results"][data["page_key"]] = {
                        "serialized": data["serialized"],
                        "artifact_hash": data["artifact_hash"],
                    }
                elif action == "page":
                    assert data is not None
                    return state["results"][data["page_key"]]
                elif action == "finish":
                    state["state"] = "succeeded"
                elif action == "yield":
                    state["state"] = "queued"
                return {
                    "request_id": request,
                    "actor_id": "actor-1",
                    "org_id": "org-a",
                    "state": state["state"],
                    "manifest": manifest_store["manifest"],
                    "manifest_hash": manifest_store["hash"],
                    "results": [{"page_key": k} for k in state["results"]],
                }

    class FakeOCR:
        def recognize(self, source: SourceVersion, *, page_number: int, languages: tuple[str, ...]) -> OCRPage:
            del languages
            with lock:
                ocr_calls.append(page_number)
                active["now"] += 1
                active["peak"] = max(active["peak"], active["now"])
            time.sleep(0.01)
            with lock:
                active["now"] -= 1
            return OCRPage(
                source_document_id=source.document_id,
                source_version_id=source.version_id,
                original_sha256=source.sha256_hex,
                page_number=page_number,
                image_sha256="d" * 64,
                image_width_px=200,
                image_height_px=200,
                image_dpi=150,
                content="Test OCR text",
                words=(OCRWord("Test", 10, 10, 20, 12, "95.0"),),
            )

    monkeypatch.setattr(
        worker_module,
        "parse_verified_original",
        lambda **kwargs: ("", {"pages": [{"pdf_page": n, "status": "needs_ocr"} for n in (1, 2, 3)], "blocks": []}),
    )
    cache = InMemoryOCRPageCache()
    jobs = Jobs()
    with pytest.raises(ExtractionError, match="concurrency"):
        worker_module.SignedPageWorker(jobs, ocr=FakeOCR(), max_workers=5)

    worker = worker_module.SignedPageWorker(jobs, ocr=FakeOCR(), cache=cache, max_workers=3)
    worker.enqueue("tok", "case-1", "req-1", cited_pages={("v1", 3)})
    manifest = json.loads(manifest_store["manifest"])
    assert manifest["pages"][0]["pdf_page"] == 3 and manifest["pages"][0]["cited"] is True

    # First batch of 1 page must process cited page 3 first.
    mid = worker.run("tok", "case-1", "req-1", max_pages=1)
    assert mid["state"] == "queued" and ocr_calls == [3]
    prog = compute_page_job_progress(mid)
    assert prog == {
        "total_pages": 3,
        "completed_pages": 1,
        "remaining_pages": 2,
        "cited_total": 1,
        "cited_completed": 1,
        "cited_remaining": 0,
        "percent_complete": 33,
    }
    done = worker.run("tok", "case-1", "req-1", max_pages=3)
    assert done["state"] == "succeeded" and sorted(ocr_calls) == [1, 2, 3]
    assert active["peak"] <= 3

    # Fresh job in the SAME org/case/source version reuses immutable OCR cache (0 new OCR calls).
    state["results"].clear()
    state["state"] = "queued"
    ocr_calls.clear()
    worker.enqueue("tok", "case-1", "req-2", cited_pages={("v1", 3)})
    cached_done = worker.run("tok", "case-1", "req-2", max_pages=3)
    assert cached_done["state"] == "succeeded" and ocr_calls == []


def test_ocr_cache_tenant_isolation_tamper_and_signed_rpc_validation(monkeypatch: Any) -> None:
    cache = InMemoryOCRPageCache(hmac_secret=b"k" * 32)
    key_a = OCRCacheKey("org-a", "case-a", "doc-1", "ver-1", _SHA, 1, "eng-v1", "nl+fr", "visual_page")
    key_b_org = OCRCacheKey("org-b", "case-a", "doc-1", "ver-1", _SHA, 1, "eng-v1", "nl+fr", "visual_page")
    key_b_case = OCRCacheKey("org-a", "case-b", "doc-1", "ver-1", _SHA, 1, "eng-v1", "nl+fr", "visual_page")
    key_engine = OCRCacheKey("org-a", "case-a", "doc-1", "ver-1", _SHA, 1, "eng-v2", "nl+fr", "visual_page")
    key_lang = OCRCacheKey("org-a", "case-a", "doc-1", "ver-1", _SHA, 1, "eng-v1", "fr", "visual_page")
    key_sha = OCRCacheKey("org-a", "case-a", "doc-1", "ver-1", "c" * 64, 1, "eng-v1", "nl+fr", "visual_page")

    cache.put(key_a, {"visual_text": "confidential org A"})
    assert cache.get(key_a) == {"visual_text": "confidential org A"}
    for foreign in (key_b_org, key_b_case, key_engine, key_lang, key_sha):
        assert cache.get(foreign) is None

    # Tampering stored entry fails closed to cache miss and evicts.
    slot = key_a.as_tuple()
    ser, digest, _mac = cache._entries[slot]
    cache._entries[slot] = (ser.replace("confidential", "tampered"), digest, _mac)
    assert cache.get(key_a) is None

    # SignedSupabaseOCRCache validates HMAC and rejects tampered responses fail-closed.
    rpc_store: dict[str, dict[str, Any]] = {}
    case_uuid = str(uuid4())
    doc_uuid = str(uuid4())
    ver_uuid = str(uuid4())
    rpc_key = OCRCacheKey("org-a", case_uuid, doc_uuid, ver_uuid, _SHA, 2, "eng-v1", "nl+fr", "visual_page")

    class FakeResp:
        def __init__(self, payload: dict[str, Any]) -> None:
            self.status = 200
            self._raw = json.dumps(payload).encode()

        def read(self, _n: int = -1) -> bytes:
            return self._raw

    class FakeConn:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._resp = FakeResp({"hit": False})

        def request(self, _m: str, _p: str, body: bytes | None = None, headers: Any = None) -> None:
            del headers
            req = json.loads((body or b"{}").decode())
            if req["p_action"] == "put":
                rpc_store["row"] = {
                    "hit": True,
                    "serialized": req["p_data"]["serialized"],
                    "artifact_hash": req["p_data"]["artifact_hash"],
                }
                self._resp = FakeResp({"stored": True})
            else:
                self._resp = FakeResp(rpc_store.get("row", {"hit": False}))

        def getresponse(self) -> FakeResp:
            return self._resp

        def close(self) -> None:
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", FakeConn)
    adapter = SignedSupabaseOCRCache("sb_publishable_synthetic", "r" * 40)
    adapter.put(rpc_key, {"ok": True}, bearer="signed-bearer")
    assert adapter.get(rpc_key, bearer="signed-bearer") == {"ok": True}
    assert adapter.get(rpc_key, bearer=None) is None
    # Tamper hash -> fail closed to None.
    rpc_store["row"]["artifact_hash"] = "0" * 64
    assert adapter.get(rpc_key, bearer="signed-bearer") is None
    with pytest.raises(ValueError):
        SignedSupabaseOCRCache("sb_secret_bad", "r" * 40)


def test_single_page_pdf_slicing_roundtrip_and_tamper_rejection(monkeypatch: Any) -> None:
    pdf = _make_pdf(5)
    sha = hashlib.sha256(pdf).hexdigest()
    sliced = slice_single_pdf_page(pdf, 4)
    assert sliced is not None
    slice_bytes, slice_sha = sliced
    assert len(slice_bytes) < len(pdf)

    monkeypatch.setattr("apps.ocr_worker.server.shutil.which", lambda name: f"/usr/bin/{name}")
    app = create_ocr_worker_app(
        token=_WORKER_TOKEN,
        egress_check=lambda: None,
        recognize_fn=lambda _raw, **kw: OCRPage(
            source_document_id=kw["document_id"],
            source_version_id=kw["version_id"],
            original_sha256=kw["original_sha256"],
            page_number=kw["page_number"],
            image_sha256="f" * 64,
            image_width_px=200,
            image_height_px=200,
            image_dpi=150,
            content="Page quatre",
            words=(OCRWord("Page", 10, 10, 20, 10, "95.0"),),
        ),
    )
    client = TestClient(app)

    # Valid single-page slice preserves caller's original_sha256 and page_number.
    ok = client.post(
        "/v1/ocr/recognize",
        headers={TOKEN_HEADER: _WORKER_TOKEN},
        json={
            "document_id": "doc-1",
            "version_id": "ver-1",
            "original_sha256": sha,
            "page_number": 4,
            "languages": ["fr"],
            "pdf_base64": base64.b64encode(slice_bytes).decode("ascii"),
            "slice_sha256": slice_sha,
        },
    )
    assert ok.status_code == 200
    assert ok.json()["original_sha256"] == sha
    assert ok.json()["page_number"] == 4

    # Mismatched slice_sha256 rejected.
    bad_sha = client.post(
        "/v1/ocr/recognize",
        headers={TOKEN_HEADER: _WORKER_TOKEN},
        json={
            "document_id": "doc-1",
            "version_id": "ver-1",
            "original_sha256": sha,
            "page_number": 4,
            "languages": ["fr"],
            "pdf_base64": base64.b64encode(slice_bytes).decode("ascii"),
            "slice_sha256": "0" * 64,
        },
    )
    assert bad_sha.status_code == 422 and bad_sha.json()["error"] == "ocr_slice_sha256_mismatch"

    # Multi-page PDF submitted as slice rejected.
    multi = client.post(
        "/v1/ocr/recognize",
        headers={TOKEN_HEADER: _WORKER_TOKEN},
        json={
            "document_id": "doc-1",
            "version_id": "ver-1",
            "original_sha256": sha,
            "page_number": 4,
            "languages": ["fr"],
            "pdf_base64": base64.b64encode(pdf).decode("ascii"),
            "slice_sha256": sha,
        },
    )
    assert multi.status_code == 422 and multi.json()["error"] == "ocr_slice_must_be_single_page"

    # RemotePDFOCR slices automatically when threshold is crossed.
    captured_payloads: list[dict[str, Any]] = []

    class FakeResp:
        status = 200

        def getheaders(self) -> list[tuple[str, str]]:
            return [("Content-Type", "application/json")]

        def read(self, _n: int = -1) -> bytes:
            return json.dumps(ok.json()).encode()

    class FakeConn:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

        def request(self, _m: str, _p: str, body: bytes | None = None, headers: Any = None) -> None:
            del headers
            captured_payloads.append(json.loads((body or b"{}").decode()))

        def getresponse(self) -> FakeResp:
            return FakeResp()

        def close(self) -> None:
            pass

    monkeypatch.setattr(http.client, "HTTPConnection", FakeConn)
    remote = RemotePDFOCR("http://ocr-worker:8001", _WORKER_TOKEN, slice_threshold_bytes=0)
    page = remote.recognize(
        SourceVersion("doc-1", "ver-1", sha, pdf, datetime.now(UTC), "application/pdf"),
        page_number=4,
        languages=("fr",),
    )
    assert page.original_sha256 == sha and page.page_number == 4
    assert captured_payloads[0]["slice_sha256"] == slice_sha


def test_reliable_ocr_scan_reaches_decision1_while_unreliable_stays_blocked() -> None:
    good_page = _reliable_scan_page()
    q_good = assess_ocr_passage_quality(good_page)
    assert q_good["basis"] == "reliable_ocr_scan" and q_good["eligible_for_decision1"] is True

    # Unquoted citation on reliable scan: visual stays not_assessed, source_text_origin=reliable_ocr_scan.
    finding: dict[str, Any] = {
        "reference_id": "ref-0001",
        "finding_kind": "exhibit",
        "literal": "Pièce 1, PDF p. 1",
        "region": "word/document.xml",
        "offsets": {"start": 0, "end": 17},
        "quoted_text": None,
        "translation_review_required": False,
        "identity": "resolved",
        "page_mapping": "mapped",
        "version_id": "v1",
        "source_sha256": _SHA,
        "pdf_page": 1,
        "visual_assessment": select_visual_assessment(good_page, None),
        "fidelity": "ocr_unreliable",
    }
    assert finding["visual_assessment"]["state"] == "not_assessed"
    assert finding["visual_assessment"]["reason"] == "reliable_ocr_scan_requires_human_confirmation"
    assess_fidelity(finding, good_page)
    assert finding["source_text_origin"] == "reliable_ocr_scan"
    assert finding["fidelity"] == "not_assessed"

    # Quoted citation on a scan without native text layer MUST remain blocked.
    quoted_visual = select_visual_assessment(good_page, "Facture numero 2026")
    assert quoted_visual["state"] == "ocr_unreliable"
    assert quoted_visual["reason"] == "scan_without_independent_text_layer"

    draft = "Pièce 1, PDF p. 1 confirme que la facture est payée."
    report = {
        "case_id": "case-1",
        "brief_id": "brief-1",
        "snapshot_hash": _SNAP,
        "sources": [{"role": "exhibit", "version_id": "v1", "filename": "scan.pdf", "sha256": _SHA, "page_count": 1}],
        "findings": [finding],
    }
    para = IndexedParagraph(ordinal=1, text=draft)
    ctx, elig = resolve_claim_tier1_context(
        paragraph=para, claim_start=0, claim_end=len(draft), invoked_reference_raw="Pièce 1, PDF p. 1", frozen_report=report
    )
    assert elig == "eligible_on_selection" and ctx["source_text_origin"] == "reliable_ocr_scan"

    calls = 0

    def extract(d: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"claim_quote": d["draft_context"]}

    def decide(_: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"disposition": "needs_review", "source_option": "p1"}

    res = run_exhibit_claim_decision1(
        report=report,
        queue_item_id="lclaim-" + "1" * 32,
        exhibit_reference_id="ref-0001",
        draft_context=draft,
        exhibit_page_text=finding["source_text_context"],
        expected_page_text_sha256=hashlib.sha256(finding["source_text_context"].encode()).hexdigest(),
        bearer="signed",
        release=_release(),
        destination=_DEST,
        now=datetime.now(UTC),
        extract=extract,
        decide=decide,
    )
    assert calls == 2
    assert res["source_text_origin"] == "reliable_ocr_scan"
    assert res["ocr_requires_human_verification"] is True
    assert res["legal_support_verified"] is False

    # Every unreliable variant MUST fail closed with 0 Decision-1 calls.
    bad_pages = [
        _reliable_scan_page(scores=["40.0", "95.0", "95.0", "95.0", "95.0", "95.0"]),
        _reliable_scan_page(scores=["80.0"] * 6),
        _reliable_scan_page(edit_candidate=True),
        _reliable_scan_page(complete=False),
        _reliable_scan_page(words=["One", "two", "three"], scores=["99.0"] * 3),
        _reliable_scan_page(words=["§§§¤¤", "~~~^^", "###@@", "***!!", "¤¤¤§§"], scores=["99.0"] * 5),
        _reliable_scan_page(bbox=[50, 50, 10, 10]),
        {"error": "ocr_binary_unavailable"},
    ]
    for bad in bad_pages:
        assert assess_ocr_passage_quality(bad)["eligible_for_decision1"] is False
        bad_finding = {
            **finding,
            "visual_assessment": select_visual_assessment(bad, None),
            "fidelity": "not_assessed",
        }
        assess_fidelity(bad_finding, bad)
        assert bad_finding["source_text_origin"] == "unavailable"
        bad_report = {**report, "findings": [bad_finding]}
        calls = 0
        blocked = run_exhibit_claim_decision1(
            report=bad_report,
            queue_item_id="lclaim-" + "2" * 32,
            exhibit_reference_id="ref-0001",
            draft_context=draft,
            exhibit_page_text="fallback",
            expected_page_text_sha256=hashlib.sha256(b"fallback").hexdigest(),
            bearer="signed",
            release=_release(),
            destination=_DEST,
            now=datetime.now(UTC),
            extract=extract,
            decide=decide,
        )
        assert calls == 0 and blocked["state"] == "not_evaluated"


def test_dossier_store_batches_20_pages_caches_enforces_crop_budget_and_revocation() -> None:
    pdf_bytes = _make_pdf(20)
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    draft_text = " ".join(f"Pièce 1, PDF p. {p}." for p in range(1, 21))
    draft_bytes = _make_docx(draft_text)
    inv_bytes = b"Piece 1"
    large_crop = base64.b64encode(b"x" * 50_000).decode()
    assert len(large_crop) * 6 * 20 > MAX_SNAPSHOT_VISUAL_CROP_BYTES
    inspect_calls: list[int] = []
    peak = {"now": 0, "max": 0}
    lock = threading.Lock()
    saved_snapshots: dict[str, str] = {}

    class BatchInspector:
        engine = "fake-visual-v2"

        def inspect(self, raw: bytes, *, original_sha256: str, page_number: int) -> dict[str, Any]:
            del raw
            with lock:
                inspect_calls.append(page_number)
                peak["now"] += 1
                peak["max"] = max(peak["max"], peak["now"])
            time.sleep(0.005)
            with lock:
                peak["now"] -= 1
            return _reliable_scan_page(
                sha=original_sha256,
                page_number=page_number,
                crop_b64=large_crop,
            )

    class BatchStore(DossierStore):
        def __init__(self, cache: InMemoryOCRPageCache, rights_gate: Any = None) -> None:
            self.key = "sb_publishable_synthetic"
            self.receipt_key = b"synthetic-receipt-key-0123456789abcdef"
            self.visual = BatchInspector()
            self.ocr_cache = cache
            self.rights_gate = rights_gate
            self.client = SimpleNamespace(
                read_geometry=lambda *_: (_ for _ in ()).throw(AccessRejected(AccessFailure.RESOURCE_MASKED)),
                bundle_manifest=lambda *_: {"sources": self._manifest()},
            )

        def _manifest(self) -> list[dict[str, Any]]:
            return [
                {"role": "draft", "document_id": "d-draft", "version_id": "brief-1", "sha256": hashlib.sha256(draft_bytes).hexdigest(), "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "byte_length": len(draft_bytes), "filename": "draft.docx"},
                {"role": "inventory", "document_id": "d-inv", "version_id": "inv-1", "sha256": hashlib.sha256(inv_bytes).hexdigest(), "media_type": "text/plain", "byte_length": len(inv_bytes), "filename": "inv.txt"},
                {"role": "exhibit", "document_id": "d-exh", "version_id": "exh-1", "sha256": pdf_sha, "media_type": "application/pdf", "byte_length": len(pdf_bytes), "filename": "exh.pdf", "page_count": 20, "image_only_pages": list(range(1, 21)), "image_only": True},
            ]

        def sources(self, bearer: str, case: str, *, inspect_pdf: bool = True) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
            del bearer, case, inspect_pdf
            return self._manifest(), {"brief-1": draft_bytes, "inv-1": inv_bytes, "exh-1": pdf_bytes}

        def rpc(self, bearer: str, case: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
            del bearer, case
            if action == "context":
                return {
                    "org_id": "org-1",
                    "bundle_signature": "b" * 64,
                    "confirmation": {
                        "request_id": "conf-1",
                        "payload": {
                            "inventory_complete": True,
                            "entries": [{"label": "piece", "number": "1", "source_version_id": "exh-1", "pages": []}],
                        },
                    },
                }
            if action == "snapshot":
                assert data is not None
                saved_snapshots[data["snapshot_hash"]] = data["serialized"]
                return {"snapshot_hash": data["snapshot_hash"]}
            if action == "read":
                assert data is not None
                return {"serialized": saved_snapshots[data["snapshot_hash"]]}
            raise AssertionError(action)

    cache = InMemoryOCRPageCache()
    store = BatchStore(cache)
    assert CAPACITY_POLICY["max_visual_pages_per_snapshot"] == 1_000
    report, _ = store.load("signed", "case-1", "brief-1")
    progress = report["coverage"]["processing_progress"]
    assert progress["cited_pages_total"] == 20
    assert progress["cited_pages_processed"] == 20
    assert progress["cited_pages_remaining"] == 0
    assert progress["ocr_cache_misses"] == 20 and progress["ocr_cache_hits"] == 0
    assert progress["reliable_ocr_pages"] == 20
    assert peak["max"] <= 4

    # Excess inline crops stripped cleanly; /crops returns 422 instead of KeyError.
    omitted_regions = [
        r
        for p in report["visual_pages"].values()
        for r in p.get("regions", [])
        if r.get("crop_omitted_for_snapshot_budget") is True
    ]
    assert omitted_regions
    app = FastAPI()
    app.include_router(create_dossier_router(store))

    @app.exception_handler(AccessRejected)
    async def _denied(_req: Any, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    client = TestClient(app)
    snap = report["snapshot_hash"]
    omitted_id = omitted_regions[0]["region_id"]
    crop_resp = client.get(
        f"/v2/matters/case-1/briefs/brief-1/dossier/snapshots/{snap}/regions/{omitted_id}/crop",
        headers={"Authorization": "Bearer signed"},
    )
    assert crop_resp.status_code == 422
    batch_resp = client.post(
        f"/v2/matters/case-1/briefs/brief-1/dossier/snapshots/{snap}/crops",
        headers={"Authorization": "Bearer signed"},
        json={"region_ids": [omitted_id]},
    )
    assert batch_resp.status_code == 422

    # Second run reuses all 20 cached pages (0 new inspect calls).
    inspect_calls.clear()
    report2, _ = store.load("signed", "case-1", "brief-1")
    assert inspect_calls == []
    assert report2["coverage"]["processing_progress"]["ocr_cache_hits"] == 20

    # Revoked rights gate blocks before reading from cache.
    gate_calls = {"n": 0}

    class RevokingGate:
        def require_bundle(self, **kwargs: Any) -> None:
            del kwargs
            gate_calls["n"] += 1
            if gate_calls["n"] >= 2:
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)

    revoked_store = BatchStore(cache, rights_gate=RevokingGate())
    with pytest.raises(AccessRejected):
        revoked_store.load("signed", "case-1", "brief-1")
    assert inspect_calls == []


def test_migration_81_static_security_and_capacity_contracts() -> None:
    sql = Path("supabase/migrations/20261223110000_caseproof_scalable_ocr_cache_and_jobs.sql").read_text(
        encoding="utf-8"
    )
    lower = sql.lower()
    assert "create table caseproof.ocr_page_cache" in lower
    assert "alter table caseproof.ocr_page_cache enable row level security;" in lower
    assert "alter table caseproof.ocr_page_cache force row level security;" in lower
    assert "revoke all on caseproof.ocr_page_cache from public, anon, authenticated, service_role;" in lower
    assert "create function public.caseproof_ocr_cache(" in lower
    assert "grant execute on function public.caseproof_ocr_cache(uuid, text, jsonb) to authenticated;" in lower
    assert "perform caseproof._rights_require_source(org, p_case, v_doc, v_ver, 'process');" in lower
    assert "octet_length(manifest) <= 524288" in lower
    assert "stored_bytes between 0 and 67108864" in lower
    assert "expected not between 1 and 1000" in lower
    assert "pdf_page')::integer not between 1 and 300" in lower
    assert "entry ? 'cited'" in lower
    assert "jsonb_array_length(v_pages) not between 1 and 1000" in lower
    assert "grant insert" not in lower


def test_budget_counts_shared_and_copied_finding_crops() -> None:
    pages: dict[str, Any] = {}
    findings = []
    for i in range(24):
        region = {"region_id": str(i), "crop_base64": "A" * 186_000}
        pages[str(i)] = {"regions": [region]}
        findings.append({"visual_assessment": {"regions": [region if i % 2 else dict(region)]}})
    report = {"visual_pages": pages, "findings": findings}
    _budget_snapshot_crops(report)
    serialized = json.dumps(report)
    assert 0 < serialized.count("A") <= MAX_SNAPSHOT_VISUAL_CROP_BYTES
    assert len(serialized.encode()) < 7_500_000
    for i, finding in enumerate(findings):
        assert finding["visual_assessment"]["regions"] == pages[str(i)]["regions"]
