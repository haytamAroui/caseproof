"""Comparison across two frozen signed snapshots using synthetic transport fixtures."""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import uuid4

import pytest

from application.litigation.paragraph_drift import compare_paragraphs
from apps.api.access_control import AccessFailure, AccessRejected
from apps.api.dossier_journey import canonical
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_dossier_model_advisor import make_client
from tests.test_dossier_paragraph_inspection import _HEADERS, InspectionStore

_OLD_REQUEST = "Subsidiair verzoekt de eiser een onafhankelijk onderzoek."


class ComparisonStore(InspectionStore):
    def __init__(self) -> None:
        super().__init__()
        self.prior_version = str(uuid4())
        self.prior_original = docx_without_custom_xml(["Hoofdvordering.", _OLD_REQUEST, "Ongewijzigd."])
        self.original = docx_without_custom_xml(["Ongewijzigd.", "Hoofdvordering."])
        self.active_sources[0].update(
            sha256=hashlib.sha256(self.original).hexdigest(),
            byte_length=len(self.original),
        )
        self.report["sources"] = [dict(row) for row in self.active_sources]
        self.serialized = canonical({**self.report, "server_receipt": self.receipt(self.report)})
        self.snapshot = hashlib.sha256(self.serialized.encode()).hexdigest()
        prior = {
            "case_id": "case", "brief_id": self.prior_version, "sources": [
                {**self.active_sources[0], "version_id": self.prior_version,
                 "sha256": hashlib.sha256(self.prior_original).hexdigest(),
                 "byte_length": len(self.prior_original)},
                dict(self.active_sources[1]),
            ],
        }
        self.prior_serialized = canonical({**prior, "server_receipt": self.receipt(prior)})
        self.prior_snapshot = hashlib.sha256(self.prior_serialized.encode()).hexdigest()

    def rpc(self, bearer: str, case: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        if action == "historical_read":
            if (self.revoked or bearer != "signed" or case != "case"
                    or data != {"snapshot_hash": self.prior_snapshot}):
                raise AccessRejected(AccessFailure.RESOURCE_MASKED)
            return {"serialized": self.prior_serialized}
        return super().rpc(bearer, case, action, data)

    def read_original(self, *, bearer: str, case_id: str, document_id: str, version_id: str) -> bytes:
        if version_id == self.prior_version:
            assert (bearer, case_id, document_id) == ("signed", "case", "draft")
            self.reads.append(version_id)
            return self.prior_original
        return super().read_original(
            bearer=bearer, case_id=case_id, document_id=document_id, version_id=version_id,
        )

    def compare_url(self) -> str:
        return (f"/v2/matters/case/briefs/{self.prior_version}/dossier/history/{self.prior_snapshot}"
                f"/paragraph-comparison?current_brief_id={self.current}&current_snapshot_hash={self.snapshot}")


def test_uncited_prior_request_surfaces_while_reorder_is_not_a_difference() -> None:
    store = ComparisonStore()
    response = make_client(store).get(store.compare_url(), headers=_HEADERS)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    found = response.json()
    assert found["review_transfer"] == "never"
    assert found["previous_unmatched"] == {
        "count": 1, "items": [{"ordinal": 2, "preview": _OLD_REQUEST, "clipped": False}],
    }
    assert found["current_unmatched"] == {"count": 0, "items": []}
    assert found["previous_request_wording_to_review"] == found["previous_unmatched"]
    assert "removed" not in found
    assert store.reads == [store.prior_version, store.current]


@pytest.mark.parametrize(("mutation", "status"), [("exhibit", 412), ("revoke", 404)])
def test_comparison_discards_text_after_scope_change(mutation: str, status: int) -> None:
    store = ComparisonStore()
    store.after_read = mutation
    response = make_client(store).get(store.compare_url(), headers=_HEADERS)
    assert response.status_code == status and _OLD_REQUEST not in response.text


def test_rephrasing_and_repeated_occurrences_are_wording_differences_not_withdrawals() -> None:
    result = compare_paragraphs(
        ("", "Retained twice.", "Opposing claim.", "Retained twice."),
        ("The opposing party's claim.", "Retained twice.", ""),
    )
    assert result["previous_unmatched"]["count"] == 2
    assert result["current_unmatched"]["count"] == 1
    assert [row["ordinal"] for row in result["previous_unmatched"]["items"]] == [3, 4]


@pytest.mark.parametrize(("prior", "reworded", "opponent"), [
    ("Subsidiairement, le demandeur sollicite une expertise.",
     "Subsidiairement, le demandeur requiert une expertise judiciaire.",
     "La d\u00e9fenderesse demande le rejet."),
    ("Subsidiair verzoekt de eiser een onafhankelijk onderzoek.",
     "De eiser vordert subsidiair een deskundigenonderzoek.",
     "De eiser schrijft dat de verweerder een afwijzing vraagt."),
])
def test_request_wording_is_a_bounded_subset_not_an_omission_verdict(prior, reworded, opponent):
    result = compare_paragraphs((opponent, prior), (reworded,))
    assert result["previous_unmatched"]["count"] == 2
    assert result["previous_request_wording_to_review"] == {
        "count": 1, "items": [{"ordinal": 2, "preview": prior, "clipped": False}],
    }
    assert compare_paragraphs((prior,), ("New wording.", prior))["previous_request_wording_to_review"] == {
        "count": 0, "items": [],
    }
    assert compare_paragraphs((prior,) * 14, (prior,))["previous_request_wording_to_review"]["count"] == 13


def test_request_leads_do_not_treat_negated_request_as_an_explicit_request():
    result = compare_paragraphs(("Subsidiair verzoekt de eiser niet om een deskundigenonderzoek.",), ())
    assert result["previous_request_wording_to_review"] == {"count": 0, "items": []}
