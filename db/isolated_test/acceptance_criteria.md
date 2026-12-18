# Isolated test: acceptance criteria for document-editor authority

Scope: one isolated test project, the two fictional dossiers only. The product model is
unchanged; nothing here adds a permission, widens a whitelist, or touches the shared dev
project. Hosted work stays paused until the secure org token arrives.

## The criteria

**AC1 - one reviewer, one matter.** Exactly one designated test reviewer holds `draft:edit`
on the named fictional matter, granted by the authorised test administrator. Concretely: one
`caseproof._m1_matter_grants` row for that reviewer, on that case, with `role='reviewer'` and
`draft:edit` in its permissions.

**AC2 - the second account holds nothing.** The second isolated test account has no
`draft:edit` on any membership row and no matter grant on the case. Its review, reserve,
status and export attempts fail closed with `42501`.

**AC3 - no new permission.** No permission value is invented, and no whitelist is widened
beyond what portable migrations already carry.

**AC4 - no blanket grant.** No `_m1_matter_grants` row carrying `draft:edit` is created for
any case other than the named fictional one, and no other member's row is modified.

**AC5 - no fixture backdoor.** `public.caseproof_docx_fixture_editor_grant` and
`caseproof._dev_journey_fixtures` are absent from the project's catalogue.

**AC6 - no shared schema change.** Nothing is applied to the shared dev project, and no file
in `supabase/migrations` is modified by this work.

**AC7 - no guard bypass.** The four document-editor RPCs keep their guards exactly:
`security definer`, `search_path` pinned empty, JWT role and anonymity check on the three
user-facing calls, activation service-only with the named actor re-checked at activation
time.

## One consequence worth stating plainly

The RPC guard requires `draft:edit` on **both** the actor's `organization_members` row and
the case-scoped `_m1_matter_grants` row. So the reviewer's org membership row must carry
`draft:edit` as a precondition. That does not make the grant org-wide in effect: every edit
also needs the matter grant, which exists only for the named fictional case, so the
confinement comes from the matter row. AC1 and AC4 are met by scoping the matter grant and
leaving every other row untouched, not by dropping the org-level action, which would leave
the RPCs uncallable.

## How each criterion is checked

| Criterion | Check | Expected |
| --- | --- | --- |
| AC1 | `select count(*) from caseproof._m1_matter_grants where user_id=<reviewer> and case_id=<fictional case> and active and role='reviewer' and permissions @> array['draft:edit']` | 1 |
| AC2 | same query for the second account, plus a review RPC call | 0 rows, `42501` |
| AC3 | diff of the portable migrations touched | empty |
| AC4 | `select count(*) from caseproof._m1_matter_grants where case_id <> <fictional case> and permissions @> array['draft:edit']` | 0 |
| AC5 | `select proname from pg_proc where proname='caseproof_docx_fixture_editor_grant'` | 0 rows |
| AC6 | `git diff --stat supabase/migrations` and the shared project untouched | empty |
| AC7 | `tests/test_document_edit_guards.py` | 9 passing |

The table above is the rehearsal script for the isolated project. None of it has been run
against a hosted project.
