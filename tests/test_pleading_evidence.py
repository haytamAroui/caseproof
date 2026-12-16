from __future__ import annotations

import hashlib
from copy import deepcopy
from typing import Any

from application.litigation.pleading_evidence import project_pleading_evidence
from infrastructure.parsers.docx_claim_discovery import discover_docx_claim_candidates
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_dossier_claim_exhibits import ClaimStore
from tests.test_dossier_model_advisor import _HEADERS, _SNAPSHOT, make_client

_FR = "Le contrat n'a pas été signé (Pièce 3). La demande est recevable (article 8.5 du Code civil)."
_NL = "De brief werd niet ontvangen. De vordering is ontvankelijk."
_EXCERPT = "Iedere partij moet de feiten bewijzen die zij aanvoert."
_SOURCE_SHA = hashlib.sha256(_EXCERPT.encode()).hexdigest()
_PACK = "b" * 64
_EXHIBIT = "a" * 64
_LAW = "law-" + "c" * 64
_URL = f"/v2/matters/case/briefs/brief/dossier/claim-candidates?snapshot_hash={_SNAPSHOT}"


def _report() -> dict[str, Any]:
    exhibit = "Pièce 3"
    law = "article 8.5 du Code civil"
    ex_start, law_start = _FR.index(exhibit), _FR.index(law)
    return {
        "sources": [{"role": "exhibit", "version_id": "pdf-v1", "sha256": _EXHIBIT,
                     "filename": "Contrat.pdf", "page_count": 5, "byte_length": 321}],
        "findings": [
            {"reference_id": "ref-0000", "literal": exhibit, "region": "word/document.xml",
             "offsets": {"start": ex_start, "end": ex_start + len(exhibit)}, "identity": "resolved",
             "version_id": "pdf-v1", "source_sha256": _EXHIBIT, "page_mapping": "mapped", "pdf_page": 2},
            {"reference_id": _LAW, "finding_kind": "legal", "literal": law, "region": "word/document.xml",
             "offsets": {"start": law_start, "end": law_start + len(law)},
             "legal_corpus_pack_sha256": _PACK, "legal_corpus_version": "test-version",
             "legal_corpus_text_sha256": _SOURCE_SHA},
        ],
        "legal_check": {
            "corpus_pack_sha256": _PACK,
            "rows": [{
                "reference_id": _LAW, "region": "word/document.xml", "start": law_start,
                "end": law_start + len(law), "article": "8.5", "corpus_version": "test-version",
                "source_sha256": _SOURCE_SHA, "article_excerpt": _EXCERPT, "article_excerpt_truncated": False,
            }],
        },
    }


def test_links_are_exact_and_uncited_bilingual_claims_remain_candidates() -> None:
    discovery = discover_docx_claim_candidates(docx_without_custom_xml([_FR, _NL]))
    fr_fact, fr_law, nl_fact, nl_law = discovery.candidates
    exhibit, law = project_pleading_evidence(discovery.candidates, _report())
    assert exhibit["claim_id"] == fr_fact.claim_id
    assert exhibit["links"][0]["target"] == {
        "version_id": "pdf-v1", "sha256": _EXHIBIT, "filename": "Contrat.pdf", "pdf_page": 2, "byte_length": 321,
    }
    assert law["claim_id"] == fr_law.claim_id
    assert law["links"][0]["target"]["excerpt"] == _EXCERPT
    assert (fr_fact.review_cues, fr_law.review_cues) == (("factual_assertion",), ("legal_effect",))
    assert (nl_fact.review_cues, nl_law.review_cues) == (("factual_assertion",), ("legal_effect",))
    assert all(c.semantic_support == "not_assessed" for c in discovery.candidates)


def test_unresolved_links_never_borrow_a_new_version_or_an_out_of_range_page() -> None:
    discovery = discover_docx_claim_candidates(docx_without_custom_xml([_FR]))
    report = _report()
    report["findings"][0]["pdf_page"] = 6
    report["legal_check"]["rows"][0]["corpus_version"] = "different-edition"
    exhibit, law = project_pleading_evidence(discovery.candidates, report)
    assert exhibit["links"][0]["target"]["pdf_page"] is None
    assert law["links"][0]["target"] is None
    report["sources"][0]["sha256"] = "d" * 64
    assert project_pleading_evidence(discovery.candidates, report)[0]["links"][0]["target"] is None


def test_literal_mismatch_duplicate_ids_and_cross_span_references_never_attach() -> None:
    discovery = discover_docx_claim_candidates(docx_without_custom_xml([_FR]))
    report = _report()
    report["findings"][0]["literal"] = "Pièce 4"
    report["findings"].append(deepcopy(report["findings"][1]))
    assert project_pleading_evidence(discovery.candidates, report) == []
    report["findings"][0]["offsets"]["end"] = len(_FR)
    report["findings"][0]["literal"] = _FR[_FR.index("Pièce 3"):]
    assert project_pleading_evidence(discovery.candidates, report) == []


def test_duplicate_exhibit_version_and_bad_excerpt_do_not_render_misleading_proof() -> None:
    discovery = discover_docx_claim_candidates(docx_without_custom_xml([_FR]))
    report = _report()
    report["sources"].insert(0, {"role": "draft", "version_id": "pdf-v1"})
    report["legal_check"]["rows"][0]["article_excerpt"] = "Different bytes."
    exhibit, law = project_pleading_evidence(discovery.candidates, report)
    assert exhibit["links"][0]["target"] is None
    assert law["links"][0]["target"]["excerpt"] is None


def test_link_budget_does_not_hide_unlisted_links() -> None:
    draft = "Zie " + ", ".join(f"Stuk {n}" for n in range(1, 7)) + "."
    (candidate,) = discover_docx_claim_candidates(docx_without_custom_xml([draft])).candidates
    findings = []
    for n in range(1, 7):
        literal = f"Stuk {n}"
        start = draft.index(literal)
        findings.append({
            "reference_id": f"ref-{n:04d}", "literal": literal, "region": "word/document.xml",
            "offsets": {"start": start, "end": start + len(literal)},
        })
    (row,) = project_pleading_evidence([candidate], {"findings": findings})
    assert len(row["links"]) == 4 and row["omitted_links"] == 2


class CoverageStore(ClaimStore):
    def __init__(self) -> None:
        super().__init__()
        self.originals["brief"] = docx_without_custom_xml([_FR, _NL])
        self.active_sources[0]["sha256"] = hashlib.sha256(self.originals["brief"]).hexdigest()
        self.report["sources"] = deepcopy(self.active_sources)
        for key in ("findings", "legal_check"):
            self.report[key] = _report()[key]

    def reopen(self, bearer: str, case: str, brief: str, snapshot: str) -> tuple[dict[str, Any], bytes]:
        return self.frozen_report(bearer, case, brief, snapshot), self.originals["brief"]


def test_endpoint_serves_read_only_evidence_in_the_exact_active_scope() -> None:
    store = CoverageStore()
    client = make_client(store)
    assert client.get(_URL).status_code == 401
    response = client.get(_URL, headers=_HEADERS)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["snapshot_hash"] == _SNAPSHOT
    assert len(body["candidates"]) == 4 and len(body["evidence_links"]) == 2
    assert body["evidence_links"][0]["links"][0]["target"] is None
    assert body["evidence_links"][1]["links"][0]["target"]["version"] == "test-version"
    assert body["coverage"]["claim_semantics_assessed"] is False
    store.active_sources[1]["version_id"] = "new-exhibit"
    rejected = client.get(_URL, headers=_HEADERS)
    assert rejected.status_code == 412 and "test-version" not in rejected.text


def test_changed_inventory_after_projection_does_not_return_old_links(monkeypatch: Any) -> None:
    from fastapi import HTTPException

    from apps.api import dossier_journey

    class ChangedInventory(CoverageStore):
        stale = False

        def frozen_report(
            self, bearer: str, case: str, brief: str, snapshot: str, *, historical: bool = False,
        ) -> dict[str, Any]:
            if self.stale:
                raise HTTPException(412, "inventory confirmation changed")
            return super().frozen_report(bearer, case, brief, snapshot, historical=historical)

    store = ChangedInventory()
    project = dossier_journey.project_pleading_evidence

    def swapped(*args: Any) -> list[dict[str, Any]]:
        result = project(*args)
        store.stale = True
        return result

    monkeypatch.setattr(dossier_journey, "project_pleading_evidence", swapped)
    response = make_client(store).get(_URL, headers=_HEADERS)
    assert response.status_code == 412 and "test-version" not in response.text
