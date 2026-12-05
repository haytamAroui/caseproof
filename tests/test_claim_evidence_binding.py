from __future__ import annotations

import hashlib
import sys
from dataclasses import replace

import pytest

from application.litigation.claim_evidence_binding import bind_claim_evidence
from application.litigation.claim_exhibit_candidates import ExhibitPage, search_exhibit_passages
from apps.api.dossier_claim_exhibits import (
    ClaimExhibitPreviewBody,
    preview_verified_exhibit_selection,
    search_verified_exhibits,
)
from tests.test_exhibit_coverage import make_pdf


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


@pytest.mark.skipif(sys.platform != "linux", reason="requires the isolated Linux PDF parser")
@pytest.mark.parametrize(("claim", "passage"), [
    ("Le fournisseur a signé CT-2026-041.", "CT-2026-041 a ete envoye pour signature."),
    ("De leverancier heeft CT-2026-041 ondertekend.", "CT-2026-041 werd ter ondertekening verzonden."),
])
def test_reconstructs_selection_from_verified_original_bytes(claim: str, passage: str) -> None:
    original = make_pdf(passage)
    digest = hashlib.sha256(original).hexdigest()
    scope = {"draft_sha256": "d" * 64, "claim_id": "claim-" + "e" * 24}
    source = {
        "document_id": "contract", "version_id": "first", "sha256": digest,
        "role": "exhibit", "media_type": "application/pdf",
    }
    (lead,) = search_verified_exhibits(claim, [source], {"first": original}).leads
    selection = ClaimExhibitPreviewBody(
        snapshot_hash="c" * 64, version_id=lead.version_id, pdf_page=lead.pdf_page,
        page_text_sha256=lead.page_text_sha256, start=lead.start, end=lead.end,
    )
    binding, reconstructed = preview_verified_exhibit_selection(
        **scope, claim_text=claim, source=source, raw=original, selection=selection,
    )
    assert binding.original_sha256 == digest and binding.pdf_page == 1 and reconstructed == lead
    with pytest.raises(ValueError, match="unavailable for this claim"):
        preview_verified_exhibit_selection(
            **scope, claim_text=claim.replace("041", "042"), source=source, raw=original, selection=selection,
        )
    with pytest.raises(ValueError, match="bytes changed"):
        preview_verified_exhibit_selection(
            **scope, claim_text=claim, source=source, raw=original + b"\n", selection=selection,
        )
    with pytest.raises(ValueError, match="unavailable for this claim"):
        preview_verified_exhibit_selection(
            **scope, claim_text=claim, source=source | {"version_id": "second"},
            raw=original, selection=selection,
        )
