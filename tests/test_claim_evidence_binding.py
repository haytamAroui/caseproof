from __future__ import annotations

from dataclasses import replace

import pytest

from application.litigation.claim_evidence_binding import bind_claim_evidence
from application.litigation.claim_exhibit_candidates import ExhibitPage, search_exhibit_passages


def test_replacement_does_not_inherit_the_previous_claim_binding() -> None:
    original = ExhibitPage("first", "a" * 64, 1, "Contrat CT-2026-041 signé.")
    replacement = replace(original, version_id="second", original_sha256="b" * 64)
    (lead,) = search_exhibit_passages("CT-2026-041", [original]).leads
    (new_lead,) = search_exhibit_passages("CT-2026-041", [replacement]).leads
    scope = {"snapshot": "c" * 64, "draft_sha256": "d" * 64, "claim_id": "claim-" + "e" * 24}
    old = bind_claim_evidence(**scope, candidate=lead, current=original)
    with pytest.raises(ValueError, match="changed"):
        bind_claim_evidence(**scope, candidate=lead, current=replacement)
    new = bind_claim_evidence(**scope, candidate=new_lead, current=replacement)
    assert new.draft_sha256 == old.draft_sha256
    assert new.fingerprint != old.fingerprint
    assert old.fingerprint == bind_claim_evidence(**scope, candidate=lead, current=original).fingerprint


def test_rejects_changed_page_text_and_forged_excerpt() -> None:
    page = ExhibitPage("source", "a" * 64, 1, "Overeenkomst CT-2026-041 werd verzonden.")
    (lead,) = search_exhibit_passages("CT-2026-041", [page]).leads
    scope = {"snapshot": "c" * 64, "draft_sha256": "d" * 64, "claim_id": "claim-" + "e" * 24}
    for stale_page in (replace(page, pdf_page=2), replace(page, text=page.text + " Andere context.")):
        with pytest.raises(ValueError, match="changed"):
            bind_claim_evidence(**scope, candidate=lead, current=stale_page)
    with pytest.raises(ValueError, match="changed"):
        bind_claim_evidence(**scope, candidate=replace(lead, excerpt="Ondertekend."), current=page)
