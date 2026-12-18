"""Does an isolated project carry the RPCs the signed Web routes actually call?

The release and document-edit routes call PostgreSQL functions by name. If one is absent
the route fails at request time with an opaque error, so a test deployment must be able to
ask the question directly, before anyone points a browser at it.

This module only reads the catalogue. It creates nothing, grants nothing and never touches
the shared dev project.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol

# Provisioned by portable supabase/migrations.
DRAFT_RPCS = (
    "caseproof_dossier_draft_reserve",
    "caseproof_dossier_draft_activate",
    "caseproof_dossier_draft_recovery",
    "caseproof_dossier_export_release",
)
# NOT in supabase/migrations: only the DEV_ONLY document-editor migration and the
# historical applied copy define them.
DOCUMENT_EDIT_RPCS = (
    "caseproof_dossier_document_edit_reserve",
    "caseproof_dossier_document_edit_activate",
    "caseproof_dossier_document_edit_review",
    "caseproof_dossier_document_edit_status",
)


class _Connection(Protocol):
    def execute(self, query: str, params: tuple[Any, ...] = ...) -> Any: ...


def present_rpcs(connection: _Connection, names: Iterable[str]) -> set[str]:
    rows = connection.execute(
        "select p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'public' and p.proname = any(%s)",
        (list(names),),
    ).fetchall()
    return {row[0] for row in rows}


def missing_rpcs(connection: _Connection, names: Iterable[str]) -> list[str]:
    wanted = tuple(dict.fromkeys(names))
    found = present_rpcs(connection, wanted)
    return [name for name in wanted if name not in found]


def _main(argv: list[str]) -> int:
    import sys

    import psycopg

    if "--dsn" not in argv:
        print("usage: python -m apps.api.isolated_schema_check --dsn <postgres-url>", file=sys.stderr)
        return 2
    dsn = argv[argv.index("--dsn") + 1]
    with psycopg.connect(dsn) as connection:
        missing = missing_rpcs(connection, DRAFT_RPCS + DOCUMENT_EDIT_RPCS)
    if missing:
        for name in missing:
            print(f"missing: {name}")
        print("ISOLATED_SCHEMA_INCOMPLETE")
        return 1
    print("ISOLATED_SCHEMA_COMPLETE: eight signed-route RPCs present")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
