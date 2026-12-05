from __future__ import annotations

import hashlib
import sys
from typing import Any

import pytest

from infrastructure.parsers.docx_claim_discovery import discover_docx_claim_candidates
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_dossier_model_advisor import _HEADERS, _SNAPSHOT, FixtureStore, make_client
from tests.test_exhibit_coverage import make_pdf


class ClaimStore(FixtureStore):
    def __init__(self) -> None:
        super().__init__()
        draft = docx_without_custom_xml(["Le contrat CT-2026-041 a été signé par le fournisseur."])
        self.originals = {
            "brief": draft,
            "other": make_pdf("Le contrat CT-2026-042 a ete signe."),
            "right": make_pdf("Le contrat CT-2026-041 a ete envoye pour signature."),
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
        (claim,) = discover_docx_claim_candidates(draft).candidates
        self.url = (
            f"/v2/matters/case/briefs/brief/dossier/claim-candidates/{claim.claim_id}/exhibit-passages"
            f"?snapshot_hash={_SNAPSHOT}"
        )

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
    assert "decision" not in result and "support" not in result
    assert client.get(store.url).status_code == 401


def test_endpoint_refuses_stale_exhibit_version_even_with_unchanged_word() -> None:
    store = ClaimStore()
    store.active_sources[2]["version_id"] = "replacement"
    response = make_client(store).get(store.url, headers=_HEADERS)
    assert response.status_code == 412 and "source snapshot changed" in response.text


def test_endpoint_rechecks_signed_scope_after_search(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.api import dossier_journey

    store = ClaimStore()
    real = dossier_journey.search_verified_exhibits

    def replaced(*args: Any) -> Any:
        result = real(*args)
        store.active_sources[2]["sha256"] = "f" * 64
        return result

    monkeypatch.setattr(dossier_journey, "search_verified_exhibits", replaced)
    response = make_client(store).get(store.url, headers=_HEADERS)
    assert response.status_code == 412 and "envoye" not in response.text
