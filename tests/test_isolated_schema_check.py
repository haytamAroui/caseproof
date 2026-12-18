"""The schema check must report exactly what is missing, never assume."""
from __future__ import annotations

from apps.api.isolated_schema_check import (
    DOCUMENT_EDIT_RPCS,
    DRAFT_RPCS,
    missing_rpcs,
)


class _Cursor:
    def __init__(self, names: set[str]) -> None:
        self._names = names

    def fetchall(self) -> list[tuple[str]]:
        return [(name,) for name in sorted(self._names)]


class _Conn:
    def __init__(self, names: set[str]) -> None:
        self._names = names

    def execute(self, query: str, params=()) -> _Cursor:  # noqa: ANN001
        return _Cursor(self._names & set(params[0]))


def test_portable_rpcs_are_the_four_draft_and_release_functions():
    assert DRAFT_RPCS == (
        "caseproof_dossier_draft_reserve",
        "caseproof_dossier_draft_activate",
        "caseproof_dossier_draft_recovery",
        "caseproof_dossier_export_release",
    )
    assert DOCUMENT_EDIT_RPCS == (
        "caseproof_dossier_document_edit_reserve",
        "caseproof_dossier_document_edit_activate",
        "caseproof_dossier_document_edit_review",
        "caseproof_dossier_document_edit_status",
    )


def test_a_project_with_only_the_portable_set_reports_the_editor_missing():
    conn = _Conn(set(DRAFT_RPCS))
    assert missing_rpcs(conn, DRAFT_RPCS) == []
    assert missing_rpcs(conn, DOCUMENT_EDIT_RPCS) == list(DOCUMENT_EDIT_RPCS)


def test_nothing_present_reports_everything_and_duplicates_are_collapsed():
    conn = _Conn(set())
    assert missing_rpcs(conn, DRAFT_RPCS + DRAFT_RPCS) == list(DRAFT_RPCS)
