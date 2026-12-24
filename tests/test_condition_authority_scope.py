"""The signed condition path abstains on incomplete coverage; preserve legacy pack states."""
from types import SimpleNamespace as NS

import pytest

from application.litigation.lawyer_conditions import R_NONE, build_evidence, condition_observations
from application.litigation.signed_conditions import R_PARTIAL, match_conditions, normalise_input

TEXT = "Le contrat déclenche la condition."
SPEC = normalise_input([{"id":"contrat","label":"Contrat","question":"","trigger":["contrat"],
                          "evidence":["signé"],"pieces":["1","2"]}])


def preview(source, status="ready", warnings=(), text="Document sans le terme attendu."):
    return NS(row=NS(source_id=source, version_id="v", original_sha256="b"*64,
                     status=status, warnings=warnings, representation_id="r"),
              text=text, spans=())


@pytest.mark.parametrize("previews", [
    (), (preview("a"),), (preview("a"),preview("b","partial")),
    (preview("a"),preview("b",warnings=("page limit",))),
    (preview("a"),preview("b",text="")),
])
def test_signed_missing_unreadable_truncated_and_empty_are_undetermined(previews):
    row = match_conditions(TEXT,SPEC,previews,{"a":"1","b":"2"})["anchors"][0]
    assert (row["status"],row["reason"]) == ("UNDETERMINED",R_PARTIAL)
    assert row["pieces_not_read"]


def test_signed_complete_no_hit_and_historical_legacy_partial_result():
    row = match_conditions(TEXT,SPEC,[preview("a"),preview("b")],{"a":"1","b":"2"})["anchors"][0]
    assert (row["status"],row["reason"]) == ("UNVERIFIED",R_NONE)
    # Legacy offline pack semantics cannot be silently redefined without versioning:
    # its exact recorded reason is NO PASSAGE FOUND IN PIECES READ, not all targets.
    evidence = build_evidence(TEXT,SPEC,{"1":["No match."]})
    obs = condition_observations(TEXT,SPEC,evidence,1)[0]
    assert evidence[0]["pieces_read"] == ["1"]
    assert (obs.status.value,obs.reason) == ("UNVERIFIED",R_NONE)
