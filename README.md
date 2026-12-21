# CaseProof — pre-submission evidence verification for Belgian litigation

> **Verified baseline (21 December 2026, `main` @ `7e091844`, PR #279):** functional pre-commercial product ready for deployment hardening and controlled practitioner discovery — **not** yet pilot-authorized, security-signed-off, or commercially released.

[Authoritative 24 November 2026 product strategy & competitive blueprint](docs/PRODUCT_STRATEGY_2026-11-24.md) ([ADR 0038](docs/adr/0038-pre-filing-truth-layer-and-competitive-strategy.md)): independent pre-filing truth audit (for human- and AI-drafted Belgian FR/NL conclusions), 7 core pillars, reconciled Pilot Core + bounded offline legal corpus / subtle-trap / lawyer-conditions target extensions, explicit non-goals, and Single Official UI Lock (`frontend/`).

[Authoritative M0–M6 roadmap](docs/ROADMAP.md) · [Product workflow](docs/PRODUCT_WORKFLOW.md) · [Active execution TODO](AGENT_MASTER_TODO.md) · [Dated engineering evidence](docs/STATUS.md) · [Pilot security gate (`SEC-01..16`)](docs/security/PILOT_DATA_SECURITY_GATE.md)

## Product scope and non-negotiable boundaries

**Frozen first commercial hypothesis (28 October 2026, [ADR 0018](docs/adr/0018-pre-submission-verification-freeze.md)):** upload conclusions DOCX, a separately confirmed Stuk/Pièce inventory and preserved PDF/scanned exhibits; inspect reference identity, physical/printed/bundle pages, literal/typed fidelity and OCR uncertainty; record source-bound human decisions; recheck corrected Word drafts; and export a scope-bound reviewed DOCX/report. **Web workspace first; Word and deployed MCP are optional channels, not pilot blockers.** No AI brief drafting, PDF bundle merging/stamping, general case-law search, court e-Filing, automated Book 8 sufficiency, or global green "verified" badge.

**Long-term vision ([ADR 0019](docs/adr/0019-evidence-engine-and-first-market.md)):** one reusable pure Python evidence kernel (`packages/evidence_kernel/`), one focused Belgian litigation product today, evidence-led expansion only after measured practitioner pull, technical fit, commercial commitment, and explicit owner approval.

## Current engineering state (`7e091844`, 21 December 2026)

| Capability | Status at `7e091844` | Verified Scope & Limits |
|---|---|---|
| Official React/TS 3-pane cockpit (`frontend/`) | **Implemented** (PR #243, #269, #279) | FR/NL/EN UI, `pdfjs-dist` source canvas, rights-recording panel, advisory evidence-status banners, Vitest + Playwright + axe CI. |
| Deterministic exhibit, page & quote verification | **Implemented** (PR #265, #266, #270, #277–#279) | 4 independent dimensions, 3-space pagination, real OCR (`LocalPDFOCR`), 100/100 synthetic FR/NL accuracy benchmark, 56/56 FR/NL cross-passage parity frozen server-side in snapshots & exports. Server reconciliation inspects the cited physical page's lines, not other pages/exhibits. |
| Signed human review, Word recheck & export | **Implemented** (PR #159, #185, #191, #267, #279) | Version-bound decisions, Word reimport invalidation, signed DOCX/JSON/Markdown releases (`CASEPROOF_RECEIPT_HMAC_SECRET`), cold reopen. |
| Document rights enforcement & recording | **Implemented** (PR #269) | Signed rights recording API + FR/NL/EN panel + `caseproof-dev` migration applied. |
| Optional AI deep review (Luna + Decision-1) | **Opt-in / synthetic-verified** (PR #267, #271, #273–#276) | Requesty EU tested on synthetic FR/NL dossiers & 50-case stratified set (`34/50` exact, `0` unflagged false clear). Strictly advisory; **disabled by default and OFF for Pilot 1**; Requesty EU residency not independently audited. |
| 180-page bilingual stress validation | **Synthetic only** (PR #272) | Synthetic 180-page FR/NL dossier + 12 scanned OCR pages passed; not yet tested on real court bundles. |
| Clean fresh DB install & non-dev packaging | **BLOCKED / OPEN** | [ADR 0037](docs/adr/0037-migration-history-reconciliation.md) / Issue [#216](https://github.com/haytamAroui/caseproof/issues/216) (natural-order migration replay fails); dev project ref hardcoded across runtime/scripts; no production app Dockerfile/TLS packaging; `dev_live_entry.py` runs `LocalPDFOCR` in-process. |
| Security, confidentiality & practitioner pilot | **OPEN (`0/16` approved)** | [SEC-01..16](docs/security/SEC_01_16_EVIDENCE_INVENTORY_2026-11-25.md) (`12 PARTIAL`, `4 OPEN`: TLS, subprocessors, Belgian bar secrecy/DPA, pentest), Issue [#214](https://github.com/haytamAroui/caseproof/issues/214) credential rotation, EUIPO/BOIP trademark (`OPS-01`), and `M5` 5-lawyer discovery remain open. |

## Repository layout

- `packages/evidence_kernel/` — pure sector-neutral evidence contracts (no domain/FastAPI/ORM/LLM imports; enforced by `scripts/check_architecture.py`)
- `domains/disputes/` & `application/litigation/` — Belgian litigation verification, pagination, legal references, deterministic evidence-status reconciliation, and review services
- `domains/finance/` — preserved compatibility/reference reconciliation domain
- `apps/api/` — FastAPI routes, signed Supabase adapters, rights enforcement, and opt-in Luna/Decision-1 composition (`dev_live_entry.py` is dev-only)
- `frontend/` — sole official product UI (React 19 + strict TypeScript + Vite + `pdfjs-dist`, governed by [frontend/BLUEPRINT.md](frontend/BLUEPRINT.md))
- `supabase/migrations/` — 78 tracked SQL migrations (see [ADR 0037](docs/adr/0037-migration-history-reconciliation.md) for natural-order replay blocker)
- `docker/` — isolated OCR worker Dockerfiles (`ocr-worker.Dockerfile`, `ocr-egress.Dockerfile`)
- `docs/` — architecture decisions (`docs/adr/`), roadmap, strategy, security gates, and dated receipts

## Running local verification

Prerequisite: Python 3.11+ with `uv` (`uv.lock`), Node 24 (`frontend/package-lock.json`).

```bash
# Backend tests and architecture boundaries
uv sync --locked
uv run --locked pytest -q
uv run --locked python scripts/check_architecture.py
uv run --locked python -m scripts.check_clearbrief_roadmap

# Official frontend unit tests, typecheck, lint, boundaries, and build
cd frontend
npm ci
npm test -- --run
npm run typecheck
npm run lint
npm run build
```

For the local offline partner demo (no external calls, synthetic/rights-cleared fixtures only):

```bash
uv run --locked python -m scripts.run_prefiling_partner_demo
```

## Governance & references

- `CONSTITUTION.md` is the binding top-level policy; `git` and actual GitHub Actions CI are authoritative over handoff notes.
- [Historical Clearbrief feature ledger](docs/FEATURE_DELIVERY_MATRIX.md), [Word channel contract](docs/m3/WORD_INTEGRATION_ACCEPTANCE.md), [M4 delivery acceptance](docs/m4/DELIVERY_ACCEPTANCE.md), `apps/web/*`, and `apps/word_addin/` are retained as compatibility/integration references, not v1 launch gates.
- Do not upload real client documents before all [SEC-01..16](docs/security/PILOT_DATA_SECURITY_GATE.md) controls and data-rights approvals are signed off for the exact target environment.
