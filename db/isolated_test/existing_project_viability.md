# Running the authentic Web cycle on caseproof-dev: read-only viability

Read-only reconciliation, 18 December 2026. No writes were made, no migration is implied by
this note, and no shared configuration change is proposed here.

## Verdict by stage

| Stage | Viable on caseproof-dev today | Evidence |
| --- | --- | --- |
| import, inventory, page findings | yes | standard signed routes, no schema gap found |
| anomaly review, saved decision | yes | signed review roundtrip already runs on dev |
| Word correction, reimport, recheck | yes | document-wide authorization applied to dev only |
| decision invalidation after exhibit change | yes | same draft/activation ledger |
| second-account denial | yes | existing outsider-identity pattern |
| signed export release | unknown, likely yes | release table exists; the acknowledgement fence is the dated gap |

## What is already installed on the existing project

`docs/STATUS.md`, section *5 November 2026 - Phase A/B signed document-wide DOCX engineering
acceptance*: the exact document-wide authorization was deployed to caseproof-dev only under
Supabase migration `20261105081249`, with RLS enabled, no direct anon or authenticated table
reads or writes, actor-bound review and reservation, a separate fresh `draft:edit` status and
trusted readback activation. The same section records a live signed engineering run that
passed (actions run 42008220354) covering review, lost-acknowledgement reconciliation, signed
activation, mandatory fresh recheck, historical original integrity, `draft:edit` revocation
and zero residual fixture cleanup.

That is the whole correction path. It exists on the existing project; no new project and no
new schema are needed for it.

## The export step, and what the dated read does and does not say

`docs/security/PR204_RELEASE_ACK_DEPLOYMENT_PREFLIGHT.md` is a read dated 12 November 2026.
It states that caseproof-dev does not have the release **acknowledgement function or
trigger**, and that there are zero release rows in the development table. That second half
implies the release table itself exists there, so the release route is probably usable today
and the acknowledgement **fence** is the part that was missing.

The two are different objects and should not be merged into one verdict:

- `caseproof_dossier_export_release` and `caseproof.dossier_releases` come from
  `supabase/migrations/20261103080000_f6_reviewed_release_ledger.sql`, and the Web exports
  screen posts to `/v2/matters/:caseId/briefs/:briefId/dossier/releases`;
- the fence comes from `20261106210000_caseproof_release_acknowledgement_fence.sql` and adds a
  database-side check that the bound actor matches the release row. Without it the API still
  demands `release_acknowledged: true` and freezes the acknowledgement in its own manifest,
  but the database no longer independently enforces it.

So the honest position is: the export step may work on the existing project today, minus
database-side enforcement of the acknowledgement, and a read taken on 12 November cannot
settle what is installed now. What settles it is a read-only catalogue check for
`to_regprocedure('public.caseproof_dossier_export_release(...)')`, the trigger on
`caseproof.dossier_releases`, and the current row counts. No such read has been taken, and
this note does not treat the dated one as current.

## Exact rows and users for a scoped run, and their cleanup

Users: **three**, not two. `caseproof_dev_fixture_begin` takes `p_owner`, `p_guest` and
`p_foreign`, requires them distinct, and refuses with `42501` unless all three exist in
`auth.users` with an address matching `caseproof-ci-%@example.com` and a confirmed email.
They are created and deleted through the Admin API only, never by SQL insert into
`auth.users` (see `scripts/verify_dev_ephemeral_auth.py`).

The roles map onto the journey without extra identities: the owner is the reviewer, the guest
is the same-organisation second account (it gets `case:read, evidence:read` and no
`draft:edit`, so it is the denial case), and the foreign identity sits in a second
organisation, which is the matter-isolation case.

`begin` also refuses unless the project looks empty: no row in `caseproof._dev_ci_fixture`,
**no row in `caseproof.cases`**, and no object in the `caseproof-originals-dev` bucket. On a
shared project that condition is a real constraint, not a formality.

What `begin` creates: two organisations, three membership rows, one case, one document, one
version (`text/plain`), and one reviewer matter grant on the owner with
`case:read, evidence:read, evidence:upload, draft:check, review:request`. It does **not**
grant `draft:edit`; that comes from `caseproof_docx_fixture_editor_grant`.

Rows, all scoped to one fixture run:

- `caseproof_dev_fixture_begin(p_run_id, p_owner, p_guest, p_foreign, p_sha, p_size)`
  registers the run in `caseproof._dev_journey_fixtures` and creates the synthetic org,
  matter and grants;
- `caseproof_docx_fixture_editor_grant(p_run, p_owner, p_case, true)` adds `draft:edit` for
  the reviewer only, and the same call with `false` revokes it;
- four sources uploaded to private storage for the one matter;
Cleanup order, and it is order-dependent:

1. `caseproof_docx_fixture_editor_grant(p_run, p_owner, p_case, false)` to drop `draft:edit`;
2. `caseproof_dev_fixture_revoke(p_run_id, p_owner)`, which marks the owner's matter grant
   inactive;
3. delete the stored original through the **Storage API**, never by SQL, because
   `caseproof_dev_fixture_cleanup` raises `55000` while the object still exists;
4. `caseproof_dev_fixture_cleanup(p_run_id, p_owner)`, which deletes the matter grants,
   versions, documents, case, the three membership rows, the registry row and both
   organisations;
5. delete the three identities through the Admin API.

**Scope limit worth stating before anyone plans a run.** That cleanup reverses the M1 fixture
only; the migration says in terms that it does not touch M2 immutable journals. A Web journey
through briefs, snapshots, draft revisions, review decisions, audit events and releases
creates M2 rows that this function leaves behind, and the case delete in step 4 can be
blocked by them. So the sanctioned cleanup is a match for the M1 positive fixture, not for
the dossier cycle, and an M2 journey on the shared project would need its own reviewed
cleanup path or an isolated project.

Function signatures are from `supabase/migrations/20261027214851_caseproof_m1_dev_live_positive_fixture_rpc.sql`;
the run registry is from `20261028081227_caseproof_dev_signed_matter_txt_ingestion.sql`.

## Shared configuration and data changes

For the correction cycle: none. No Auth setting, no bucket, no grant and no table changes.
The only credentials needed are the existing publishable key and the protected server-side
keys the Web API already reads.

For the export step: the two migrations above, and nothing else found.

## What has to be decided before any write

1. Approval for one bounded synthetic write run on the shared dev project (two ephemeral
   identities, one fixture run, one matter, four sources), with the cleanup above. That is a
   shared-project write and is not covered by any existing grant.
2. Whether signed export is in scope for the dev run. If yes, the two release migrations need
   their own approval for that project. If no, the proof splits: the authentic UI cycle runs
   on dev through decision invalidation, and the signed export stays a local or disposable
   fence result until someone approves the deployment.
