# Canonical fresh-install candidate — Supabase CLI

**Status:** canonical fresh-install order verified in isolated CI (21 December
2026, Step 5). This proves isolated fresh installation only; it does not modify
the shared `caseproof-dev` migration history or approve a pilot deployment.

## Context

GitHub tracks **78** SQL migrations in `supabase/migrations/`, and the pinned
`caseproof-dev` historical snapshot records **78** applied migration versions
with 19 remote-only and 19 local-only timestamps. Previously, the single
never-applied repo-only file `20261030114000_m05_ocr_sidecar_cleanup_fk.sql`
sorted before `20261030140000_caseproof_phase3_private_ocr_geometry.sql`,
blocking unmodified filename-order `supabase db reset --local --no-seed` and
requiring 27 deferred entries and ephemeral aliases.

In Step 5 (21 December 2026), that single never-applied file was moved verbatim
(zero SQL byte edits) to
`supabase/migrations/20261030140500_m05_ocr_sidecar_cleanup_fk.sql`, leaving all
73 SHA-256-locked applied sources and all 8 `db/historical_applied/` receipts
untouched.

## Canonical fresh profile and guarantees

`scripts.fresh_supabase_cli_profile` and `scripts.probe_supabase_cli_local`
validate historical SQL receipt integrity (`verify_migration_lineage`), create
a brand-new temporary **unlinked** Supabase project on isolated host ports,
start the official local stack without application migrations, copy the exact
bytes and **exact canonical filenames** of all **78** source migrations (0
deferred files, 0 ephemeral timestamp aliases), and execute
`supabase db reset --local --no-seed` under Supabase CLI **3.1.0**.
Both workflows must observe all 78 migrations applied in exact canonical
filename order and return a successful CLI reset, otherwise they fail closed and
upload a bounded, redacted JSON diagnostic.

**No applied historical migration is rewritten or renumbered.** The tests
receive no remote credentials, never invoke `migration repair`, and never
contact or mutate `caseproof-dev`. No original SQL, passwords, or raw CLI logs
are uploaded.

## Non-goals and follow-up gates

Temporary aliases must never be deployed to an existing project: they are
not approved historical versions. A clean local test would prove only that
this precise full-stack fresh profile is executable. It does not prove schema
equivalence to the 76-version live database, correctness of RLS or
`SECURITY DEFINER` privileges, an upgrade path from live history, backup and
restore, reviewer sign-off, or confidential-client pilot readiness.

ADR 0037 remains proposed. Independent architecture and security reviewers
must approve a durable fresh-install strategy and a **separate** upgrade
strategy before this becomes release-authorized. The missing PR #204
release-acknowledgement fence remains a separate coordinated deployment gate.

References: PRs #218, #220, #221; Supabase documentation:
https://supabase.com/docs/reference/cli/supabase-db-reset

### Historical version-gate note (12 November 2026)

An earlier candidate attempt proved that renaming early migrations breaks
`20261027202734_caseproof_m1_private_originals_storage.sql`, which checks for
version `20261027160745` in `supabase_migrations.schema_migrations`. Because all
78 tracked migrations now execute in canonical unmodified filename order, every
historical version check in the fresh-install chain is preserved natively.
