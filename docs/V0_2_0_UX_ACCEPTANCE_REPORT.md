# CaseProof v0.2.0 — UX/UI Acceptance Report

**Baseline tag (untouched):** `v0.1.0` (`88a734ee6ab9e2b54f9f684328668ab356ff125d`)
**Acceptance branch:** `feat/v02-truth-gates-and-acceptance` (`PR-C2`, stacked on PRs #310–#315)
**Measured timestamp:** `2026-12-24T06:07:55.155Z` (from `frontend/tests/v02-ux-metrics.spec.ts` → `frontend/test-results/v02-ux-metrics.json`)
**API calls / live DB changes:** `0` paid Requesty EU calls · `0` live `caseproof-dev` or production writes.

---

## 1. Stacked Draft PR Chain

| Phase | PR | Branch | Base | Key Scope |
| --- | --- | --- | --- | --- |
| Phase 0 (`PR-A1`) | [PR #310](https://github.com/haytamAroui/caseproof/pull/310) | `feat/v02-p0-review-reliability` | `main` (`88a734ee`) | P0 review reliability & safety fixes (`824c8910`) |
| Phase 1 (`PR-A2`) | [PR #311](https://github.com/haytamAroui/caseproof/pull/311) | `feat/v02-design-system-and-i18n` | `feat/v02-p0-review-reliability` | Canonical tokens, WCAG contrast audit, FR/NL/EN polish (`26d616e3`) |
| Phase 2 (`PR-B1`) | [PR #312](https://github.com/haytamAroui/caseproof/pull/312) | `feat/v02-intake-inventory-scale` | `feat/v02-design-system-and-i18n` | 52-source Intake, 50-exhibit compact Inventory, single rights drawer (`1d902aa5`) |
| Phase 3 (`PR-B2`) | [PR #313](https://github.com/haytamAroui/caseproof/pull/313) | `feat/v02-review-workbench-ia` | `feat/v02-intake-inventory-scale` | URL-synced tabs, lifted Luna hook, legal queue, mobile switcher (`68dc3260`) |
| Phase 4 (`PR-C1`) | [PR #314](https://github.com/haytamAroui/caseproof/pull/314) | `feat/v02-corrections-export-receipt` | `feat/v02-review-workbench-ia` | Delta recheck, editor dirty guard, pinned export bar, 4-part DOCX with fail-closed triage counts (`ba399afe`) |
| Phase D (`PR-DB1`) | [PR #315](https://github.com/haytamAroui/caseproof/pull/315) | `feat/v02-matter-title-and-report-order` | `feat/v02-corrections-export-receipt` | Forward migration for `cases.title` + chronological report cursor, `.hash-chip` oscillation fix, `UNVERIFIED` doc sync (`b2b556dc`) |
| Phase 5 (`PR-C2`) | [PR #316](https://github.com/haytamAroui/caseproof/pull/316) | `feat/v02-truth-gates-and-acceptance` | `feat/v02-matter-title-and-report-order` | Truth Protocol T1–T12 CI suite, WCAG contrast CI gate, `Space Grotesk` retired, Stage 2 audit fixes & measured UX acceptance report |

---

## 2. Measured UX Acceptance Metrics (`v0.2.0`)

All values below are copied verbatim from the measured `v02-ux-metrics.spec.ts` run (`2026-12-24T06:07:55.155Z`):

| Surface / Metric | Target | Measured (`v0.2.0`) | Result |
| --- | --- | --- | --- |
| **Sources (52 originals)** — document height | Bounded & navigable | `2966 px` | Measured |
| **Sources (52 originals)** — sticky Next Action bar bottom Y (`1440×900`) | `<= 900 px` (within initial viewport) | `900 px` (`sticky_within_viewport: true`) | PASS |
| **Inventory (50 prebound PDFs)** — mounted `<select>` count | `<= 3` | `3` | PASS |
| **Inventory (50 prebound PDFs)** — document height | Compact table | `1470 px` | Measured |
| **Workbench (120 FR/NL findings)** — `1440×900` horizontal overflow | `<= 1 px` | `0 px` | PASS |
| **Workbench (120 FR/NL findings)** — `1366×768` overflow / draft width | `overflow <= 1 px` | `0 px` / `402 px` | PASS |
| **Workbench (120 FR/NL findings)** — `1280×844` overflow / draft width | `overflow <= 1 px` | `0 px` / `316 px` | PASS |
| **Workbench (120 FR/NL findings)** — `1024×768` overflow | `<= 1 px` | `0 px` | PASS |
| **Workbench (120 FR/NL findings)** — `768×1024` overflow | `<= 1 px` | `0 px` | PASS |
| **Workbench (120 FR/NL findings)** — `390×844` overflow / mobile switcher Y–bottom | `overflow <= 1 px`; bottom `<= 844 px` | `0 px` / `623–688 px` | PASS |
| **Workbench (120 FR/NL findings)** — `320×844` overflow / mobile switcher Y–bottom | `overflow <= 1 px`; bottom `<= 844 px` | `0 px` / `672–753 px` | PASS |
| **Workbench (120 FR/NL findings)** — `200%` zoom (`720×450`) overflow | `<= 1 px` | `0 px` | PASS |
| **Export (2 vs 52 sources)** — desktop Download button Y (`1440×900`) | `\|y52 - y2\| <= 8 px` | `684 px → 684 px` (`delta: 0 px`) | PASS |
| **Export (2 vs 52 sources)** — mobile Download button Y (`390×844`) | `\|y52 - y2\| <= 8 px` | `1161 px → 1161 px` (`delta: 0 px`) | PASS |
| **Accessibility** — Axe serious/critical violations (FR) | `0` | `0` | PASS |
| **Accessibility** — Axe serious/critical violations (NL) | `0` | `0` | PASS |
| **Accessibility** — Forced-colors + reduced-motion overflow | `<= 1 px` | `0 px` | PASS |

**Mobile switcher note:** After hoisting `.mobile-pane-switcher` above `.report-failure-banners` and compacting `< 768 px` workbench chrome, the switcher sits cleanly inside the initial `844 px` viewport on both `390×844` (`623–688 px`, improved from `768 px`) and `320×844` (`672–753 px`, improved from `818 px`), displaying the selected finding label and category alongside the 1-tap pane toggle.

---

## 3. Automated Quality & Truth Gates

| Gate | Command / Spec | Result |
| --- | --- | --- |
| **Truth Rules T1–T12 + WCAG 1.4.11** | `frontend/tests/truth-protocol.spec.ts` | PASS (AI-off zero `POST /luna-queue`, T1 dashed AI cards with zero success tone, T2 non-green color + non-empty reason, T4 expanded raw `snake_case` leak scan in EN/FR/NL, T5 dashed `impossible` pill border, T6 visible scope notice on Verification PASS row + Legal tab, T7 actor+timestamp, T8 `UNVERIFIED`, T9 PDF `<canvas>` `filter === 'none'`, T10 forbidden-claim scan across Verification/Legal/Exports, T11 AI-off hidden tab & Legal advisory, T12 `InventoryScreen` 5-min/Requesty EU/non-recall disclosure + `DELETE /consent` revoke) |
| **Palette Contrast Audit (CI wired)** | `python scripts/contrast_audit.py frontend/src/app/contrast-pairs.v1.json` | **26/26 PASS** (wired into `.github/workflows/frontend-foundation.yml`) |
| **Font Asset Cleanup** | `frontend/dist/assets/space-grotesk*` count | **`0`** (`Space Grotesk` `@font-face` retired from `theme.css`) |
| **Frontend Static Checks** | `policy:check`, `contracts:check`, `lint` (ESLint + boundaries + Prettier), `typecheck`, `build` | **ALL PASS** |
| **Frontend Unit Tests** | `vitest run` | **40/40 files · 201/201 tests PASS** |
| **Playwright Browser Suite (24 specs)** | All `tests/*.spec.ts` except Linux-only `server-evidence-status.spec.ts` | **161/161 PASS** (`2.5m`, zero failures, zero retries) |
| **Backend Architecture & Contracts (WSL)** | `check_architecture.py` + `generate_frontend_contract --check` | **PASS** |
| **Phase D Backend Migration & API Tests (WSL)** | `ruff`, `mypy --explicit-package-bases`, 22-file `pytest` suite (incl. `test_matter_title_and_report_order_migration.py`) | **321/321 PASS** (320/321 + `test_reviewed_edition_local_runner.py` 4/4 after updating `scripts/run_reviewed_edition_postgres.py`) |

---

## 4. Notable Defects Caught & Fixed During Deep Audits

- **Phase 1:** 13 higher-specificity CSS overrides of `--control-line` restored to `#8a8f96`.
- **Phase 2:** `390 px` horizontal overflow caused by flexbox `margin: auto` overriding `align-items: stretch` on `.app-content-column > main`.
- **Phase 3 (P0 safety):** `setParams(..., { replace: true })` wiped `location.state.skipAdditionalReview`, which would have re-dispatched `POST /luna-queue` after Engine-Only or failed consent; latched per `${session.epoch}:${caseId}:${briefId}:${snapshot}` and preserved `state: location.state` on all 8 `setParams` calls in `ReportScreen.tsx`.
- **Phase D (P1 UX):** `.hash-chip:hover` wrapped from 1 → 2 lines (`+20.3 px`), pushing the chip out from under the pointer and causing a 60 fps infinite reflow oscillation loop that blocked clicking `Next reports`; replaced with non-layout-shifting hover/focus styling.
- **Phase 5 (T1 coverage & Stage 2 audit):** Added `data-origin="ai"` on `LunaDeepReview.tsx` / `LegalModelAdvisory.tsx` / `SelectedClaimAdvisory.tsx`; gated `POST /luna-queue` on `consentQuery.status === 'success'`; fixed `RecheckDeltaTable` (`prev && !curr` classified as `removed`, never `resolved`, plus `contradicted`/`qualified` and full dimension diff); guarded dirty transitions across `ReportScreen`, `CorrectionPanel`, `InventoryScreen`, `PageMappingsEditor`, and `DocxEditor`; fixed `InventoryScreen` `uniqueRows` counts/search, `SourceRightsPanel` version label/remount guard, `IntakeScreen` queue removal cleanup, `LegalScreen` UUID/KPI/empty-state/tablist a11y, `ExportsScreen` pure `sourceSearchState`/UUID/abort-ref/Brussels timestamps, `MattersScreen`/`ReportsScreen` invalid-date guards & i18n, and removed conflicting legacy `@media (max-width: 1279/1250/1050)` rules in `theme.css`.

---

## 5. Remaining Owner Gates (Not Executed Autonomously)

1. **PR Reviews & Merges:** Review and merge stacked draft PRs #310 → #311 → #312 → #313 → #314 → #315 → `PR-C2` in order (none merged autonomously).
2. **Live `caseproof-dev` Migration (`PR-DB1`):** After owner approval, apply `supabase/migrations/20261224120000_caseproof_matter_title_and_report_order.sql` to `caseproof-dev` (`ldwmocpxwskvhoojndrd`) via connected Supabase MCP `apply_migration`, then verify with `list_migrations`, read-only RLS checks, and `get_advisors`.
3. **Linux CI Execution:** Confirm GitHub Actions runs on each PR HEAD, including `frontend/tests/server-evidence-status.spec.ts` (skipped on Windows due to `.venv/Scripts/python.exe`).
4. **Live AI & Practitioner Pilot Validation:** Keep paid Requesty EU evaluation and 3–5 anonymized Belgian litigation dossier pilot trials strictly separate after `v0.2.0` UI merges.
