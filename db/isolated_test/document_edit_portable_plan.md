# Document-editor RPCs: guards, and the smallest portable plan

Investigation only. Nothing here has been applied to a hosted project, and the dev-only SQL
is not an instruction to apply it as-is to isolation.

## Guard inventory

Source: `docs/security/DEV_ONLY_APPLIED_DOCX_AUTH_MIGRATION_20261105081249.sql`.

| RPC | caller | grant |
| --- | --- | --- |
| `caseproof_dossier_document_edit_review` | user JWT | `authenticated` |
| `caseproof_dossier_document_edit_reserve` | user JWT | `authenticated` |
| `caseproof_dossier_document_edit_status` | user JWT | `authenticated` |
| `caseproof_dossier_document_edit_activate` | server | `service_role` |

Authority is deliberately split. Review, reserve and status act as `auth.uid()` and require:

1. `auth.jwt()->>'role' = 'authenticated'` and `is_anonymous` not true;
2. an active `caseproof.organization_members` row for the actor carrying
   `case:read, evidence:read, finding:write, review:request, draft:edit`;
3. an active `caseproof._m1_matter_grants` row for that actor on that case with
   `role='reviewer'` and `case:read, evidence:read, evidence:upload, draft:check,
   review:request, draft:edit`;
4. the case not deleted, and 64-hex digests plus a rationale of 10 to 2000 characters.

Activation is service-only, takes the actor explicitly as `p_actor`, and re-reads that
actor's membership and matter grant at activation time, so a permission revoked between
review and activation fails closed with `42501`. Every RPC is `security definer` with
`set search_path=''`.

Failure codes are part of the contract: `42501` unavailable or revoked, `23505` replay
conflict or stale snapshot, `22023` source mismatch.

## What is not portable

The four RPCs depend only on portable objects (`retention_write_guard`, `_m1_matter_grants`,
`organization_members`, `cases`, `document_versions`, `dossier_snapshots`,
`dossier_current_signature`, `dossier_draft_revisions`, `audit_events`, `auth.uid()`).

The non-portable part is one function: `public.caseproof_docx_fixture_editor_grant`. It is
service-only, requires a row in `caseproof._dev_journey_fixtures` for the run and owner, and
it is the only code path that writes `draft:edit` into a membership row. That is a test
backdoor with its own guard, and it must not travel to an isolated project.

## Smallest legitimate portable plan

One migration, applied to a test project only, containing:

1. the same fail-closed permission-whitelist extension, keeping its `55000` guard so an
   unexpected constraint shape stops the migration instead of widening it;
2. `caseproof.dossier_document_edit_reviews` with RLS on, all table privileges revoked, and
   the `retention_write_guard` trigger;
3. the four RPCs unchanged, including their digests, error codes and grants;
4. nothing else. No fixture-grant function, no `_dev_journey_fixtures` reference.

That is the whole delta: the four functions and their table are portable as written; only
the test backdoor beside them is not.

## The one decision this cannot settle

Today `draft:edit` reaches a membership row only through the fixture-grant function. A
portable plan therefore needs a legitimate way for an owner or administrator to grant
`draft:edit` to a named reviewer on a named matter. That is a product decision about who may
authorise document-wide editing, and it belongs to the user. Inventing a grant path here
would create exactly the kind of backdoor this plan exists to keep out.

## Negative tests

Static, runnable now (`tests/test_document_edit_guards.py`, 9 passing):

- the dev-only file defines all four RPCs, and no file in `supabase/migrations` does;
- the fixture-grant backdoor is absent from every portable migration;
- each user RPC keeps its JWT role and anonymity guard;
- each RPC keeps the org-membership and reviewer matter-grant checks with `draft:edit`;
- activation stays service-only, drops `auth.uid()`, and re-checks the named actor;
- each RPC is granted to exactly one role, is `security definer`, and pins `search_path`;
- the permission extension fails closed with `55000` on an unexpected constraint shape.

Needs a live project (not run anywhere):

- anon and authenticated non-members rejected with `42501`;
- member without `draft:edit`, and reviewer without `draft:edit`, rejected with `42501`;
- replay with a changed digest rejected with `23505`, stale snapshot `23505`, source
  mismatch `22023`;
- revocation between review and activation rejected at activation with `42501`;
- `caseproof_docx_fixture_editor_grant` absent from the project's `pg_proc`.

## Prerequisite

An isolated project with the portable migrations applied, a server-side service-role
credential for activation, a project-pinned Auth check, and the decision above on who may
grant `draft:edit`. Until the last item is answered, the portable migration would install
functions nobody can legitimately call.
