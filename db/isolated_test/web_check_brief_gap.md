# Web check 404: what is measured, what was ruled out, and where it can still fail

Measured on caseproof-dev, 18 December 2026, with the official Web UI and the scoped synthetic
tenant (case 46d2ff06-3caf-4c12-89b8-4be5a616a16d).

## What happens

1. Intake registers four originals. The draft DOCX becomes a document version,
   `ec6d05a4-3183-4f70-994e-b1f1b63d183b`, with role `draft`.
2. Inventory confirmation posts to
   `/v2/matters/<case>/briefs/<draft version id>/dossier/confirmation` and succeeds: 200, a
   stored `dossier_confirmations` row, and the UI shows "saved and freshly read back".
3. "Run explicit check" posts to
   `/v2/matters/<case>/briefs/<same draft version id>/dossier/checks` and gets **404** after
   about 9 s, body `{"error":"not_found"}`, with no snapshot row. The client treats 404 as
   session revocation, so the screen returns to sign-in.

## The M2 brief graph is not involved, and publishing a brief is not the fix

An earlier version of this note claimed the check resolves a brief version from the M2 brief
graph. That is disproven:

- the only definition of the context RPC is `public.caseproof_dossier`
  (`supabase/migrations/20261031234906_dossier_draft_revisions.sql`), and nothing after that
  migration replaces it. Its `context` branch returns the bundle signature and the latest
  confirmation; `dossier_current_signature()` hashes `caseproof.documents`/`document_versions`
  only;
- the inventory screen already calls that same action and the same source read
  (`WorkspaceIntake.context` -> `store.rpc(..., "context")` then `store.sources(...)`), and it
  answers 200 for this case. `DossierStore.load` starts with exactly those two calls, with the
  same arguments, so neither can be the 404;
- `_m2_brief_versions` and `_m2_check_runs` are read only by the M2 facade
  (`litigation_check_app.py` -> `postgres_litigation_check_store.py`) and the disposable review
  stores. They being empty is the normal state of a Web-intake case.

`load()` also requires exactly one source with `role == "draft"` and `version_id == brief`
(`apps/api/dossier_journey.py`). A published M2 `brief_version_id` is not a document version id,
so addressing the check with it turns today's failure into a guaranteed one.

## Where the masked 404 can still come from

`DossierStore.rpc` collapses upstream 400/401/403/404 into one masked 404. After the context and
source reads, `load()` does the document work and finally writes the snapshot through the same
RPC with `p_action='snapshot'`. Two refusals in that function are reachable, and both were
indistinguishable from a denial:

- `42501` (403) `draft outside matter` - the addressed id is not a draft document version of
  this case at check time;
- a payload the database refuses to execute (400), for example a serialized snapshot carrying a
  character `jsonb` cannot represent.

Both used to end a valid reviewer's session. `apps/api/dossier_journey.py` now records one
server-side line per refusal, `dossier upstream refused stage=<stage> upstream=<status>
code=<sqlstate>`, carrying no case, version, request or source identifier, no payload and no
upstream message text, and it answers 503 instead of the masked 404 when the upstream could not
execute the request (400). Authorization denials still answer the same masked 404.

## What to measure next

Re-run the explicit check against the same case and read the server log:

- `stage=snapshot upstream=400 code=22P05` - the serialized report carries a character `jsonb`
  cannot store, so the defect is in what the report puts in the snapshot, not in the identity;
- `stage=snapshot upstream=403 code=42501` - the addressed id stopped being the case's draft
  version between the intake readback and the check;
- `stage=context ...` or `stage=sources ...` - an upstream read that the intake readback does
  not exercise at that moment.

## Not to be changed by relaxing anything

- the confirmation contract stays as it is;
- the check contract stays as it is;
- a denial keeps answering the masked 404, and nothing about the refusal is told to the
  browser.

## NL, unverified

The check body carries `draft_language` and `source_languages`
(`VerificationOptions`). Whether the Web UI sends Dutch metadata decides whether NL targets are
assessed or silently left unassessed. Measure it when NL runs rather than assuming either way.
