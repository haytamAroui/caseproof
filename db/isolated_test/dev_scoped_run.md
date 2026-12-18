# Scoped run on caseproof-dev: what the live catalogue says, and the runbook

Read-only catalogue reads on 18 December 2026 through the management API. No writes, no
migrations, no case content read.

## Live state of the existing project

| Object | State |
| --- | --- |
| `caseproof_dossier_export_release` | present, `SECURITY DEFINER`, executable by `authenticated` and `service_role` |
| `caseproof.dossier_releases` | `BEFORE INSERT` trigger `release_acknowledgement_fence` present |
| the four `caseproof_dossier_document_edit_*` RPCs | present |
| `caseproof_docx_fixture_editor_grant` | present, `service_role` only |
| `caseproof_dev_fixture_{begin,revoke,cleanup}` | present |
| permission constraints | already carry the `array_remove(...,'draft:edit')` shape |
| cases / orgs | 16 / 18, none synthetic |
| `_dev_journey_fixtures` | 9 rows, all with their org still present |
| storage bucket | `caseproof-originals-dev`, 25 objects |
| snapshots / draft revisions / releases | 0 / 0 / 0 |

Two conclusions follow directly.

**Signed export is supported today.** The release RPC is installed and the acknowledgement
fence is installed as a `BEFORE INSERT` trigger. `docs/security/PR204_RELEASE_ACK_DEPLOYMENT_PREFLIGHT.md`
is a read dated 12 November and no longer describes this project; it should not be cited as
current.

**The sanctioned fixture cannot run on this project.** `caseproof_dev_fixture_begin` carries
its empty-project precondition (`caseproof.cases` empty, `_dev_journey_fixtures` empty, bucket
empty), and dev holds 16 cases, 9 fixture rows and 25 objects. It refuses by design. The app
also has no create-organization or create-matter route, so there is no existing supported path
that produces a fresh scoped tenant on the shared project.

## What a scoped run therefore needs

`scripts/dev_scoped_tenant.py`, dry-run by default:

1. two ephemeral GoTrue identities, created and deleted through the Admin API only;
2. `--apply` seeds one organisation, two memberships (reviewer with `draft:edit`, second
   account with read only), one case and one matter grant, and writes a receipt holding every
   id it created;
3. the Web UI then does the rest: import four sources, review, correct in Word, reimport,
   recheck, invalidate, release;
4. `--cleanup --receipt` deletes only ids named in the receipt, children before parents.

The delete order is not guesswork. In the live catalogue every table below references
`caseproof.cases` or `caseproof.documents` with `NO ACTION`, so the case cannot be removed
while any of them holds a row: `_m2_brief_references`, `_m2_brief_events`, `_m2_brief_heads`,
`_m2_correction_plans`, `_m2_check_runs`, `_m1_exhibit_events`, `_m1_exhibit_heads`,
`_dev_journey_sources`, `matter_condition_specs`, `idempotency_records`, `audit_events`,
`_m2_brief_versions`, `document_versions`, `documents`, `_m1_matter_grants`, then `cases`,
`organization_members`, `organizations`. Snapshots, draft revisions, releases, editor reviews,
page jobs and rights policies cascade with the case.

## What is not established, and must be before a run

Deleting those journals may itself be refused: `audit_events` and the M2 tables are
append-only by design elsewhere in this codebase, and no read-only check can prove
deletability. So a fully clean scoped run on the shared project is not established yet. Either
the cleanup is exercised on a copy first, or the run accepts residual synthetic journal rows
scoped to a case that stays deleted-but-referenced, or the cycle moves to an isolated project.

The seed script has not been executed against the project. Its request shapes and its delete
order are covered by tests; the round trip is not.

## Runbook, once the above is answered

    # 1. identities (Admin API), then:
    uv run python scripts/dev_scoped_tenant.py --project-ref ldwmocpxwskvhoojndrd \
        --token-file <materialised token> --reviewer-id <uuid> --second-id <uuid> \
        --receipt /tmp/scoped-run.json --apply

    # 2. API, dev keys materialised per run and deleted after
    export CASEPROOF_DEV_PUBLISHABLE_KEY=...   CASEPROOF_DEV_AUTH_ADMIN_KEY=...
    export CASEPROOF_RECEIPT_HMAC_SECRET=...
    uv run uvicorn apps.api.dev_live_entry:app --host 127.0.0.1 --port 8000

    # 3. Web
    cd frontend && npm run dev      # http://127.0.0.1:5173

    # 4. walkthrough FR then NL, per db/isolated_test/web_run_commands.md
    # 5. cleanup
    uv run python scripts/dev_scoped_tenant.py --project-ref ldwmocpxwskvhoojndrd \
        --token-file <materialised token> --run-id <run id> --receipt /tmp/scoped-run.json --cleanup --apply
    # then delete the storage objects through the Storage API and the two identities through
    # the Admin API, and confirm counts are zero.
