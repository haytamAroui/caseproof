from __future__ import annotations

import hashlib
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from infrastructure.parsers.docx_claim_discovery import discover_docx_claim_candidates
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_dossier_model_advisor import _HEADERS, _SNAPSHOT, FixtureStore, make_client
from tests.test_exhibit_coverage import make_pdf


class ClaimStore(FixtureStore):
    def __init__(self, *, uncited: str | None = None, exhibit_text: str | None = None) -> None:
        super().__init__()
        draft = docx_without_custom_xml([uncited or "Le contrat CT-2026-041 a été signé par le fournisseur."])
        self.originals = {
            "brief": draft,
            "other": make_pdf("Le contrat CT-2026-042 a ete signe."),
            "right": make_pdf(exhibit_text or uncited or "Le contrat CT-2026-041 a ete envoye pour signature."),
        }
        self.active_sources = [
            {"document_id": version, "version_id": version, "sha256": hashlib.sha256(raw).hexdigest(),
             "filename": f"{version}.pdf",
             "role": "draft" if version == "brief" else "exhibit",
             "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
             if version == "brief" else "application/pdf"}
            for version, raw in self.originals.items()
        ]
        self.report["sources"] = [dict(row) for row in self.active_sources]
        self.read_versions: list[str] = []
        self.client.library = SimpleNamespace(read=self.read_original)  # type: ignore[attr-defined]
        (claim,) = discover_docx_claim_candidates(draft).candidates
        base = (
            f"/v2/matters/case/briefs/brief/dossier/claim-candidates/{claim.claim_id}/exhibit-passages"
        )
        self.url = f"{base}?snapshot_hash={_SNAPSHOT}"
        self.preview_url = f"{base}/preview"

    def read_original(self, *, bearer: str, case_id: str, document_id: str, version_id: str) -> bytes:
        assert (bearer, case_id, document_id) == ("signed", "case", version_id)
        self.read_versions.append(version_id)
        return self.originals[version_id]

    def frozen_report(
        self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False,
    ) -> dict[str, Any]:
        assert (bearer, case, brief, snapshot, historical) == ("signed", "case", "brief", _SNAPSHOT, False)
        return self.report

    def reopen_originals(
        self, bearer: str, case: str, brief: str, snapshot: str,
    ) -> tuple[dict[str, Any], dict[str, bytes]]:
        return self.frozen_report(bearer, case, brief, snapshot), self.originals


@pytest.mark.skipif(sys.platform != 'linux', reason='requires the isolated Linux PDF parser')
def test_endpoint_reads_real_exhibit_text_without_promoting_support() -> None:
    store = ClaimStore()
    client = make_client(store)
    response = client.get(store.url, headers=_HEADERS)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["status"] == "candidates"
    (lead,) = result["leads"]
    assert lead["version_id"] == "right" and lead["pdf_page"] == 1
    assert lead["source_filename"] == "right.pdf"
    assert lead["original_sha256"] == hashlib.sha256(store.originals["right"]).hexdigest()
    assert lead["excerpt"] == "Le contrat CT-2026-041 a ete envoye pour signature."
    assert lead["milestone_gap"] == "signature_not_shown"
    assert "decision" not in result and "support" not in result
    assert client.get(store.url).status_code == 401


@pytest.mark.skipif(sys.platform != "linux", reason="requires the isolated Linux PDF parser")
@pytest.mark.parametrize("claim", [
    "Le fournisseur a remis les documents au transporteur.",
    "De leverancier heeft de documenten aan de vervoerder gegeven.",
])
def test_reviewers_search_and_reopen_exact_words_from_an_uncited_claim(claim: str) -> None:
    store = ClaimStore(uncited=claim)
    client = make_client(store)
    assert client.get(store.url, headers=_HEADERS).json()["status"] == "needs_search_identifier"
    end = len(claim) - 1
    url = f"{store.url}&claim_phrase_start=0&claim_phrase_end={end}"
    response = client.get(url, headers=_HEADERS)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    found = response.json()
    assert found["claim_phrase"] == [0, end]
    (lead,) = found["leads"]
    assert lead["excerpt"] == claim and lead["version_id"] == "right" and lead["milestone_gap"] is None
    body = {key: lead[key] for key in ("version_id", "pdf_page", "page_text_sha256", "start", "end")}
    body["snapshot_hash"] = _SNAPSHOT
    assert client.post(store.preview_url, headers=_HEADERS, json=body).status_code == 412
    body["claim_phrase"] = [0, end]
    preview = client.post(store.preview_url, headers=_HEADERS, json=body)
    assert preview.status_code == 200 and preview.json()["claim_phrase"] == [0, end]
    assert preview.json()["review_recorded"] is False
    assert client.get(f"{store.url}&claim_phrase_start=0", headers=_HEADERS).status_code == 422
    assert client.get(f"{store.url}&claim_phrase_start=1&claim_phrase_end={end}", headers=_HEADERS).status_code == 422
    assert client.post(store.preview_url, headers=_HEADERS, json=body | {"claim_phrase": [False, end]}).status_code == 422


@pytest.mark.skipif(sys.platform != "linux", reason="requires the isolated Linux PDF parser")
def test_reworded_claim_links_typed_invoice_number_to_exact_pdf_passage() -> None:
    exhibit_sentence = "Factuur nr. 006517 werd uitsluitend ter goedkeuring doorgestuurd."
    store = ClaimStore(
        uncited="Le client a regle la facture numero 006517.",
        exhibit_text=exhibit_sentence,
    )
    client = make_client(store)
    response = client.get(store.url, headers=_HEADERS)
    assert response.status_code == 200 and response.json()["status"] == "candidates"
    (lead,) = response.json()["leads"]
    assert lead["version_id"] == "right" and lead["excerpt"] == exhibit_sentence
    assert lead["milestone_gap"] is None
    body = {key: lead[key] for key in ("version_id", "pdf_page", "page_text_sha256", "start", "end")}
    preview = client.post(store.preview_url, headers=_HEADERS, json=body | {"snapshot_hash": _SNAPSHOT})
    assert preview.status_code == 200
    assert preview.json()["excerpt"] == exhibit_sentence and preview.json()["review_recorded"] is False


def test_endpoint_refuses_stale_exhibit_version_even_with_unchanged_word() -> None:
    store = ClaimStore()
    store.active_sources[2]["version_id"] = "replacement"
    response = make_client(store).get(store.url, headers=_HEADERS)
    assert response.status_code == 412 and "source snapshot changed" in response.text


def test_endpoint_rechecks_signed_scope_after_search(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.api import dossier_journey

    store = ClaimStore()
    real = dossier_journey.search_verified_exhibits

    def replaced(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        store.active_sources[2]["sha256"] = "f" * 64
        return result

    monkeypatch.setattr(dossier_journey, "search_verified_exhibits", replaced)
    response = make_client(store).get(store.url, headers=_HEADERS)
    assert response.status_code == 412 and "envoye" not in response.text


@pytest.mark.skipif(sys.platform != "linux", reason="requires the isolated Linux PDF parser")
def test_preview_reopens_only_selected_bytes_and_never_records_a_decision() -> None:
    store = ClaimStore()
    client = make_client(store)
    (lead,) = client.get(store.url, headers=_HEADERS).json()["leads"]
    body = {key: lead[key] for key in ("version_id", "pdf_page", "page_text_sha256", "start", "end")}
    body["snapshot_hash"] = _SNAPSHOT
    response = client.post(store.preview_url, headers=_HEADERS, json=body)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert payload["review_recorded"] is False
    assert payload["milestone_gap"] == lead["milestone_gap"] == "signature_not_shown"
    assert payload["snapshot_hash"] == _SNAPSHOT and payload["original_sha256"] == lead["original_sha256"]
    assert payload["excerpt"] == lead["excerpt"] and len(payload["fingerprint"]) == 64
    assert store.read_versions == ["brief", "right"]
    assert client.post(store.preview_url, headers=_HEADERS, json=body | {"excerpt": "fake"}).status_code == 422
    assert client.post(store.preview_url, headers=_HEADERS, json=body | {"page_text_sha256": "f" * 64}).status_code == 412
    assert client.post(store.preview_url, headers=_HEADERS, json=body | {"version_id": "unavailable"}).status_code == 404


def test_preview_validates_authorization_and_source_snapshot_before_opening_originals() -> None:
    store = ClaimStore()
    client = make_client(store)
    body = {"snapshot_hash": _SNAPSHOT, "version_id": "right", "pdf_page": 1,
            "page_text_sha256": "a" * 64, "start": 0, "end": 6}
    assert client.post(store.preview_url, json=body).status_code == 401
    assert client.post(store.preview_url, headers={"Authorization": "Bearer signed"}, json=body).status_code == 412
    store.active_sources[2]["version_id"] = "replacement"
    assert client.post(store.preview_url, headers=_HEADERS, json=body).status_code == 412
    assert store.read_versions == []


@pytest.mark.skipif(sys.platform != "linux", reason="requires the isolated Linux PDF parser")
@pytest.mark.parametrize("drift", ["source", "confirmation"])
def test_preview_withholds_output_if_processing_scope_changes_during_read(
    monkeypatch: pytest.MonkeyPatch, drift: str,
) -> None:
    store = ClaimStore()
    client = make_client(store)
    (lead,) = client.get(store.url, headers=_HEADERS).json()["leads"]
    body = {key: lead[key] for key in ("version_id", "pdf_page", "page_text_sha256", "start", "end")}
    body["snapshot_hash"] = _SNAPSHOT

    frozen_report = store.frozen_report
    reconfirmed = False

    def replace_after_read(**kwargs: str) -> bytes:
        nonlocal reconfirmed
        raw = store.read_original(**kwargs)
        if kwargs["version_id"] == "right":
            if drift == "source":
                store.active_sources[2]["version_id"] = "replacement"
            else:
                reconfirmed = True
        return raw

    def check_confirmation(*args: str) -> dict[str, Any]:
        if reconfirmed:
            raise HTTPException(409, "snapshot confirmation changed")
        return frozen_report(*args)

    monkeypatch.setattr(store.client.library, "read", replace_after_read)
    monkeypatch.setattr(store, "frozen_report", check_confirmation)
    response = client.post(store.preview_url, headers=_HEADERS, json=body)
    assert response.status_code == (412 if drift == "source" else 409)
    assert "fingerprint" not in response.json()
