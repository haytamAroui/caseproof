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
| signed export release | **no** | release acknowledgement function and trigger absent |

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

## What is missing for the export step

`docs/security/PR204_RELEASE_ACK_DEPLOYMENT_PREFLIGHT.md` records, from a read-only
inspection, that caseproof-dev does not have the release acknowledgement function or trigger
and holds zero release rows. The Web exports screen posts to
`/v2/matters/:caseId/briefs/:briefId/dossier/releases`, which is served by
`caseproof_dossier_export_release` from
`supabase/migrations/20261103080000_f6_reviewed_release_ledger.sql`, plus the fence in
`20261106210000_caseproof_release_acknowledgement_fence.sql`.

So the export step needs those two migrations applied to the existing project, and that
preflight document sets its own conditions before anyone applies them. This note does not
assume that approval.

## Exact rows and users for a scoped run, and their cleanup

Users: ephemeral GoTrue identities created and deleted through the Admin API only, never by
SQL insert into `auth.users` (see `scripts/verify_dev_ephemeral_auth.py`). The established
pattern uses a reviewer, a guest and a foreign identity; two suffice here (reviewer and
second account), and both are deleted at cleanup.

Rows, all scoped to one fixture run:

- `caseproof_dev_fixture_begin(p_run_id, p_owner, p_guest, p_foreign, p_sha, p_size)`
  registers the run in `caseproof._dev_journey_fixtures` and creates the synthetic org,
  matter and grants;
- `caseproof_docx_fixture_editor_grant(p_run, p_owner, p_case, true)` adds `draft:edit` for
  the reviewer only, and the same call with `false` revokes it;
- four sources uploaded to private storage for the one matter;
- `caseproof_dev_fixture_revoke(p_run_id, p_owner)`, then
  `caseproof_dev_fixture_cleanup(p_run_id, p_owner)`, which keeps its empty-Storage guard,
  then the storage objects removed and the two identities deleted.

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
