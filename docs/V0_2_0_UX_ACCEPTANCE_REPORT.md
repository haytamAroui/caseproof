# CaseProof v0.2.0 — integrated UX/UI acceptance

**Baseline release:** `v0.1.0` (`88a734ee6ab9e2b54f9f684328668ab356ff125d`), unchanged.
**Draft stack baseline:** PR #316 `8f1034ac9065d54aee17aba108e2d0b51e417884`.
**Tested implementation:** `36aaedb1e74be48ddc52a545a0392b9c5f00e9f8` (all six workstreams plus the packaged-navigation follow-up; this documentation commit does not alter runtime code).
**Date:** 24 December 2026. Local Windows Chromium and native WSL Python/Node. All fixtures synthetic; no production writes, live database changes or paid AI calls.

This supersedes the earlier draft-stack acceptance report. A passing test is not a representation of a verified legal conclusion or released product. The current report does not authorize merge/deployment or migration application.

## 1. Integrated scope and original plan crosswalk

The existing #310–#316 draft chain is preserved. The final corrective branch is based directly on the original #316 head. The integrated changes must land together with the existing chain; the intermediate draft heads are not independently certified by this report. All original 27 milestones were revisited against the Design Reference v1.3 and the previous audit.

| Plan | Implemented and exercised |
| --- | --- |
| M0.1 | Shared queue projection and exact page resolver; mixed-category pagination and target navigation. |
| M0.2 | Scoped draft protection including browser Back/Forward, logout, raw replacement, legal selection/filter, and approval before edition creation. No rationale transfer across source or revision. |
| M0.3 | Source-keyed exhibit selector, keyboard traversal, current-source preservation and distinct finding navigation. |
| M0.4 | Labels distinguish identity, physical-page mapping, fidelity and legal/human support. No misleading combined state. |
| M1.1 | BLUEPRINT remains the authoritative light-only design contract; versioned design and existing documentation pointers. |
| M1.2 | Canonical tokens, CSS cleanup, resolved contrast checks and mutation tests. |
| M1.3 | Semantic hooks rather than translated accessible-name CSS selectors; FR/NL/EN browser selectors. |
| M1.4 | Shared primitives, semantic border shapes, neutral file chips, readable controls and focus. |
| M1.5 | Locale coverage across intake, review, protected consent, exports, matter/reports and viewer controls; names of originals remain exact. |
| M1.6 | One workflow navigation with responsive collapse, keyboard focus and separate global/step meaning. |
| M2.1 | One rights drawer, exact version/receipt identifiers, focus and explicit assistance/reconciliation. |
| M2.2 | Unified bounded source ledger, append by digest, collisions require explicit replacement, sticky next action, pending upload/readback fences. |
| M2.3 | Single active inventory editor, exact PDF and part-bound pending mappings, no transfer or implicit confirmation, issue-first search/jump. |
| M3.1 | Revision-specific consent, engine-only no-call path, explicit fresh grant, no silent re-dispatch, withdrawal pending across routes, lost acknowledgments remain fail-closed. |
| M3.2 | Concise overview and URL-synced tabs; dossier-level coverage/AI separated from the active finding. |
| M3.3 | Two reader panes on laptop, one-action focus into actual original proof, first-fold single-pane switcher at narrow widths, no horizontal overflow in tested FR/NL matrix. |
| M3.4 | Consolidated legal sources, explicit edition provenance and scoped advice; edition change cannot create a revision before discard approval. |
| M3.5 | Empty report recovery and signed-session navigation/recovery regressions. |
| M4.1 | Delta rows keyed to exact canonical evidence; removed/mismatched bindings do not become resolved; new revision mandates recheck. |
| M4.2 | Structured/native Word candidate controls, unsaved editing guard, exact activation and recovery routes; no implied full Word fidelity in browser. |
| M4.3 | Primary selected-release download and partial-scope notice preceding long source manifest; bounded disclosure/history, hash-bound download. |
| M4.4 | Localized four-part review receipt in DOCX/Markdown, original page/source attribution, explicit human decisions and scope; raw state preserved and Markdown input inert. Existing signed manifest and historical bytes unchanged. |
| MD.1 | Draft additive migration: normalized nullable titles, real creation timestamp and separate chronological v2 RPC while preserving v1. Isolated PostgreSQL replay passed. |
| MD.2 | Scoped matter names/search, chronological reports, composite cursor, legacy bookmark reset and truthful errors. |
| MD.3 | Reconciled historical UNVERIFIED semantics with signed engine abstention; no retroactive reclassification. |
| M5.1 | Populated T1–T12 truth fixtures, actual AI border/state and consent gate, real source rendering, actor/time, selected partial release and forbidden claims. |
| M5.2 | All seven FR/NL viewport combinations, genuine Chromium 200% zoom, original raster content, 52/50-source scale, export positioning, axe, forced-colors and reduced-motion. |

## 2. Measured local UX evidence

The benchmark uses a frozen synthetic 120-finding report with selected, mapped `ref-002`, mixed PDF SHA-256 `083ee38e77feeb68d8683e39b266769f361fa68c854e9f8ad5ed8af3ea8e14f0` (1,586 bytes). Numbers below are measured on the final layout code (isolated integration run at 15:55 UTC); timings are not production SLAs. Values in the final complete run may differ slightly with browser scheduling.

| Surface | Corrected measurement |
| --- | --- |
| Sources, 52 originals, desktop | Document height 959 px; sticky next action bottom y=869 of 900. |
| Inventory, 50 prebound PDF entries | 1,592 px document height; 3 mounted selects, exactly one active editor. |
| Review 1440×900 FR/NL | Draft width 476, source pane 400 px. Original renders in split mode, initial top y842/866; 0 required actions to reach visible top. |
| Review 1366×768 FR/NL | Draft width 656, source pane 400. Initial source starts below fold (y907/931); visible Source focus at y415, one click scrolls/focuses original to y12. |
| Review 1280×844 FR/NL | Draft width 570, source pane 400; same explicit one-click source focus, original y12. |
| Review 1024×768 and 768×1024 FR/NL | Single-pane switcher y105–118, one tap, original canvas y344–345. |
| Review 390×844 FR/NL | Switcher y103/116; one tap; actual canvas y462/488. |
| Review 320×844 FR/NL | Switcher y103/116; one tap; actual canvas y522/523. Long bilingual status wraps. |
| All 14 viewport combinations | 0 horizontal overflow; nonwhite source canvas pixels 1,205–18,626; exact proof reachable with 0–1 actions. Local layout-to-ready proof 154–288 ms on this small synthetic PDF only. |
| Signed export, 2 vs 52 original sources | Desktop Download y355 both; mobile y484 both; 0 px delta; scope visible before action. |
| Accessibility | Axe serious/critical FR and NL: 0; forced-colors overflow 0. Resolved 42 CSS contrast pairs pass; controls ≥3:1. |
| Genuine 200% Chromium tab zoom | Actual browser zoom 2.0, CSS viewport 1422×804/DPR1 → 711×402/DPR2; visualViewport.scale remains 1 (not pinch, not mere resize). FR/NL switcher y103/116, real original canvas y344; 27,806 nonwhite pixels, overflow 0. Valid FR compositor screenshot captured separately; NL proof is DOM/canvas evidence rather than screenshot. |

This benchmark does not claim that every page is entirely visible without scrolling or that every document is legible. The prior 720×450 viewport-only test is now labeled narrow reflow, not 200% browser zoom. Physical iOS Safari and practitioner visual/Word print fidelity are untested by this local Chromium run.

## 3. Corrective quality and release checks

| Gate | Evidence |
| --- | --- |
| Full backend suite | 4,969 passed, 34 skipped (5,003 collected), 17 warnings, 396.39 s on c5d0e7f; no subsequent production backend, migrations or backend test changes (verified diff); the packaged browser probe script changed and its targeted loopback regressions were rerun. No live tests inferred from skips. |
| Backend contracts and architecture | Ruff, architecture checker and generated frontend contract pass. Strict mypy 12 affected production modules/contrast script pass. Existing disposable scripts are not blanket strict-mypy-clean; CI does not require that unsupported broader target. |
| Migration | `20261224120000_caseproof_matter_title_and_report_order.sql`, SHA-256 `63877c2f76c157d317a29b7782139825eb435240889c9ad4cb1f71a3661090f3`; isolated PostgreSQL 16 fresh replay of all 86 candidate migration files passed (legacy row, v1 compatibility, exact v2 ordering, foreign/revoked/deleted isolation, role claims simulated). No live database application. |
| Frontend | Final strict native WSL policy/contract/lint/typecheck/unit/build: PASS: 44 files, 249/249 tests; policy, generated contracts, ESLint, Prettier, strict types and production build; exit 0.. |
| Browser | Final Chromium regression, synthetic fixtures and local API evidence-status test: PASS: 188/188 tests on exact final implementation, 1.9 minutes, 0 failed, 0 skipped; exit 0.. |
| Exact revision and engine authority | Regression tests cover wrong identity, stale drafts/receipts, lost consent DELETE, historical snapshots, evidence mismatch and no AI authority upgrade. |
| Signed DOCX and Markdown | Real locally generated synthetic signed DOCX downloaded and digest-matched in both languages; partial-scope and artifact binding preserved, tamper regressions and injection-safe Markdown. No claim of qualified electronic signature. |

During integration the browser exposed two obsolete closed viewer fixture assumptions, old mobile navigation selector, deliberate 404 incorrectly claimed as an accepted recheck, and genuine laptop proof visibility/NL 320px overflow. The fixtures now represent actual contracts; product changes establish reachable original focus and wrapping rather than disabling assertions. The final exact local matrix passed, including genuine zoom, 14 viewport combinations, and the isolated real API evidence-status test.

### Cloud-check follow-up (17:21 CET)

On the first published head `d1b9235`, 27 of 28 pull-request workflows succeeded. The packaged disposable workflow (`51620017862`) reached actual synthetic signed DOCX download, manifest digest match and reopen, then failed on an obsolete navigation landmark in `scripts/packaged_dossier_probe.py`. The new contextual menu replaces that landmark. The new 390px reproduction also found the sticky reader switcher intercepting the expanded menu. The production fix elevates the open workflow menu above the reader only while expanded. The acceptance probe now follows that menu (desktop or collapsed mobile), asserts the catalogue URL, selects the exact matter ID and keeps all historical reopening, confidential isolation, signature and authorization assertions. No forced click, direct URL bypass, skipped test or relaxed policy.

- Before fix: mobile real-browser click blocked by sticky Queue button; after fix desktop and 390px historical catalogue/reopening tests passed.
- Exact Python helper exercised against actual built local app using synthetic routes (1600px and 390px), both passed, with active session and the historical read-only state.
- Packaged selected-advisory opt-in browser tests 3/3 passed with synthetic loopback traffic. Full local Docker/Supabase packaging is not available on the Windows host, so the complete packaged job remains an explicit cloud gate.
- Full browser suite 188/188 on `36aaedb`; 249/249 frontend units, lint, types, architecture, contracts, contrast and build passed again. Production backend and migration unchanged from previous full suite.

## 4. Remaining release gates

1. Publish one integrated candidate to the final draft stack, then run full cloud CI on that exact tree; no claim that the old draft-head CI validates these changes. Merge/deploy only the complete reviewed chain, not partially corrected intermediate states. Preserve v0.1.0.
2. The new additive DEV migration needs separate review and explicit database approval; follow `V0_2_0_RELEASE_GATE_RUNBOOK.md`. No `caseproof-dev` or production SQL was executed in this UX task.
3. After the merged app/DB cutover, run a separately authorized full-scale signed FR/NL synthetic acceptance; keep paid AI evaluation, Word/native print fidelity, and law-firm pilot separate from this local UI release verification.
4. No confidential dossier or production data was accessed. All browser API routes use synthetic fixtures/isolated local services, not actual Requesty or live legal-source acquisition.
