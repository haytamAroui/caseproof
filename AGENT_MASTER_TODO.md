# CaseProof — Agent Master TODO

**Date:** 2026-12-21 (reconciled against `main` @ `7e091844`, PR #279)
**Status:** Active execution checklist for humans and coding agents.
**Authority:** `CONSTITUTION.md` and security ADRs > [docs/ROADMAP.md](docs/ROADMAP.md) > [docs/security/PILOT_DATA_SECURITY_GATE.md](docs/security/PILOT_DATA_SECURITY_GATE.md) > backend contracts > [frontend/BLUEPRINT.md](frontend/BLUEPRINT.md).
**What this file is:** the single active order of remaining work from `7e091844` to a controlled Belgian pilot. It supersedes `docs/CASEPROOF_AGENT_MASTER_TODO.md` (3 Nov historical archive) and the 19 Dec snapshot below.

## Feature freeze rule (effective 2026-12-21)

Do **not** add new AI models, prompt waves, vector databases, agent frameworks, or speculative detection heuristics before completing the deployment blockers (Steps 5–7), practitioner discovery (Step 4), and `SEC-01..16` gates (Step 11).

## Completed steps from the 19 Dec 11-step plan (verified on `main` @ `7e091844`)

| # | Step | State at `7e091844` | Verified Evidence |
| --- | --- | --- | --- |
| 1 | PR #266 — isolated OCR second read & quotation spacing | **MERGED** | Merged on `main` (B1 resolved). |
| 2 | PR #243 — workspace shell redesign (`frontend/`) | **MERGED** | Merged `2026-12-19` (B2 resolved). |
| 3 | PR #269 — signed source-rights recording API & FR/NL/EN panel | **MERGED** | Merged `eb77ba27`; dev migration `20261220032500` applied on `caseproof-dev`. |
| 8 | Luna run ledger PostgreSQL backend | **IMPLEMENTED (code)** | Migration `20261220161500_caseproof_luna_private_ledger.sql` + `CASEPROOF_LUNA_POSTGRES_DSN` wired in `apps/api/signed_live_composition.py` (mutual exclusion with SQLite enforced; `docs/LUNA_SIGNED_LOCAL_HOST.md` updated). |
| 9 | PR #267 + #271/#273–#276 — opt-in Luna + Decision-1 synthetic validation | **MERGED (synthetic only)** | Live FR/NL Requesty EU synthetic runs + 50-case v5 neutral replay (`34/50` exact, `0` unflagged false clear). **Pilot 1 stays AI OFF**; native consent remains fenced to one dev fixture. |
| 10 | PR #272 — 180-page bilingual synthetic dossier stress test | **MERGED (synthetic only)** | 180-page synthetic FR/NL dossier + 12 scanned OCR pages passed (`22/22`); real court-bundle stress remains part of M5 pilot. |
| + | PR #270, #275, #277–#279 — deterministic accuracy & server-side reconciliation | **MERGED** | 100/100 deterministic FR/NL benchmark, 56/56 shared FR/NL cross-passage parity frozen in server snapshots & reviewed exports (cited physical page lines only, not cross-exhibit). |

## Remaining open steps — strict execution order

### Track A — Topology-agnostic engineering unblockers (start now, no interviews required)

| # | Step | Owner | Done when |
| --- | --- | --- | --- |
| **6** | **De-hardcode `ldwmocpxwskvhoojndrd` & separate non-dev runtime config.** | Engineering | **MERGED (`1208c213`, PR #281, `33/33` CI green).** Validated `apps/api/supabase_config.py` + static guard across runtime/scripts; non-loopback 403 preserved; `dev_live_entry.py` remains dev-only until Step 7. |
| **5** | **ADR 0037 — clean fresh-install migration baseline (Issue #216).** | Engineering + Owner decision | **MERGED (`4b9bf1f3`, PR #282, `36/36` CI green).** Reordered the single never-applied repo-only file `20261030114000` → `20261030140500` (0 SQL bytes edited, 73 applied receipts & 8 archives untouched); unmodified natural-order PG17 + Supabase CLI `3.1.0` `db reset --local --no-seed` pass across all 78 migrations; live `caseproof-dev` untouched. |

### Track B — Founder discovery & external operator gates (parallel — starts today)

| # | Step | Owner | Done when |
| --- | --- | --- | --- |
| **4** | **Five Belgian FR/NL litigator interviews & 2 observed workflows (`M5-01`).** Use local synthetic demo (`scripts/run_prefiling_partner_demo.py`). Lock pain/willingness to pay, buyer authority, real dossier scale/bundle tools, and acceptable hosting model. | Founder | 5 interviews + 2 observations recorded in `docs/m5/` with written pricing and hosting topology answers (unblocks Step 7). |
| **O1** | **Security operator gate (Issue #214) & trademark (`OPS-01`).** Rotate dev secrets, confirm `caseproof-dev` GitHub Environment reviewer + `main` ruleset (`issue #5`), and initiate EUIPO/BOIP clearance for the provisional name *CaseProof*. | Owner / IP counsel | Secret rotation & protected live-CI receipts recorded; trademark search filed. |

### Track C — Packaging, `SEC-01..16`, and controlled anonymized pilot (after Step 4 hosting decision)

| # | Step | Owner | Done when |
| --- | --- | --- | --- |
| **7** | **Production packaging, isolated OCR worker wiring & TLS.** `docker/api.Dockerfile`, `docker/ocr-worker-service.Dockerfile`, `docker/proxy.Dockerfile`, `docker/docker-compose.prod.yml`, `apps/api/packaged_entry.py`, `apps/ocr_worker/server.py`, `infrastructure/parsers/remote_ocr_client.py`, `apps/api/log_redaction.py`, and `scripts/verify_packaged_stack.py` (AI OFF, rights enforced, TLS 1.2/1.3, OS-egress-denied OCR worker, redacted logs). | Engineering | **MERGED (`694b950f`, PR #283, `40/40` CI green).** Step 4 hosting topology decision and `SEC-01..16` remain open. |
| **7b** | **Pilot write authorization & credential isolation (ADR 0045).** Isolated `write-authorizer` service (`apps/write_authorizer/`, `docker/write-authorizer.Dockerfile`) holding `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY` outside `api`, strict two-RPC allowlist, HMAC/timestamp/nonce replay protection, fresh Auth/permission/rights/Storage verification, hash-chained audit log, AI OFF. | Engineering | **MERGED (`a2c31531`, PR #284, `37/37` CI green, 1 skipped).** |
| **7c** | **Opt-in AI packaging & complete browser-only acceptance (ADR 0046).** Default `CASEPROOF_LUNA_DEEP_REVIEW=off` + fail-closed `confidential_client` AI block; opt-in `synthetic_demo` / `approved_anonymized_pilot` with explicit consent, encrypted ledger & budget cap; `IntakeScreen` rights-reservation reveal fix; zero-paid-call TLS Requesty stub + full Chromium UI acceptance in `packaged-disposable`. | Engineering | PR #285 open on `feat/ai-enabled-browser-acceptance`; `SEC-01..16` and confidential-client AI authorization remain open. |
| **11** | **Pilot (AI OFF) + `SEC-01..16` sign-off (`M5`).** Currently `0/16` approved (`12 PARTIAL`, `4 OPEN`: `SEC-02` TLS, `SEC-09` subprocessors, `SEC-10` Belgian bar secrecy/GDPR DPA, `SEC-12` proportionate pentest). | Owner + External security/legal + Pilot firms | All `SEC-01..16` approved with dated evidence for the exact target environment; AI path disabled by default; 3–5 anonymized Belgian dossiers evaluated with 2–3 practising lawyers; written `P5-01` decision (`PROCEED / REFINE / RECONSIDER`). No real client data before sign-off. |

## Rules that do not change

- One coherent PR per step; backend, frontend, contracts, tests, documentation, and rollback together. No step widens another.
- Never mark a step done on CI green alone when an independent legal, security, privacy, or signed-browser review is required.
- Record for each completed step: **ID | owner | baseline SHA | state | scope | contracts | paths | tests | CI URL | browser evidence | risk | rollback | reviewer decision**.
- Keep open GitHub issues/PRs aligned with real blockers; never autonomously merge, deploy, rotate credentials, or process confidential client files.
