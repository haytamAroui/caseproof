# CaseProof v0.2.0 — final acceptance and DEV cutover

**Status:** local candidate work; not approval to merge, apply a migration, deploy, publish a tag, process confidential data, or claim legal certification. The earlier acceptance report records the original #310–#316 draft stack; it is not acceptance of the corrected batch.

## Exact evidence

- Baseline: `8f1034ac9065d54aee17aba108e2d0b51e417884` (draft #316; includes #315).
- Integrated repaired HEAD, timestamp, test commands, pass/fail/skip counts and artifact checksums: **local integrated acceptance completed** on `36aaedb1e74be48ddc52a545a0392b9c5f00e9f8`: 4,969 backend passed/34 skipped, 249 frontend unit tests passed, 188 Chromium tests passed (including packaged-navigation regressions), strict build/lint/types/contract checks passed. See `V0_2_0_UX_ACCEPTANCE_REPORT.md` for exact measurements and limitations. Initial cloud CI 27/28 passed; packaged probe corrected and revalidation pending. Live gates remain pending.
- F (data & contract) isolated verification: PostgreSQL 16.16 fresh disposable local cluster on loopback; replayed all 86 candidate migration files, inserted a real legacy matter before migration 86, compared v1 RPC definitions and original creation timestamp afterward, executed v1 hash paging and v2 exact microsecond/tied/anticorrelated ordering across pages; title normalization, owner/foreign/ungranted/revoked/deleted visibility, malformed and legacy cursor rejection, and prior retention/rights invariants all passed. Markers `F1_POSTGRES_CATALOG_PAGING_FOREIGN_UNGRANTED_REVOKED_DELETED_ANONYMOUS_DENIAL_PASSED` and `F1_POSTGRES_V1_COMPAT_V2_MICROSECOND_TIE_UNICODE_TITLE_HISTORY_PASSED`. Role claims were simulated inside a dedicated local database, not signed live Supabase Auth. Cluster stopped afterward.
- F isolated targeted Python regression run: 89 passed (one Starlette dependency deprecation warning); Ruff pass on affected backend files, strict mypy on five affected production modules pass. No production, shared DB, Requesty calls, confidential documents, public release, or original Windows checkout touched.

| Final gate | Required evidence at integrated HEAD | Status |
| --- | --- | --- |
| Review state / guarded navigation | Dirty reason/Word editor, queue switches and tabs, 51+ mixed findings, keyboard identity and save/recheck | Local integrated PASS |
| Design / scale | FR/NL each requested viewport and actual zoom; resolved contrast, force-colours, reduced motion, real evidence and screenshot; 50/52 fixture and visible first action | Local integrated PASS |
| Intake | 50th source and inventory editor focused, ambiguity remains unconfirmed, readback and guard | Local integrated PASS |
| Consent / advisory | Separate revision approval and selection, authorization denial/expiry/withdrawal, no spend with engine-only, no stale result, synthetic providers only | Local integrated PASS |
| Receipt / export | Populated scoped release and limitations, signed path/hash, partial state, visible primary download, rejected tampering, original bytes retained | Local integrated PASS |
| DB / contracts | F tests above, complete replay at final exact commit, generated schemas/TS match, no sealed migration edits | Isolated exact migration and local integrated contract PASS; live pending |
| Truth T1–T12 | Independent semantic IDs and known fixture facts; actual selected populated receipt, original canvas ancestor/pixel integrity, correct grants and selected D1; negative mutation checks, grayscale image and state labels | Local integrated PASS |
| Continuous checks | Locked backend suite, full frontend tests/build/lint/Playwright, all exact-head GitHub checks; no claims from intermediate green run | Local PASS; cloud CI pending |
| Real DEV live acceptance | Same merged HEAD, staged FR+NL synthetic 52 originals / 1,000 pages each, signed complete workflow with accurately partial scope and zero residual data | Explicit approval required; pending |

## Migration and rollback sequence (DEV only)

The draft migration `20261224120000_caseproof_matter_title_and_report_order.sql` is additive and has never been live-applied. It adds a nullable canonical title (no invented legacy title), projects real **creation** timestamp instead of falsely presenting ordinary workflow activity as updated time, retains the original invoker view's original six columns and signed-user RLS, and introduces `caseproof_workspace_reports_v2` beside the unchanged hash-ordered v1 RPC. The new server expects the v2 database response schema and will not reinterpret a v1 page as chronological. Existing v1 backend remains compatible with the new database.

1. Precondition: merged reviewed SQL at exact approved commit, green release checks, explicit current owner authorization for **caseproof-dev** project `ldwmocpxwskvhoojndrd`. Read the full live migration inventory and confirm exact reviewed predecessor SQL/ledger; the fresh chain count (86) is not a claim about historical live version numbers. Refuse on drift or already applied with different SQL. Do not repair the ledger, replay sealed files or use production.
2. Keep the existing backend/frontend pair deployed until the additive migration has completed; during the application cutover use a maintenance window, drain requests and coordinate frontend asset/version refresh. The existing v1 backend keeps using its old hash RPC. Do not deploy the new backend onto the unmigrated database or intermix old cached UI and new API: the HTTP catalog shape and pagination semantics changed together. Old `after=<64hex>` browser bookmarks reopen the first chronological page with an explicit localized notice; unknown malformed cursors remain invalid.
3. Apply the exact reviewed SQL through connected Supabase MCP only, after approval. Verify recorded migration, view invoker/barrier and grants/RLS, v1/v2 functions, creation/title projection, previous null rows and actual signed actor/foreign/revoke/deleted isolation. Use advisors and role catalog verification; do not confuse privileged SQL with real signed Auth. Do not log actual user titles, credentials, or source bytes.
4. Validate new paired API/UI on DEV, then run the separately authorized synthetic acceptance at the same merged commit. No paid provider calls are required for these migration gates. Keep v0.1.0 immutable.
5. On rollback, restore the previous API/UI **together**. The additive title column and v2 RPC can stay safely installed; the old backend's exact v1 RPC remains available and does not request the new view columns. Never remove titles or revert the migration ledger merely to roll back app code. If safety or live data drift is detected, stop and investigate an explicitly reviewed forward correction.

## Historical condition semantics (R11)

The signed condition engine already abstains when any declared targeted representation is unread, missing, warned or empty. The legacy offline pack searches only the bounded texts it managed to read, so its immutable historical `R_NONE / UNVERIFIED` expresses no literal term found in that subset, not exhaustive absence. Documentation now states the distinction; tests cover incomplete signed targets and historical legacy no-hit. Do not reclassify already preserved reports or upgrade either status to legal conclusions.

## Evidence update protocol

For every row above, append exact test path, head, tool exit status, scenario, expected/observed result, UTC time, and artifact identifier; mark skipped/blocked separately, including capability untested. Local intercepted HTTP fixtures verify frontend behavior and bounded contracts, not actual external AI correctness or cloud/Supabase delivery. Keep synthetic screenshot provenance and report hashes distinct from any official legal evidence or qualified signature.
