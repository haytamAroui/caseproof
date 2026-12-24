"""Reject invalid title input before any persisted side effects."""
from uuid import UUID

import pytest
from pydantic import ValidationError

from application.litigation.matter_title import normalize_matter_title
from application.litigation.workspace_contract import MatterView
from apps.api.litigation_live_journey import MatterCreate

ID = UUID("11111111-1111-4111-8111-111111111111")


@pytest.mark.parametrize("title", ["", " ", "\t", "\u00a0", "\u2007\u202f",
                                   "x\t", "x\r\n", "x\x01", "x\u0085", "\u200b",
                                   "\u202etitle", "\ufeffTitle", "x"*161])
def test_bad_title_rejected_at_both_api_boundaries(title):
    with pytest.raises(ValueError):
        normalize_matter_title(title)
    with pytest.raises(ValidationError):
        MatterCreate(org_id=ID, request_id=ID, name=title)
    with pytest.raises(ValidationError):
        MatterView(case_id=str(ID), case_revision=1, state="open", title=title)


def test_normalized_unicode_title_and_legacy_null():
    title = "\u00a0Dossier Dupont\u202f– zaak Van den Berg \u3000"
    canonical = "Dossier Dupont\u202f– zaak Van den Berg"
    assert MatterCreate(org_id=ID, request_id=ID, name=title).name == canonical
    assert MatterView(case_id=str(ID), case_revision=1, state="open", title=canonical).title == canonical
    with pytest.raises(ValidationError):
        MatterView(case_id=str(ID), case_revision=1, state="open", title=title)
    assert MatterView(case_id=str(ID), case_revision=1, state="open", title=None).title is None
