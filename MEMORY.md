# CaseProof — durable project handoff

**Navigation, not authority.** Verify `main` and GitHub CI before relying on this summary. Source of truth: [CONSTITUTION.md](CONSTITUTION.md), code/tests, approved ADRs, [docs/ROADMAP.md](docs/ROADMAP.md), and [docs/STATUS.md](docs/STATUS.md).

## 21 December 2026 — verified baseline (`main` @ `7e091844`, PR #279)

- **Product positioning ([ADR 0038](docs/adr/0038-pre-filing-truth-layer-and-competitive-strategy.md), [PRODUCT_STRATEGY_2026-11-24.md](docs/PRODUCT_STRATEGY_2026-11-24.md)):** **Step 3 — Independent Pre-Filing Truth Audit** for human- and AI-drafted Belgian FR/NL litigation conclusions, downstream of drafting (Word, Alice.law, Nexa Legal, Harvey, Copilot) and exhibit bundling (CourtMerge, PiecesPerfect/Praxis, Doxflow Legal) and upstream of court filing (DPA/e-Deposit/Rechtspraak). Single Official UI Lock: `frontend/` (React + strict TypeScript + `pdfjs-dist`, FR/NL/EN).
- **Implemented & CI-verified (synthetic/dev scope):**
  - Pure `packages/evidence_kernel/` + Belgian litigation verification across 4 independent dimensions & 3 page spaces (`pdf_page`, `printed_page`, `bundle_page`).
  - Redesigned 3-pane React cockpit (`PR #243`), whole-pleading verification (`PR #265`), isolated OCR & quotation spacing (`PR #266`), signed rights recording (`PR #269`), 100-case deterministic FR/NL benchmark (`PR #270`), 180-page bilingual synthetic dossier (`PR #272`), opt-in Requesty EU Luna/Decision-1 + Postgres private ledger (`PR #267`, `#271`, `#273`–`#276`), FR/NL deterministic evidence-status guards, cross-passage reconciliation & server-side snapshot/export freezing (`PR #277`–`#279`, 56/56 parity cases).
  - Live signed workbench ports in `apps/api/signed_live_composition.py` have zero `_MISSING_PORTS`; `ReviewRunLedger` supports PostgreSQL via `CASEPROOF_LUNA_POSTGRES_DSN`.
- **Active remaining blockers (see [AGENT_MASTER_TODO.md](AGENT_MASTER_TODO.md)):**
  1. **Step 6 (code):** De-hardcode `ldwmocpxwskvhoojndrd` across 17 runtime/script files (+ 10 tests + 1 SQL proposal) and separate a production-grade ASGI composition from `apps/api/dev_live_entry.py` (which also currently injects in-process `LocalPDFOCR`).
  2. **Step 5 (DB / [ADR 0037](docs/adr/0037-migration-history-reconciliation.md) / Issue [#216](https://github.com/haytamAroui/caseproof/issues/216)):** Reconcile migration ordering (`20261030114000_m05_ocr_sidecar_cleanup_fk.sql` vs `20261030140000_caseproof_phase3_private_ocr_geometry.sql`) so a clean empty database replays in natural order.
  3. **Step 4 (`M5-01`):** Complete 5 disconfirming Belgian FR/NL litigator interviews + 2 observed workflows to lock hosting topology, real bundle scale, and willingness to pay.
  4. **Step 7 & Step 11 (`SEC-01..16`, Issue [#214](https://github.com/haytamAroui/caseproof/issues/214), `OPS-01`):** Production Docker + isolated OCR worker + TLS packaging for chosen topology, credential rotation, EUIPO/BOIP trademark clearance, and external sign-off on all 16 security controls (`0/16` approved today; Pilot 1 runs **AI OFF**).
- **Important technical limits to preserve honestly:** server `evidence_status` reconciles nonempty lines of the cited physical page only (not other pages/exhibits); `tests/fixtures/blind_claims_v1/corpus.json` has `provenance_verified: false`; Requesty EU has no independent residency audit.
- **Never:** commit tokens, real client documents, signed URLs, private user IDs, or premature pilot/release approval claims.

## Historical baseline archive (superseded — provenance only)

- **30 October 2026 ([ADR 0019](docs/adr/0019-evidence-engine-and-first-market.md)):** reusable evidence engine, Belgian litigation first, web-first product, Word/MCP optional.
- **22 October 2026 (`PR #35`, `66db7366`):** early ExceptionDesk finance-slice baseline (`domains/finance` retained for compatibility only; commercial scope superseded by ADR 0018 & ADR 0038).
