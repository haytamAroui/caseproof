# Isolated test schema: the ordered path and its one real gap

A hosted isolated project needs more than a ref and a key. The signed Web routes call
PostgreSQL functions by name, and they do not all come from the same place.

## What the routes call, and where it is defined

| RPC | defined in | portable |
| --- | --- | --- |
| `caseproof_dossier_draft_reserve` | `supabase/migrations/20261031234906_dossier_draft_revisions.sql` | yes |
| `caseproof_dossier_draft_activate` | same file | yes |
| `caseproof_dossier_draft_recovery` | `supabase/migrations/20261103033846_f5_dossier_correction_recovery.sql` | yes |
| `caseproof_dossier_export_release` | `supabase/migrations/20261103080000_f6_reviewed_release_ledger.sql` | yes |
| `caseproof_dossier_document_edit_reserve` | `docs/security/DEV_ONLY_APPLIED_DOCX_AUTH_MIGRATION_20261105081249.sql` and `db/historical_applied/20261105081249_caseproof_document_wide_docx_editor_dev_authorization.sql` | **no** |
| `caseproof_dossier_document_edit_activate` | same | **no** |
| `caseproof_dossier_document_edit_review` | same | **no** |
| `caseproof_dossier_document_edit_status` | same | **no** |

The document-editor functions are the Word correction and reimport path. They exist only in
a DEV_ONLY migration and its historical applied copy, so an isolated project would not have
them from `supabase/migrations` alone.

## Dependency closure

The document-editor SQL references these objects outside itself:
`caseproof.retention_write_guard`, `caseproof._dev_journey_fixtures`, `caseproof.cases`,
`caseproof.organization_members`, `caseproof.document_versions`, `caseproof.dossier_snapshots`,
`caseproof.dossier_confirmations`, `caseproof.dossier_current_signature`,
`caseproof.dossier_draft_revisions`, `caseproof.audit_events`, plus `auth.uid()` and the
`authenticated` / `service_role` roles. Every one of those is created by a file in
`supabase/migrations`:

- `caseproof.retention_write_guard` - `20261030155817_matter_retention.sql`
- `caseproof._dev_journey_fixtures` - the `*_dev_*` fixture migrations (e.g.
  `20261028081227_caseproof_dev_signed_matter_txt_ingestion.sql`)
- the remaining tables - the tenant, dossier and draft-revision migrations
- `auth.uid()` and the `authenticated` / `service_role` roles - Supabase itself

So the ordered path needs no new SQL. Apply `supabase/migrations` in filename order, then
apply the document-editor file, then run the check.

## What the local rehearsal does not prove

Two harness limits, stated so nobody reads more into them:

- The disposable CI database is built by the `scripts/verify_*` seed chain, not by
  `supabase/migrations`, so it has no `caseproof.retention_write_guard` and no
  `caseproof_dossier_*` functions at all. Applying the document-editor SQL there stops at
  its first trigger. That failure is a property of the harness, not of the schema.
- Replaying `supabase/migrations` onto bare PostgreSQL fails for 68 of 76 files because the
  migrations assume Supabase's `auth` and `storage` schemas and its `anon`, `authenticated`
  and `service_role` roles. A faithful rehearsal needs a real project.

The closure above is therefore code evidence, not an exercised run. Applying this path to a
hosted isolated project is the step that would turn it into a measured result.

## The check

```python
from apps.api.isolated_schema_check import DOCUMENT_EDIT_RPCS, DRAFT_RPCS, missing_rpcs
missing_rpcs(connection, DRAFT_RPCS + DOCUMENT_EDIT_RPCS)   # must be empty
```

It only reads `pg_proc`. It creates nothing, grants nothing, and never touches the shared
dev project.

## What is not done here

Nothing in this directory has been applied to any hosted project. The disposable rehearsal
of step 3 is blocked in the CI-seeded database by the missing retention guard, which is a
prerequisite of the schema, not a defect in this path.
