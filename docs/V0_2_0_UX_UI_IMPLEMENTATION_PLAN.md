# CaseProof v0.2.0 — Detailed UX, UI & Design-System Implementation Plan

**Status:** Execution blueprint (draft, ready for phased execution)  
**Baseline:** `v0.1.0` (`88a734ee6ab9e2b54f9f684328668ab356ff125d`) — **keep `v0.1.0` frozen; branch all work from `v0.1.0` / `main`.**  
**Synthesizes:**
1. *CaseProof v0.1.0 — Deep UX & UI Audit* (24 December 2026: UX-01 → UX-15, browser measurements, IA redesign)
2. *CaseProof: Design Reference v1.3* (20 December 2026: T1–T12 truth rules, WCAG contrast, LEGALFLY restraint, 3-layer silhouettes, consent & source-rights vocabulary, 4-part receipt — reconciled against `v0.1.0`)
3. *Code-level reconciliation audit* (24 December 2026: `cases.title` DB gap, `LunaDeepReview` mount lifecycle, 4-layer `theme.css` cascade, `UNVERIFIED` active usage, Playwright test coupling, `frontend/BLUEPRINT.md` single-spec governance)

---

## 1. Non-Negotiable Invariants & Boundaries

Every mini-task in this plan MUST preserve these rules without exception:

1. **Engine & Authority Separation (`CONSTITUTION.md`, `ADR 0038`, `AGENTS.md`):**
   - Pure `packages.evidence_kernel` stays untouched; deterministic findings remain immutable and cannot be upgraded by Luna or Decision-1.
   - AI output is strictly advisory, consent-gated, and visually distinct; when AI is disabled or unconsented, zero AI chrome/teasers render (**T11**).
   - No global green "Verified" badge, percentage score, seal, stamp, or signature graphic (**T3, T10**). Never describe an HMAC receipt or SHA-256 digest as a qualified electronic signature or *constat d'huissier*.
2. **Governance (`AGENTS.md`):**
   - `frontend/BLUEPRINT.md` remains the **sole authoritative frontend specification**. Do **not** create a competing React `DESIGN.md` or `UX-CONTRACT.md` (keep `frontend/DESIGN.md` and `frontend/UX-CONTRACT.md` as pointers, and mark root `DESIGN.md` / `UX-CONTRACT.md` as archived legacy ExceptionDesk/ClearBrief references).
   - Light mode only (`color-scheme: light`); original document/PDF pixels are never inverted, filtered, or recolored (**T9**).
3. **Zero Paid Calls & Safe Environments:**
   - All UI/UX verification uses offline synthetic fixtures and mocked AI states (`0` Requesty EU calls).
   - Never modify production, `caseproof-dev` without explicit migration review/approval, or GitHub branch protection.
   - Never merge PRs autonomously; each PR targets `main` after passing local checks and full cloud CI.
4. **Owner Defaults for Open Decisions (change only on explicit owner instruction):**
   - `OPEN-1`: Reconciled spec lives inside `frontend/BLUEPRINT.md`.
   - `OPEN-2`: Keep the 3 signed `CONFIRMED_*` dossier dispositions (translated FR/NL/EN) distinct from legal-article review choices.
   - `OPEN-3`: Keep consent-gated AI support where configured, enforcing **T11** (zero AI chrome when AI is disabled/unconsented).
   - `OPEN-4`: On consent revocation, retain prior AI output explicitly labelled as historical/revoked and state that transmitted data is not recalled.
   - `OPEN-5`: Keep self-hosted open typefaces (`Inter`, `Source Serif 4`, `JetBrains Mono`); drop `Space Grotesk` inside the workspace. No paid fonts before pilot.
   - `OPEN-6`: Keep `caseproof-reviewed-release-v1` manifest unchanged during UI batches (defer AI/consent fields to a separate signed schema `v2` ADR).
   - `OPEN-7`: Keep `SourceRightsPanel` on Intake only (review screen stays read-only on source rights).

---

## 2. Phase Overview & Dependency Graph

```mermaid
flowchart LR
    P0["Phase 0: P0 Reliability & State Safety (PR-A1)"] --> P1["Phase 1: Spec, Tokens, CSS Cleanup & i18n (PR-A2)"]
    P1 --> P2["Phase 2: Intake & Inventory Scale Overhaul (PR-B1)"]
    P1 --> P3["Phase 3: Review Workbench, Legal & AI Tabs (PR-B2)"]
    P3 --> P4["Phase 4: Corrections, Receipt & Signed Export (PR-C1)"]
    P2 --> P5["Phase 5: CI Truth Gates T1-T12 & Full Acceptance (PR-C2)"]
    P4 --> P5
    P0 -. "Parallel, Independent DB Migration Track" .-> PD["Phase D: Matter Title & Chronological Reports (PR-DB1)"]
    PD --> P5
```

| Phase | Suggested Branch | Scope | Backend / DB Impact |
|---|---|---|---|
| **Phase 0 (PR-A1)** | `feat/v02-p0-review-reliability` | UX-01, UX-02, UX-03, UX-15, `UnsavedChanges` localization & guard hook | Frontend only (zero API/DB changes) |
| **Phase 1 (PR-A2)** | `feat/v02-design-system-and-i18n` | `frontend/BLUEPRINT.md` sync, collapse 4-layer `theme.css`, WCAG `--control-line`, `--unverified`, 3 silhouettes, unified shell nav, FR/NL completion, Playwright selector migration | Frontend only + `scripts/contrast_audit.py` |
| **Phase 2 (PR-B1)** | `feat/v02-intake-inventory-scale` | UX-05, UX-06, Section 7A `SourceRightsPanel` tones/disclosure/dialog lift, single active Inventory editor, `PageMappings` controlled state | Frontend only |
| **Phase 3 (PR-B2)** | `feat/v02-review-workbench-ia` | UX-07, UX-08, UX-10, UX-14 (`recovery.ts` + `ReportsScreen` empty state), container-responsive workbench, 4 legal panels consolidated, `LunaDeepReview` lifted state + 5-min consent copy | Frontend only |
| **Phase 4 (PR-C1)** | `feat/v02-corrections-export-receipt` | UX-09, UX-11, Section 6.4/8.4 4-part receipt & translated HMAC/SHA-256 notice, `ScopedDocxEditor` audit & polish, delta-first recheck | Frontend + DOCX export formatting (`dossier_docx_export.py`, preserving signed manifest schema) |
| **Phase D (PR-DB1)** | `feat/v02-matter-title-and-report-order` | UX-04 (`caseproof.cases.title`, create RPC, `caseproof_private_matters`, `SignedMatterCatalog`, chronological report ordering + cursor) + optional `exhibit_coverage.py` `UNVERIFIED` audit | **Reviewed Postgres migration + signed API contract + `caseproof-dev` MCP apply** |
| **Phase 5 (PR-C2)** | `feat/v02-truth-gates-and-acceptance` | CI Truth Rules T1–T12, greyscale snapshot tests, full viewport matrix (1440/1366/1280/1024/768/390/320 + 200% zoom), before/after UX benchmark report | CI & test suite |

---

## 3. Detailed Mini-Task Breakdown

---

### Phase 0 — P0 Reliability & State Safety (`PR-A1`, Frontend Only)

*Goal: Fix every state-loss, queue-mismatch, and misleading-label bug on `v0.1.0` before touching layout or styling.*

#### `M0.1` — Canonical queue projection helper (fixes **UX-02**)
- **Files:**
  - Create `frontend/src/features/verification/queueProjection.ts`
  - Create `frontend/src/features/verification/queueProjection.test.ts`
  - Edit `frontend/src/features/verification/ReportScreen.tsx`
- **Implementation:**
  - Extract a single pure function `buildQueueProjection(findings, { filter, search, pageSize })` that computes `filtered`, `orderedAll`, `totalPages`, and `resolveTargetPage(referenceId)` using **one** deterministic comparator: `TRIAGE_PRIORITY[triageCategoryOf(a)] - TRIAGE_PRIORITY[triageCategoryOf(b)]` with stable original-index tie-breaker.
  - Replace the divergent `needsAttention` binary sort inside `selectReference()` (`ReportScreen.tsx:159-171`) with `resolveTargetPage(referenceId)` from the same projection.
  - Ensure `selectReference` resets `filter='all'` and `search=''` only when the target is excluded by current filters, and always sets `page` to the exact page containing the item.
- **Verification:**
  - Unit test: 50 `correspondance` (`support: 'not_assessed'`) + 1 `ecart` → assert `jumpPage === visiblePage` and target is rendered on that page.
  - Unit test: 120 mixed FR/NL findings across all 4 categories + pagination boundaries (`pageSize = 50`, indices `0`, `49`, `50`, `99`, `100`, `119`).

#### `M0.2` — Scoped dirty-transition guard for all in-screen switches (fixes **UX-01** & **UX-09** part 1)
- **Files:**
  - Edit `frontend/src/shared/ui/index.tsx` (`UnsavedChanges` + new `useDirtyGuard` / `DirtyGuardContext`)
  - Edit `frontend/src/shared/i18n/index.tsx` (localize `"Leave unsaved work?"` dialog title, body, Stay / Discard buttons in FR/NL/EN)
  - Edit `frontend/src/features/verification/ReportScreen.tsx`
  - Edit `frontend/src/features/review/ReviewPanel.tsx`
  - Edit `frontend/src/features/corrections/CorrectionPanel.tsx`
- **Implementation:**
  - Expose a lightweight `DirtyGuardProvider` around the active review workspace so child panels (`ReviewPanel`, `CorrectionPanel`) register their dirty state `(sourceKey, isDirty)` without leaking form text across findings or snapshots.
  - Guard **every** in-page transition in `ReportScreen`: queue row click, `j`/`k`/Space shortcuts, `Next` button, pagination `Previous`/`Next`, filter change, search reset, exhibit selector click, reading mode / tab switch, and coverage deep-link (`selectReference`).
  - When dirty, open the accessible native `<dialog>` with focus management, Escape to stay, explicit "Stay" and "Discard unsaved text" actions; never copy or transfer a rationale/attestation to another finding or revision.
  - In `CorrectionPanel.tsx:550`, change dirty condition from `Boolean(preview && !command)` to `Boolean((after !== before || preview) && !command)` so unsaved replacement typing is guarded from the first keystroke.
- **Verification:**
  - Playwright regression: type rationale on finding 1 → click finding 2 → dialog blocks switch → click Stay (text intact) → trigger again → click Discard → switch completes → return to finding 1 (clean, no leaked text). Repeat for `j`/`k`, pagination, filter click, and raw correction textarea edit before preview.

#### `M0.3` — Unique source-keyed exhibit selector with proper semantics (fixes **UX-03**)
- **Files:**
  - Create `frontend/src/features/verification/ExhibitSelector.tsx`
  - Create `frontend/src/features/verification/ExhibitSelector.test.ts`
  - Edit `frontend/src/features/verification/ReportScreen.tsx` (replace lines `1163-1183`)
- **Implementation:**
  - Build a unique-exhibit projection keyed by resolved source identity (`source_version_id` or fallback exhibit label/number from `exhibitFindings` only — **excluding** `finding_kind === 'legal'`).
  - Show finding count per exhibit (e.g., `Pièce 4 (3)`), keep the currently active exhibit always visible/pinned even when there are >8 exhibits (up to 50), and add a searchable `<select>`/combobox or filterable listbox when exhibits exceed 6.
  - Implement proper ARIA keyboard semantics (`ArrowLeft`/`ArrowRight`/`Home`/`End` if `tablist`, or native `<select>` + search filter) and clean focus management.
- **Verification:**
  - Unit + Playwright test with 12 unique exhibits (multiple findings sharing the same PDF) + 2 legal findings: no duplicate tabs, no dead legal tab, selecting the 10th exhibit activates cleanly, keyboard arrows move selection.

#### `M0.4` — Explicit dimension labels & Appendix A state-value harmonization (fixes **UX-15** & Design Ref **§2.2 / Appendix A**)
- **Files:**
  - Edit `frontend/src/shared/i18n/index.tsx` (`STATE_VALUES` for `fr`, `nl`, `en`)
  - Edit `frontend/src/features/verification/ReportScreen.tsx` (lines `620-633`)
- **Implementation:**
  - Populate `STATE_VALUES.en` explicitly (instead of `{}` falling back to lowercase `raw.replaceAll('_', ' ')`) using Appendix A English labels (`Identified`, `Not in the inventory`, `Page located`, `Quote not found`, `OCR unreliable`, `No decision`, etc.).
  - Harmonize FR and NL `STATE_VALUES` to eliminate contradictory shorthand:
    - FR `resolved`: `'Pièce identifiée'` (replacing `'Résolue'`), `exact_match`: `'Citation exacte'`, `quote_not_found`: `'Citation absente'`, `not_assessed` on `support`: `'Aucune décision'` (context-aware helper `stateLabel(value, dimension)` so `not_assessed` renders `'Non évaluée'` for identity/fidelity and `'Aucune décision'` for human support).
    - NL `resolved`: `'Stuk geïdentificeerd'` (replacing `'Opgelost'`), `exact_match`: `'Citaat exact'`, `quote_not_found`: `'Citaat niet gevonden'`, `not_assessed` on `support`: `'Geen beslissing'`.
  - In `ReportScreen.tsx:620-633`, display the most informative failing/pending dimension with its explicit dimension name (e.g. `Contrôle impossible · Page non localisée` or `Pièce identifiée · Page non localisée`) rather than bare `· Résolue`.
- **Verification:**
  - Unit tests verifying all 19 `(dimension, value)` pairs across FR/NL/EN produce zero raw enum strings and zero `"Contrôle impossible · Résolue"` / `"Controle onmogelijk · Opgelost"` collisions.
  - Run `npm run lint && npm run typecheck && npm run test` + Playwright `review.spec.ts` & `viewer.spec.ts`.

---

### Phase 1 — Design System Foundation, CSS Consolidation & Complete i18n (`PR-A2`, Frontend Only)

*Goal: Establish one clean design contract in `frontend/BLUEPRINT.md`, collapse the 4,688-line 4-layer `theme.css`, fix WCAG 1.4.11 contrast, unify navigation, and finish FR/NL localization.*

#### `M1.1` — Update `frontend/BLUEPRINT.md` as the single reconciled v0.2.0 design contract
- **Files:**
  - Edit `frontend/BLUEPRINT.md`
  - Edit `DESIGN.md` and `UX-CONTRACT.md` (add top archival notice pointing to `frontend/BLUEPRINT.md` for the React product)
- **Implementation:**
  - Reconcile `frontend/BLUEPRINT.md` Section 11 (tokens, typography, scale, target sizes, light-mode-only rule) with the reconciled v0.2.0 standard:
    - Font stack: `Inter` (UI, weights 400 & 600), `Source Serif 4` (legal reading, `--reading-width: 72ch`), `JetBrains Mono` (hashes/IDs). Explicitly retire `Space Grotesk` inside the workspace.
    - Scale: body `14–16px`, legal reading `16–18px` (preserve `17px` manuscript default), metadata `12–13px`, headings `20–24px`, section `16px`, `tabular-nums lining-nums` on all counts/dates/pages/denominators.
    - Touch targets: `44px` minimum for primary review/consent/save actions; `>=24×24px` WCAG 2.5.8 floor for compact secondary controls.
    - Document Truth Rules **T1–T12**, the 3-layer silhouette system (pill = engine, 2px square + person glyph = human, dotted outline no fill = AI advisory), the 4th vocabulary layer (Source Rights), and `UNVERIFIED` double-hairline visual.
  - Fix stale capacity numbers at `frontend/BLUEPRINT.md:540` (`1–50 PDFs`, `50 MiB`, `500 MB`, `300 pages/PDF`, `1,000 total pages`).
- **Verification:** Markdown link check + confirm `frontend/DESIGN.md` and `frontend/UX-CONTRACT.md` remain concise pointers.

#### `M1.2` — Collapse the 4 stacked `:root` blocks & refactor `frontend/src/app/theme.css`
- **Files:**
  - Edit `frontend/src/app/theme.css` (split cleanly or reorganize into clear sections: `@font-face`, single `:root` tokens, base/reset, shared primitives, layout/shell, feature styles, responsive, forced-colors, reduced-motion)
  - Create `scripts/contrast_audit.py`
  - Create `frontend/src/app/contrast-pairs.v1.json`
- **Implementation:**
  - Merge the 4 conflicting `:root` blocks (`L46`, `L714`, `L799`, `L2447`) into **one** single `:root` block (`color-scheme: light`). Reconcile the live `--warning` (`#8a4f00`, 5.88:1) and `--success` (`#0b6b57`, 5.67:1) values so documentation and computed styles match 100%.
  - Add `--control-line: #8a8f96` (3.26:1 on `#ffffff`, 3.01:1 on `#f6f6f3`) and apply it to all `input`, `select`, `textarea`, `checkbox`, `radio`, and toggle borders (WCAG 1.4.11). Keep `--line` strictly for dividers/card hairlines.
  - Add `--unverified: #4a3b6b`, `--unverified-bg: #f5f2fa`, `--unverified-border: #d8d0ea` with a **double hairline** (`border: 1px solid var(--unverified); box-shadow: inset 0 0 0 2px var(--unverified-bg), inset 0 0 0 3px var(--unverified-border)`).
  - Change `.doc-type-pdf` (`theme.css:3972`) from `--danger` red to a neutral slate chip (file type ≠ error).
  - Remove `--font-display: 'CaseProof Space Grotesk'` from workspace UI rules (keep Inter / Source Serif 4 / JetBrains Mono; use weights 400 and 600).
  - Deduplicate repeated selector overrides across the 4 historical CSS passes (target reducing `theme.css` bloat and eliminating dead overrides).
  - Add `@media (forced-colors: active)` focus outlines (`outline: 2px solid CanvasText`) and ensure zero reliance on background tints alone.
- **Verification:**
  - Run `python scripts/contrast_audit.py frontend/src/app/contrast-pairs.v1.json` → exit 0, every text pair ≥ 4.5:1 and every control-line/focus pair ≥ 3.0:1.
  - `npm run build` succeeds with zero CSS syntax warnings.

#### `M1.3` — Replace English ARIA-coupled CSS selectors & migrate coupled Playwright tests (fixes **UX-12** CSS coupling)
- **Files:**
  - Edit `frontend/src/app/theme.css` (replace all 7 `[aria-label='Read-only draft reference']`, `[aria-label='Quotation and derived source text']`, and `[aria-label='Verification and processing coverage']` selectors with semantic classes `.draft-reference-card`, `.quote-derived-section`, `.coverage-summary-section`)
  - Edit `frontend/src/features/review/DraftContext.tsx` (add `.draft-reference-card`, localize `aria-label={t('ariaDraftReference')}`)
  - Edit `frontend/src/features/verification/ReportScreen.tsx` (add `.quote-derived-section` and `.coverage-summary-section`)
  - Edit `frontend/tests/viewer.spec.ts`, `frontend/tests/review.spec.ts`, `frontend/tests/exports.spec.ts` (update brittle hardcoded English selectors to stable semantic classes / `data-testid` / locale-aware roles)
- **Implementation:**
  - Ensure CSS styling is 100% invariant across FR, NL, and EN locales.
  - Keep `17px` Source Serif 4 on `.draft-reference-card` so reading comfort and `viewer.spec.ts` remain green.
- **Verification:** Run full Vitest + Playwright suite in EN, FR, and NL — verify `.draft-reference-card` renders identically (`17px` serif, paper card) in all 3 locales.

#### `M1.4` — Implement canonical shared UI primitives & 3-layer silhouettes (fixes **UX-13** & Design Ref **§5.3**)
- **Files:**
  - Edit `frontend/src/shared/ui/index.tsx` (add/standardize `StatusPill` [rounded pill for engine], `HumanDecisionBadge` [2px square + person icon + `--derived`], `AiAdvisoryCard` [dotted border, no fill, explicit advisory header], `UnverifiedBadge` [double hairline], `ActionBar`, `DisclosurePanel`)
  - Edit `frontend/src/features/verification/JudgmentEvidencePanel.tsx` (`L249-L256`) and `frontend/src/features/verification/ReviewedEuCheck.tsx` (`L115`) — replace unstyled native `<button>` elements with canonical `<Button>` primitive.
  - Edit `frontend/src/features/legal/LegalScreen.tsx`, `ExhibitsSection.tsx`, `ConditionsSection.tsx`, `DossierLegalCheck.tsx` — style `UNVERIFIED` with `UnverifiedBadge` (`--unverified` double hairline) instead of `impossible` (`⊘`).
- **Verification:** Unit tests confirming each silhouette carries distinct class/role/icon/label; no unstyled native `<button>` remains in feature screens.

#### `M1.5` — Complete FR/NL/EN localization sweep across all remaining screens (fixes **UX-12** & **UX-11** copy)
- **Files:**
  - Edit `frontend/src/shared/i18n/index.tsx`
  - Edit `frontend/src/features/intake/IntakeScreen.tsx` (heading, notices, buttons, file labels, status messages)
  - Edit `frontend/src/features/intake/InventoryScreen.tsx` (all headings, labels, mapping controls, declaration, buttons)
  - Edit `frontend/src/features/matters/CreateMatter.tsx` (all labels, validation, buttons)
  - Edit `frontend/src/features/matters/MattersScreen.tsx` & `ReportsScreen.tsx` (fix hardcoded `en-BE` date formatting at `ReportsScreen.tsx:110` to use `locale === 'fr' ? 'fr-BE' : locale === 'nl' ? 'nl-BE' : 'en-GB'` with `Europe/Brussels`, translate `'Created:'`, pagination, notices)
  - Edit `frontend/src/features/verification/ReportScreen.tsx` (`L536`, `L640-L659`, `L1187-L1189`, `L970-L976`, `aria-label`s)
  - Edit `frontend/src/features/exports/ExportsScreen.tsx` (translate `"Select release"`, `"Verify SHA-256 and download"`, `"Output format"`, `"Selected frozen release"`, and the HMAC vs Offline SHA-256 / non-QES notice — preserving English artifact terms in parentheses per §6.4)
  - Edit `frontend/src/app/App.tsx` (`OpenReport` screen `L46-L115`)
- **Implementation:**
  - Enforce French typographic spacing (non-breaking space `\u00A0` before `: ; ? ! »`) and Dutch punctuation (no space before `:`).
  - Never translate raw client document excerpts or legal quotations.
- **Verification:** Add automated Playwright i18n check in FR and NL verifying zero hardcoded English operational strings appear on Matters, CreateMatter, Reports, Sources, Inventory, Report, Legal, and Exports routes.

#### `M1.6` — Unify shell navigation (merge redundant sidebar links, keep 7-step journey truth)
- **Files:**
  - Edit `frontend/src/app/App.tsx`
  - Edit `frontend/src/app/PrimaryNavigation.tsx`
  - Edit `frontend/src/app/MatterJourney.tsx`
  - Edit `frontend/src/app/theme.css`
- **Implementation:**
  - Eliminate duplicate Verification & Export links stacked inside the same 204px rail: show top-level app bar (`CaseProof` brand + `Dossiers` + locale switch + account/sign-out) and, when inside a matter, a **single** collapsible matter navigation rail (or compact horizontal bar on narrow screens) presenting the canonical 7-step journey (`step1`–`step7`, preserving step 7 historical reopening and the caption *"La navigation n’établit pas l’achèvement de la revue"*).
  - Add a keyboard-accessible rail collapse toggle (`204px` ↔ collapsed) and automatically collapse the global rail before shrinking document reading panes at `1280px` / `1366px`.
- **Verification:** Playwright screenshots at `1440×900`, `1366×768`, `1280×844`, `1024×768`, `768×1024`, `390×844`, `320×844` confirming zero duplicate nav groups and no horizontal overflow.

---

### Phase 2 — Intake, Source Rights & Inventory Scale Overhaul (`PR-B1`, Frontend Only)

*Goal: Bring the 50-exhibit / 1,000-page intake & inventory flow down from 33,072 px desktop / 59,615 px mobile to a calm, table-driven workflow with one active editor and clean Source Rights presentation.*

#### `M2.1` — Refactor `SourceRightsPanel` tones, disclosure, wording & dialog lift (Design Ref **§7A**)
- **Files:**
  - Edit `frontend/src/features/intake/SourceRightsPanel.tsx`
  - Edit `frontend/src/shared/i18n/index.tsx`
  - Edit `frontend/src/app/theme.css`
- **Implementation:**
  - Apply §7A.4 tone mapping:
    - `"Not recorded (blocked by default)"` → `warning` (`--warning`)
    - `"Recorded · version N"` → `neutral` (`--surface`/`--line`/`--ink`, **not** green)
    - `"Allowed"` → `success` (`--success`, green for Allowed only)
    - `"Blocked"` → `neutral` (`--muted` + `⊘`, **not** `--impossible` check-error tone)
    - `"Restricted by an earlier version"` → `warning`
    - `parent_missing` / `parent_classification_mismatch` → non-error warning `<Notice role="status">` (not error `<Notice error>`)
    - `"Saved, newer version active"` → `warning` `<Notice>`
  - Format version numbers via one helper: `"version N"` instead of `"vN"`, with `tabular-nums lining-nums`.
  - Move raw `recorded_by_user_id` and `parent.version_id` UUIDs behind a `<details>` disclosure; never display the mandate reference text.
  - Render `SourceRightsPanel` inside a **single active drawer/inspector** selected from the Sources table (instead of mounting 52 independent `<SourceRightsPanel>` instances and 52 `<dialog>` nodes on the Sources screen). Preserve in-flight idempotency ref and dirty guard when switching selected source!
- **Verification:** Vitest + Playwright tests on `source-rights.spec.ts` covering all 7A.4 states, non-disclosure of mandate reference, and zero 52× `<dialog>` proliferation.

#### `M2.2` — Compact Sources screen (`IntakeScreen`) with append upload, unified table & sticky action bar (fixes **UX-05**)
- **Files:**
  - Edit `frontend/src/features/intake/IntakeScreen.tsx`
  - Edit `frontend/src/app/theme.css`
- **Implementation:**
  - Move long technical/egress disclosures into a concise persistent confidentiality banner + expandable "Capacity & network details" disclosure (never hiding the non-zero-egress truth, just not pushing the workspace down 400px).
  - Change PDF file picker from replacing `selectedExhibits` to **appending** new PDFs (deduplicating by filename with explicit "Replace" or "Remove" per row, plus "Clear queue").
  - Merge the queued exhibits list, upload progress list, and registered originals list into **one** compact sortable/searchable table: `Filename | Role | Size / Pages | Preservation & Readback | Processing / OCR | Rights | Actions`.
  - Keep primary next action (`Preserve or reconcile originals` or `Continue to inventory confirmation`) in a **sticky action bar** reachable within the first viewport regardless of whether 2 or 52 originals are registered.
  - Keep strict no-auto-retry on unknown writes and no auto-grants.
- **Verification:** Playwright 52-source fixture test: assert primary action (`Continue to inventory`) is visible at `y <= 900` on `1440×900` and within sticky footer on `390×844`; verify append + remove + replace + 52-source search.

#### `M2.3` — Inventory issue-first table + single active row editor + controlled `PageMappings` (fixes **UX-06**)
- **Files:**
  - Edit `frontend/src/features/intake/InventoryScreen.tsx`
  - Create `frontend/src/features/intake/InventoryRowEditor.tsx`
  - Create `frontend/src/features/intake/PageMappingsEditor.tsx`
- **Implementation:**
  - Replace the 50 simultaneously mounted nested `<fieldset>` forms with:
    1. **Summary strip:** `50 exhibits · 1,000 pages | 48 suggested (unconfirmed) · 2 issues · Unconfirmed` (exact backend counts, tabular numerals).
    2. **Toolbar:** Search input (by exhibit number/label/filename) + filter pills (`All`, `Needs attention`, `Suggested`, `Multi-PDF`, `Missing source`).
    3. **Compact table:** `Exhibit | Preserved original(s) | Pages | Binding status | Page mappings | Edit`. Clicking a row opens **one** `InventoryRowEditor` (side drawer on desktop ≥1024px, inline/sheet on mobile) so at most **1 editor and 1 `<select>`** are mounted at a time.
    4. **Controlled `PageMappingsEditor`:** replace raw `area.querySelector('[name=...]')` DOM scraping (`InventoryScreen.tsx:1082-1092`) with proper React controlled inputs, inline validation, and `aria-invalid`/`aria-describedby`.
    5. **Exceptions disclosure** + **Sticky confirmation footer** containing the human completeness declaration checkbox (blocked when exceptions > 0), blocker count, `Save inventory confirmation`, and explicit check / consent triggers.
  - Preserve strict separation between *Suggested*, *Bound*, and *Confirmed*; never silently auto-confirm suggestions.
- **Verification:**
  - Playwright 50-exhibit / 1,000-page fixture test:
    - Assert mounted `<select>` count `<= 3` (down from 101!) and total desktop document height dramatically bounded (first actionable issue and Save confirmation reachable in `<= 1` viewport / sticky bar).
    - Direct search finds 50th exhibit in 1 interaction, opens editor, edits page mapping, saves confirmation, and verifies exact payload parity with backend contract.

---

### Phase 3 — Review Workbench, Legal Consolidation, AI Tab & Recovery (`PR-B2`, Frontend Only)

*Goal: Turn `ReportScreen` into a calm, desktop-first paired reading workbench with dedicated workspace tabs (`Verification | Coverage | Legal sources | AI review | Export`), container-driven responsiveness, and safe AI lifecycle.*

#### `M3.1` — Lift `LunaDeepReview` state above tab boundary & harden consent copy (Design Ref **§7.2 / §7.3** + Audit Blind Spot #2)
- **Files:**
  - Create `frontend/src/features/verification/useLunaDeepReview.ts`
  - Edit `frontend/src/features/verification/LunaDeepReview.tsx`
  - Edit `frontend/src/shared/i18n/index.tsx`
- **Implementation:**
  - Extract the `POST .../deep-review/luna-queue` effect, `AbortController`, `queue`, `phase`, `linkStates`, `consentQuery`, and `withdrawAuthorization()` into a hook owned by `ReportScreen` (keyed by `session.epoch:caseId:briefId:snapshot`).
  - Switching between workspace tabs (`Verification`, `Coverage`, `Legal sources`, `AI review`) **never** unmounts/aborts an in-flight Requesty call and never re-dispatches `/luna-queue`.
  - Add the 5-minute expiry duration line (`MAX_GRANT_SECONDS = 300`) to FR/NL/EN consent copy (Appendix A.3), display grant expiry/history honestly (*"Analyse complémentaire : utilisée pour cette révision"* / *"non utilisée"* — no permanent "AI is on" switch), ensure equal visual weight for "Continue without AI", and handle expired / 412 policy-changed / 412 snapshot-stale / 503 unavailable states cleanly.
  - Ensure **T11**: when AI is unavailable/disabled, hide the `AI review` tab completely (zero greyed-out teasers).
- **Verification:** Vitest + Playwright mock-provider tests proving: tab switch mid-flight does not abort or duplicate `/luna-queue`; revoke immediately clears active state and shows the "not recalled" sentence; AI-off fixture renders zero AI elements.

#### `M3.2` — Workspace tabs & concise Overview header (fixes **UX-07** & consolidates all 4 legal panels)
- **Files:**
  - Edit `frontend/src/features/verification/ReportScreen.tsx`
  - Create `frontend/src/features/verification/ReportOverviewBar.tsx`
- **Implementation:**
  - Replace the vertical stack of 4 top-level panels (`JudgmentEvidencePanel`, `DossierLegalCheck`, `ReviewedEuCheck`, `RegionalClause`) + inline `CoverageSummary` + inline `LunaDeepReview` with:
    1. **Compact Matter/Revision context bar + single-line provenance strip (§6.3a):** `src sha256:9f3a…c41e (copy) · corpus … · snapshot …` + per-category count summary in canonical order (`écart · impossible · appréciation · correspondance`) — never a percentage or global OK.
    2. **Accessible workspace tabs** (URL-synced via `?view=review|coverage|legal|ai`, preserving `?finding=...` and `?page=...` and guarding dirty review drafts before switching):
       - **Verification (default):** Queue + paired Draft/Original Source + in-context Human Decision drawer.
       - **Coverage:** `CoverageSummary`, `CrossExhibitReconciliation`, `ExhibitReconciliation`, `ClaimCoverage`, OCR page ledger (with links jumping straight back to `view=review&finding=...`).
       - **Legal sources:** Consolidated view hosting `DossierLegalCheck`, `JudgmentEvidencePanel`, `ReviewedEuCheck`, `RegionalClause`, plus link to full `LegalScreen` rules/conditions.
       - **AI review:** `LunaDeepReview` (rendered only when eligible/available, backed by lifted `useLunaDeepReview` state).
  - Keep failure banners (`inventory_unconfirmed`, `pagination_unmapped`, `ocr_unreliable`) compact and actionable above the workbench without pushing the reading pane off-screen.
- **Verification:** Playwright measurement on `1440×900` and `1366×768`: exact claim, original PDF canvas, and decision controls visible above/near the first fold with zero unrelated legal/coverage panels stacked above them.

#### `M3.3` — Container-responsive workbench & mobile single-pane mode (fixes **UX-08**)
- **Files:**
  - Edit `frontend/src/features/verification/ReportScreen.tsx`
  - Edit `frontend/src/app/theme.css`
- **Implementation:**
  - Use CSS Container Queries (`container-type: inline-size` on `.workbench-shell` and `.inspection`) rather than fragile viewport-only `1250px`/`1050px` breakpoints.
  - Priority order when space narrows:
    1. Collapse global navigation rail first (reclaiming `204px` so `1280px` and `1366px` stay comfortably side-by-side!).
    2. Collapse/drawer the findings queue (`240–300px` toggleable drawer) before stacking Draft and Original PDF.
    3. On compact widths (`<768px`, `390×844`, `320×844`): elevate a sticky segmented switcher (`Queue | Draft | Source`) into the **first viewport** (`y < 140px`) with persistent selected finding title/category chip, contextual Back, and a focus-managed Decision sheet/section so mobile never forces 5,000px+ scrolling to reach original pixels or Save.
  - Keep resizable splitters with keyboard arrows (`SplitHandle`) when both panes have comfortable reading width (`>=360px` each).
  - Ensure `Save & Next` waits for confirmed server receipt, focuses first invalid field on error, and `Skip for now` leaves the item unreviewed.
- **Verification:** Playwright layout tests at `1440×900`, `1366×768`, `1280×844`, `1024×768`, `768×1024`, `390×844`, `320×844`, and `200%` zoom (WCAG 2.2 Reflow + Focus Not Obscured). Assert mobile source pixels reachable in 1 tap from first viewport.

#### `M3.4` — Legal sources queue & inline edition provenance (fixes **UX-10**)
- **Files:**
  - Edit `frontend/src/features/verification/DossierLegalCheck.tsx`
  - Edit `frontend/src/features/verification/FrozenStatutorySource.tsx`
  - Edit `frontend/src/features/legal/LegalScreen.tsx`
- **Implementation:**
  - In `DossierLegalCheck.tsx`: place concise status counts + filter (`All`, `Fail`, `Unverified`, `Undetermined`, `Pass`) and citation rows **first**; move `document_article_routes` and `unassessed_article_inventory` into labelled expandable disclosures below/beside the queue (always showing count badge so nothing unassessed is hidden).
  - In `FrozenStatutorySource.tsx`: promote **Act, Article, Language (`lang` attr), Edition/Effective Date, Source Tier** (consolidated vs capture-only vs synthetic), and Status directly beside the verbatim excerpt; keep raw SHA-256 capture/pack hashes inside the expandable provenance `<details>`.
  - In `LegalScreen.tsx`: organize Citations, Exhibits, Conditions, and Rules into sub-tabs or collapsible sections instead of one giant vertical stack, keeping `legalArgumentNotChecked` scope notice visible beside every PASS row (**T6**).
- **Verification:** Playwright FR/NL legal review test at `1440×900` and `390×844` confirming article excerpt + edition/date/language + edition selector appear in the primary reading region before raw hashes or unassessed inventories.

#### `M3.5` — Fix empty reports screen & auth recovery allowlist (fixes **UX-14**)
- **Files:**
  - Edit `frontend/src/features/matters/ReportsScreen.tsx`
  - Edit `frontend/src/app/recovery.ts`
  - Edit `frontend/src/app/recovery.test.ts` (create if absent)
- **Implementation:**
  - Fix contradictory empty-state copy in `ReportsScreen.tsx:77-80` so it points directly to the working Sources / Intake CTA (`Start source intake for this matter`) in FR/NL/EN.
  - Extend `recovery.ts` memory-only read-only return-route allowlist to also preserve safe read-only matter destinations (`/matters/:uuid/sources`, `/matters/:uuid/inventory`, `/matters/:uuid/exports?brief=:uuid&snapshot=:sha`, `/matters/:uuid/briefs/:uuid/legal?snapshot=:sha`) while still discarding tokens, form values, and arbitrary query parameters and requiring fresh authorization on reload.
- **Verification:** Unit tests for `recoveryDestination()` covering valid, invalid, tampered, and cross-origin paths; Playwright re-auth recovery test.

---

### Phase 4 — Corrections, Scoped DOCX Editor & Signed Export/Receipt (`PR-C1`)

*Goal: Make recheck comparison delta-first, put signed export download above the 52-source manifest, audit `/edit`, and craft the 4-part receipt.*

#### `M4.1` — Delta-first correction comparison & progressive technical disclosure (fixes **UX-09**)
- **Files:**
  - Edit `frontend/src/features/corrections/CorrectionPanel.tsx`
  - Create `frontend/src/features/corrections/RecheckDeltaTable.tsx`
- **Implementation:**
  - Replace the raw `<pre>{JSON.stringify(report.coverage, null, 2)}</pre>` and full dual dump of all findings (`CorrectionPanel.tsx:722-769`) with:
    1. **Compact summary header:** changed / resolved / newly broken / still unresolved counts + explicit notice that previous AI opinions & human decisions are not carried forward.
    2. **Delta-first table** showing only changed, drifted, or unresolved findings by default, with a toggle/filter (`Changed & unresolved` | `All previous` | `All rechecked`) and direct deep-links to inspect each finding.
    3. **Expandable technical details disclosure** holding the raw snapshot hashes, `WordParagraphScope`, and raw coverage JSON (1 click away, never deleted).
- **Verification:** Playwright test with a 58-finding recheck fixture verifying delta rows render first, raw JSON is collapsed inside `<details>`, and clicking a changed row opens the exact new snapshot finding.

#### `M4.2` — Audit & align `ScopedDocxEditor` (`/matters/:caseId/briefs/:briefId/edit`)
- **Files:**
  - Inspect & edit `frontend/src/features/docx-editor/DocxEditor.tsx` and `NativeWordHandoff.tsx`
- **Implementation:**
  - Audit for hardcoded English strings, unguarded dirty edits, 44px primary buttons, `--control-line` borders, FR/NL labels, and consistent shell framing so Step 5 of the 7-step journey matches the v0.2.0 workbench quality.
- **Verification:** Playwright test on `/matters/:caseId/briefs/:briefId/edit` in FR and NL (light mode, keyboard, dirty guard, narrow viewport).

#### `M4.3` — Export summary & download above 52-source manifest (fixes **UX-11**)
- **Files:**
  - Edit `frontend/src/features/exports/ExportsScreen.tsx`
  - Edit `frontend/src/app/theme.css`
- **Implementation:**
  - Reorder the selected-release card so the lawyer immediately sees:
    1. **Release header:** Selected revision/snapshot (4+4 copyable hash), Frozen release scope badge (`Partial review — N unreviewed` vs `All detected findings reviewed` vs `Legacy unclassified`), actor & Brussels timestamp, and the translated HMAC vs Offline SHA-256 / non-QES notice (§6.4).
    2. **Primary download bar:** Format selector (`Annotated DOCX`, `Markdown`, `JSON`), byte length & artifact SHA-256 (copyable), and primary `Verify SHA-256 and download {FORMAT}` button — **positioned BEFORE** the 52-source manifest and reference links!
    3. **Searchable / expandable manifest details:** `Preserved originals (52)` (searchable table/disclosure), `Frozen reference destinations`, `Statutory evidence provenance`, `Limitations`, and `Release history`.
  - Guarantee that scaling from **2 to 52 original sources produces 0 px vertical displacement** of the primary download button.
- **Verification:** Playwright measurement test comparing 2-source vs 52-source export fixtures at `1440×900` and `390×844` — assert `Math.abs(y52 - y2) <= 8` px and download stays in the first viewport; verify real SHA-256 round-trip download in FR/NL/EN.

#### `M4.4` — 4-part human-readable receipt & DOCX export layout (Design Ref **§6.3a, §8.3, §8.4**)
- **Files:**
  - Edit `infrastructure/parsers/dossier_docx_export.py`
  - Edit `tests/test_signed_export_integrity.py` and `tests/test_f6_reviewed_exports.py`
- **Implementation:**
  - Structure the generated DOCX / Markdown human-readable report into the clean 4-part layout while keeping `caseproof-reviewed-release-v1` signed manifest fields & signature verification 100% compatible:
    1. **Cover summary:** Dossier ref, Word revision SHA-256, corpus pack SHA-256, release scope (complete/partial + acknowledgement), per-category counts in canonical order (`écart · impossible · appréciation · correspondance`, never percentages or global OK), and verbatim scope/limitation sentences in report language.
    2. **Findings & human decisions:** Excerpt, pièce & 3-space page locator (PDF/printed/bundle), category, all 4 dimensions, attributed human decision (actor, Brussels timestamp, rationale), and revision lineage.
    3. **Statutory evidence provenance & optional AI summary** (kept strictly separate from findings table; never renders if unused).
    4. **Integrity block:** Artifact digests, HMAC vs Offline SHA-256 / non-QES notice in FR/NL/EN, detached verification instructions — zero seal/stamp/ornamental frame (**T10**).
- **Verification:** Backend pytest on DOCX/Markdown/JSON export + signed manifest round-trip verification + OOXML validity check.

---

### Phase D — Independent Backend & Postgres Migration Track (`PR-DB1`, Fixes **UX-04**)

*Goal: Persist and expose human matter titles and chronological report ordering through a properly reviewed, least-privilege PostgreSQL migration — isolated from pure frontend batches.*

#### `MD.1` — Reviewed Postgres migration for `cases.title` & chronological report cursor
- **Files:**
  - Create `supabase/migrations/<timestamp>_caseproof_matter_title_and_report_order.sql`
  - Inspect & update `apps/api/signed_supabase_matter_catalog.py`
  - Inspect & update `apps/api/workspace_intake.py` & `apps/api/workspace_catalog.py`
  - Update `application/litigation/workspace_contract.py`
  - Run `python -m scripts.generate_frontend_contract` + `npm run contracts:generate`
- **Implementation:**
  - Add nullable `title text check (title is null or length(btrim(title)) between 1 and 160)` to `caseproof.cases` (nullable so legacy rows remain valid without backfill invention).
  - Update the matter creation RPC (`p_action = 'create'`) to persist `btrim(p_data->>'name')` into `caseproof.cases.title` (instead of validating and discarding it).
  - Update `SECURITY INVOKER` view `public.caseproof_private_matters` to expose `c.title` and `c.updated_at` (preserving `security_invoker = true, security_barrier = true` and exact RLS grants).
  - Update `public.caseproof_workspace_reports` (or add a clean chronological index `(org_id, case_id, created_at desc, snapshot_hash desc)`) so reports order newest-first by `(created_at DESC, snapshot_hash DESC)` with a strict composite keyset cursor — never sorting SHA-256 hashes as timestamps.
  - Update `MatterView` in `workspace_contract.py` with optional `title: str | None` and `updated_at: str | None` (additive, backward-compatible).
- **Verification:**
  - Disposable PostgreSQL fresh-install + historical-upgrade migration tests (`test_migration_inventory.py`, `test_migration_lineage.py`, `test_supabase_cli_local_replay.py`, `test_s2_002_sql_contracts.py`).
  - After PR merge & owner approval: apply to `caseproof-dev` (`ldwmocpxwskvhoojndrd`) via connected Supabase MCP `apply_migration`, verify with `list_migrations`, read-only RLS checks, and `get_advisors`.

#### `MD.2` — Wire human matter titles & chronological report list in frontend (completes **UX-04**)
- **Files:**
  - Edit `frontend/src/features/matters/MattersScreen.tsx`
  - Edit `frontend/src/features/matters/ReportsScreen.tsx`
  - Edit `frontend/src/shared/api/workspace.ts`
- **Implementation:**
  - Display `matter.title` as the primary headline (with short `case_id` prefix as muted secondary mono metadata; explicit `"Untitled matter"` fallback for legacy rows with `title === null`).
  - Search filters across `title`, `case_id`, and localized `state`.
  - Remove the `"Reports are ordered by snapshot identifier, not by date"` disclaimer once chronological backend ordering is live; show newest report first with Brussels locale timestamp and 1-click resume.
- **Verification:** Playwright test creating a named matter, reopening catalogue, searching by title, and resuming within 2 actions.

#### `MD.3` — Reconcile `UNVERIFIED` semantics in `exhibit_coverage.py` (optional cleanup from Audit)
- **Files:**
  - Review `application/litigation/rule_results.py` and `application/litigation/exhibit_coverage.py:157`
- **Implementation:**
  - Either align `exhibit_coverage.py:157` to return `UNDETERMINED` (with reason `R_ABSENT`) so `UNVERIFIED` remains strictly reserved for *legal article absent from chosen corpus*, **or** explicitly update `rule_results.py`'s contract docstring & `docs/standards/rule-result-contract-v1.md` if `UNVERIFIED` intentionally covers absent exhibits. Document the decision in an ADR/note.
- **Verification:** Backend `pytest tests/test_rule_results* tests/test_exhibit_coverage*`.

---

### Phase 5 — Automated Truth Gates (T1–T12), Visual Matrix & Acceptance (`PR-C2`)

*Goal: Turn every invariant from both documents into automated CI merge gates and measure real before/after UX metrics against `v0.1.0`.*

#### `M5.1` — Automated CI Truth Protocol Tests (Design Ref **§3 T1–T12**)
- **Files:**
  - Create `frontend/tests/truth-protocol.spec.ts`
  - Edit `.github/workflows/frontend-foundation.yml` (wire `scripts/contrast_audit.py` + `truth-protocol.spec.ts`)
- **Implementation:**
  - Implement executable assertions for every rule:
    - **T1:** No `[data-origin="ai"]` element carries `data-tone="success"` or `✓`.
    - **T2:** No `impossible` or `unverified` chip uses `--success` / `✓`, and every one renders its reason.
    - **T3:** No global overall score, percentage, or "all verified" badge in dossier summary.
    - **T4:** Every engine/dimension state maps 1-to-1 to its frozen label in FR/NL/EN (zero raw underscores).
    - **T5:** Greyscale CSS filter snapshot check + label+icon+pattern presence on every state chip.
    - **T6:** Scope limitation line present wherever PASS/`correspondance` renders.
    - **T7:** Every saved human decision displays actor + Brussels timestamp.
    - **T8:** Out-of-corpus legal article renders `UnverifiedBadge` (never blank, never green).
    - **T9:** Original PDF canvas has `filter: none` and zero CSS inversion.
    - **T10:** Forbidden-word scan (`constat d'huissier` used affirmatively, `certified`, `signature électronique qualifiée` claimed, seal/stamp SVGs) across UI & export templates.
    - **T11:** AI-off fixture contains zero `[data-origin="ai"]` or AI tab elements.
    - **T12:** Consent view asserts scope, recipient, 5-minute duration, equal-weight decline, revoke button, and "not recalled" statement.
- **Verification:** Intentionally break a rule locally to confirm CI turns red, then restore to green.

#### `M5.2` — Controlled Browser Measurement Benchmark (`v0.1.0` vs `v0.2.0`)
- **Files:**
  - Create `frontend/tests/v02-ux-metrics.spec.ts`
  - Create `docs/V0_2_0_UX_ACCEPTANCE_REPORT.md` (populated only from actual measured runs)
- **Implementation:**
  - Run identical synthetic fixtures against `v0.2.0` across **FR & NL** at `1440×900`, `1366×768`, `1280×844`, `1024×768`, `768×1024`, `390×844`, `320×844`, and `200%` zoom, measuring:
    - Sources (52 originals): primary next action y-coordinate (`<= 1` viewport / sticky bar).
    - Inventory (50 prebound unconfirmed PDFs): total height, mounted `<select>` count (`<= 3`), time/clicks to search & edit 50th exhibit, Save y-coordinate.
    - Review workbench (120 mixed FR/NL findings): zero wrong-page jumps, zero unsaved draft loss, draft column width at `1280px` & `1366px`, mobile source-pane tap reachability.
    - Export (2 vs 52 sources): vertical displacement of Download button (`<= 8px`), real downloaded DOCX SHA-256 verification.
    - Accessibility: `axe-core` zero serious/critical violations, keyboard-only full journey, forced-colors mode, reduced-motion mode.
- **Verification:** Full backend pytest + Ruff + strict mypy + architecture checks + frontend lint/typecheck/Vitest/build/Playwright + contrast audit + green GitHub Actions on all PRs.

---

## 4. Recommended Execution Order & Quality Gates

1. **Execute one phase per PR** (`PR-A1` → `PR-A2` → `PR-B1` → `PR-B2` → `PR-C1` → `PR-C2`, with `PR-DB1` running independently once owner approves the Postgres migration).
2. **Every PR must pass locally before push:**
   - Backend (when touched): `check_architecture.py`, `ruff check .`, `mypy --strict`, `generate_frontend_contract --check`, affected + full `pytest`.
   - Frontend: `npm run contracts:check`, `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`, `npx playwright test`, and `python scripts/contrast_audit.py frontend/src/app/contrast-pairs.v1.json` (from `PR-A2` onward).
3. **Never skip manual visual review of screenshots** at `1440×900`, `1280×844`, `390×844`, `320×844`, and greyscale in both FR and NL before marking a PR ready for merge.
4. **Do not spend Requesty EU credits during UI/UX phases.** Keep live AI evaluation strictly separate once `v0.2.0` UI is green.
