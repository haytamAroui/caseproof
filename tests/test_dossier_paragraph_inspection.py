"""Read boundary integration: real receipts and DOCX bytes, synthetic transport."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import canonical
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_dossier_model_advisor import FixtureStore, make_client

_HEADERS = {"Authorization": "Bearer signed"}
_TEXT = "Le contrat et ses modalités sont contestés. " * 7 + "Réserve finale."


class InspectionStore(FixtureStore):
    def __init__(self, content: str = _TEXT) -> None:
        super().__init__()
        self.current = str(uuid4())
        self.original = docx_without_custom_xml([content, "Second paragraph not requested."])
        self.receipt_key = b"synthetic-inspection-fixture"
        self.reads: list[str] = []
        self.after_read: str | None = None
        self.read_count = 0
        self.revoked = False
        self.active_sources[0].update(
            version_id=self.current, sha256=hashlib.sha256(self.original).hexdigest(),
            byte_length=len(self.original),
        )
        self.report = {"case_id": "case", "brief_id": self.current, "sources": [dict(row) for row in self.active_sources]}
        signed = {**self.report, "server_receipt": self.receipt(self.report)}
        self.serialized = canonical(signed)
        self.snapshot = hashlib.sha256(self.serialized.encode()).hexdigest()
        self.client.library = SimpleNamespace(read=self.read_original)  # type: ignore[attr-defined]

    def rpc(self, bearer: str, case: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        assert action == "read"
        if bearer != "signed" or case != "case" or self.revoked or data != {"snapshot_hash": self.snapshot}:
            raise AccessRejected(AccessFailure.RESOURCE_MASKED)
        self.read_count += 1
        return {"serialized": self.serialized}

    def read_original(self, *, bearer: str, case_id: str, document_id: str, version_id: str) -> bytes:
        assert (bearer, case_id, document_id, version_id) == ("signed", "case", "draft", self.current)
        self.reads.append(version_id)
        if self.after_read == "exhibit":
            self.active_sources[1]["version_id"] = "replacement"
        elif self.after_read == "revoke":
            self.revoked = True
        return self.original

    def url(self, ordinal: int = 1, case: str = "case") -> str:
        return (f"/v2/matters/{case}/briefs/{self.current}/dossier/paragraphs/inspection"
                f"?ordinal={ordinal}&snapshot_hash={self.snapshot}")


def test_one_complete_paragraph_loads_from_the_preserved_word_without_a_review() -> None:
    store = InspectionStore()
    response = make_client(store).get(store.url(), headers=_HEADERS)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "schema": "caseproof-paragraph-inspection-v1",
        "case_id": "case", "brief_id": store.current, "snapshot_hash": store.snapshot,
        "part": "word/document.xml", "ordinal": 1, "original_sha256": store.active_sources[0]["sha256"],
        "text": _TEXT, "review_recorded": False,
    }
    assert store.reads == [store.current] and store.read_count == 2


@pytest.mark.parametrize(("mutation", "status"), [("exhibit", 412), ("revoke", 404)])
def test_no_text_after_concurrent_bundle_change_or_revocation(mutation: str, status: int) -> None:
    store = InspectionStore()
    store.after_read = mutation
    response = make_client(store).get(store.url(), headers=_HEADERS)
    assert response.status_code == status and _TEXT not in response.text


@pytest.mark.parametrize("content", ["", "x" * 4097])
def test_blank_or_oversize_paragraph_remains_unavailable(content: str) -> None:
    store = InspectionStore(content)
    response = make_client(store).get(store.url(), headers=_HEADERS)
    assert response.status_code == 422 and "text" not in response.json()


def test_stale_cross_matter_and_unauthenticated_requests_never_read_word_bytes() -> None:
    store = InspectionStore()
    client = make_client(store)
    assert client.get(store.url()).status_code == 401
    assert client.get(store.url(case="foreign"), headers=_HEADERS).status_code == 404
    assert client.get(store.url().replace(store.snapshot, "b" * 64), headers=_HEADERS).status_code == 404
    assert store.reads == []


def test_same_length_changed_original_does_not_return_paragraph() -> None:
    store = InspectionStore()
    store.original = store.original[:-1] + bytes([store.original[-1] ^ 1])
    response = make_client(store).get(store.url(), headers=_HEADERS)
    assert response.status_code == 503 and _TEXT not in response.text
