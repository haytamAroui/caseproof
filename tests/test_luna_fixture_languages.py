"""Both protected handoff languages must exercise the same synthetic claim on actual files."""
import io
from uuid import uuid4

import pytest
from docx import Document
from pypdf import PdfReader

from infrastructure.parsers.docx_correction_anchor import bound_locator, correction_anchor
from infrastructure.parsers.docx_reference_discovery import discover_docx_references
from scripts.dossier_live_acceptance import fixture_correction_command
from scripts.synthetic_reviewer_handoff import TEXT, selected_fixture
from tests.fixtures.dossier_journey import EXPECTED_COUNTS, EXPECTED_IDENTITIES, confirmation, dossier_bundle
from tests.fixtures.luna_languages import fixture_language
from tests.test_dossier_journey import assess


@pytest.mark.parametrize(("code", "first", "source", "absent", "ref"), [
    ("fr", "Voir Pièce 1, PDF p. 1. Le contrat accorde un délai de paiement de trente jours.",
     "Montant : 1250 EUR.", "trente", "Pièce 1"),
    ("nl", "Zie Stuk 1, PDF p. 1. De overeenkomst geeft een betalingstermijn van dertig dagen.",
     "Bedrag: 1250 EUR.", "dertig", "Stuk 1"),
])
def test_real_synthetic_sources_and_frozen_correction_are_language_matched(code, first, source, absent, ref):
    profile = fixture_language(code)
    original, inventory, invoice, scan = dossier_bundle(fixture=profile)
    draft = original.content
    paragraphs = [p.text for p in Document(io.BytesIO(draft)).paragraphs]
    assert len(paragraphs) == 8 and paragraphs[0] == first
    assert all(p.startswith("Voir " if code == "fr" else "Zie ") for p in paragraphs)
    assert inventory.content.decode().startswith(ref)
    excerpt = PdfReader(io.BytesIO(invoice.content), strict=True).pages[0].extract_text()
    assert source in excerpt and absent not in excerpt
    assert not PdfReader(io.BytesIO(scan.content), strict=True).pages[0].extract_text().strip()
    sources = [{"role": "exhibit", "version_id": str(uuid4()), "document_id": str(uuid4()),
                "sha256": s.sha256, "page_count": 1} for s in (invoice, scan)]
    proof = confirmation("a" * 64, str(uuid4()), *(s["version_id"] for s in sources), fixture=profile)
    report = assess(draft, sources, {"payload": proof})
    assert [f["identity"] for f in report["findings"]] == EXPECTED_IDENTITIES
    assert {k: report["coverage"][k] for k in EXPECTED_COUNTS} == EXPECTED_COUNTS
    first_finding = report["findings"][0]
    current = {"snapshot_hash": "a" * 64, "brief_id": str(uuid4())}
    anchor = {"snapshot_hash": current["snapshot_hash"], "brief_version_id": current["brief_id"],
              "original_sha256": original.sha256, "reference_id": first_finding["reference_id"],
              "paragraph_index": correction_anchor(draft, first_finding), "before": first_finding["literal"],
              "locator_identity": bound_locator(draft, first_finding, current["brief_id"])}
    assert discover_docx_references(draft).references[0].raw == ref
    command = fixture_correction_command(anchor, first_finding, current, original, fixture=profile)
    assert command["before"] == ref and command["after"] == ref[:-1] + "99"
    with pytest.raises(RuntimeError, match="CORRECTION_FIXTURE_ANCHOR_MISMATCH"):
        fixture_correction_command(anchor, first_finding, current, original,
                                   fixture=fixture_language("nl" if code == "fr" else "fr"))


def test_invalid_or_empty_language_refused_and_omitted_defaults_to_dutch(monkeypatch):
    name = "CASEPROOF_SYNTHETIC_HANDOFF_LANGUAGE"
    monkeypatch.delenv(name, raising=False)
    assert selected_fixture().paragraphs[0] == TEXT
    for value in ("", "en", "../fr", "FR"):
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError, match="HANDOFF_UNSUPPORTED_FIXTURE_LANGUAGE"):
            selected_fixture()
