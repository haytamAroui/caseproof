# CaseProof — Agent Master TODO

**Date:** 2026-12-19
**Status:** Execution checklist for agents. Unchecked items are not claims of missing implementation.
**Authority:** CONSTITUTION.md and the security ADRs > [docs/ROADMAP.md](ROADMAP.md) > backend contracts > frontend/BLUEPRINT.md > workflow v3.1.
**What this file is:** the order in which the remaining work is taken up, and the evidence each step must leave behind. It is not a second source of truth. Where it disagrees with ROADMAP.md or with [docs/security/PILOT_DATA_SECURITY_GATE.md](security/PILOT_DATA_SECURITY_GATE.md), those win and this file is corrected.
**Supersedes:** the 3 November baseline and the 5 November engineering reconciliation below, which stay in this file as a historical record only.

## Blockers — decisions only the owner can take

Nothing below starts while one of these is open, in the order they block.

| # | Decision | Blocks | Where the facts are |
| --- | --- | --- | --- |
| B1 | Point 03 locator hunk and the reason rename on PR #266: yes or no | Step 1 | PR #266. Two hunks, 9 lines each plus a fourth file (`pleading_evidence.py`) and three test assertions. Without them FR legal stays at 5 false `sub_article_locator` refusals; NL is unaffected |
| B2 | Merge PR #243 (workspace shell) now, and in which order relative to the rights panel | Steps 2 and 3 | PR #243. The rights panel is built on the redesigned shell, so the panel follows #243; #243 has been parked since 16 December |
| B3 | Luna consent UX on PR #267 and the combined test that proves it end to end | Step 9 | PR #267. Consent is now a recorded grant written by the disclosed Verify action, enforced per call, revocable with purge; the open point is whether the Verify button may carry that meaning, and the combined FR/NL run on one snapshot |

## The plan — eleven steps

### NOW — merge-ready work and the five interviews

| # | Step | Done when |
| --- | --- | --- |
| 1 | **PR #266, the isolated OCR and quotation fix.** Take B1, then merge in the agreed order with #243's sequencing note. | The decided hunks are in or explicitly dropped; suite green on the final head; the FR/NL signed journey re-run on that head with the changed-word control |
| 2 | **PR #243, the workspace shell redesign.** Merge before the rights panel, because the panel is built on it. | #243 merged on green CI; no unrelated change rides along |
| 3 | **Rights-recording feature PR.** The recording routes and UI only (`source_rights.py`, the intake rights routes, the panel): enforcement is already on main, recording is not, so a rights-enforced boot cannot intake a new draft today. | A signed dev boot with rights enforcement on can record a `process` policy for a source and then preserve it, with a test that the un-recorded case still refuses |
| 4 | **Five litigator interviews.** Synthetic dossier demo, willingness to pay, and the hosting model question (their own environment, ours, or a shared EU host). | Five interviews recorded with the demo shown, the pricing answer written down, and the hosting answer written down, because step 7 waits on it |

### Phase 1 — topology-agnostic hardening, immediately

These two do not depend on the hosting answer and do not wait for the interviews.

| # | Step | Done when |
| --- | --- | --- |
| 5 | **ADR 0037, migration history.** `20261030114000_m05_ocr_sidecar_cleanup_fk.sql` alters `caseproof.ocr_geometry_sidecars`, which `20261030140000_caseproof_phase3_private_ocr_geometry.sql` creates, so a natural-order fresh replay fails. | A fresh replay from an empty database succeeds in filename order, with no hand-reordered or untracked SQL, and the ADR's BLOCKED status is lifted on that evidence |
| 6 | **De-hardcode the dev project ref.** `ldwmocpxwskvhoojndrd` is written into 25 Python files, including `apps/api/workspace_auth.py:20` and the signed storage adapters. | One explicit configuration source, no literal ref in runtime modules, and the loopback-only dev app still refuses non-loopback clients with 403 |

### Phase 2 — AI, once it is decided

| # | Step | Done when |
| --- | --- | --- |
| 7 | **Docker and TLS packaging.** Waits for the hosting answer from step 4; the shape of the image and the certificate story follow from it. | A packaged deployment runs the signed journey with TLS, with the loopback-only dev mode still the default locally |
| 8 | **Luna run ledger, SQLite to PostgreSQL.** Moves before AI opt-in, not before the pilot: the ledger holds the spend and the run identity, so it must be durable before anyone can spend on a real dossier. | The ledger survives restart and concurrent hosts on PostgreSQL, with the existing single-flight and no-refund tests re-run against it |
| 9 | **AI opt-in, after B3.** PR #267's consent path plus the combined test: FR and NL, one snapshot, real budget cap, signed Word correction, revoke negative. | The combined run passes with exact call counts and spend, consent visible on screen, revocation purging without refund, and the four-compartment export keeping Tier-1 verdicts untouched |

### Phase 3 — pilot

| # | Step | Done when |
| --- | --- | --- |
| 10 | **150–200 page stress test.** One real-sized pleading bundle, not the synthetic five-page one. | Intake, check, correction, recheck and export complete within the documented budgets, with the failure modes at the limit recorded |
| 11 | **Pilot, AI off, SEC gates first.** No client or confidential material before SEC-01..16 are reviewed and approved for that exact environment. | SEC-01..16 each approved with dated evidence; the pilot runs with the AI path disabled; no client data touched before that approval |

## Rules that do not change

- One coherent PR per step; backend, frontend, contracts, tests, documentation and rollback together. No step widens another.
- Never mark a step done on CI green alone when an independent legal, security or privacy review is required, or when a signed-browser run is required.
- Record for each step: **ID | owner | baseline SHA | state | scope | contracts | paths | tests | CI URL | browser evidence | risk | rollback | reviewer decision**.
- Definition of done: merged into the intended branch, contracts consistent, tests and CI green with skips explained, negative authorization and lifecycle tests passing, real signed-browser journey where required, exact final SHA and evidence links recorded, independent gates explicitly approved. Otherwise OPEN or BLOCKED.
- Prefer cohesive PRs over a stream of small ones; run the expensive full CI once the change set is coherent; never suppress a required gate to save time.

---

## Superseded — historical record (3 November baseline, 5 November reconciliation)

The content below is kept for provenance. It is superseded by the plan above and must not be used to order work.

## 5 November 2026 — Engineering reconciliation

| Area | Verified evidence | Open acceptance |
| --- | --- | --- |
| P2 reviewer workspace | [PR #189](https://github.com/haytamAroui/caseproof/pull/189) merged. Its [final-head signed F4 run](https://github.com/haytamAroui/caseproof/actions/runs/41910465683) passed. The PR also added the T52 mixed-size PDF and non-zero CropBox regression. | Independent authorization review, representative corpus and manual accessibility. |
| P3 / T65 table-cell correction | The changes from [PR #190](https://github.com/haytamAroui/caseproof/pull/190) landed through [PR #191](https://github.com/haytamAroui/caseproof/pull/191) at [`b0e500fc`](https://github.com/haytamAroui/caseproof/commit/b0e500fccf77a875bd4d10e61cd9b09f1d91dff7). The [signed table-cell run](https://github.com/haytamAroui/caseproof/actions/runs/41916090652) passed on the original PR #190 head. PR #190 was closed as superseded. | Independent authorization and provenance review and actual desktop Word compatibility. |
| P3 document-wide DOCX editing | Dev migrations `20261105081249` and `20261105100916` are applied. The [signed Phase A/B run](https://github.com/haytamAroui/caseproof/actions/runs/42008220354) passed activation, recheck, revocation, and cleanup. | Independent security and actual document-host compatibility remain pending with the pilot partner. |
| T70 dev migration reconciliation | [Supabase migration history](https://supabase.com/dashboard/project/ldwmocpxwskvhoojndrd/database/migrations) records the signed page worker as `20261105104752`. The recorded SQL matches [the repository migration](https://github.com/haytamAroui/caseproof/blob/b0e500fccf77a875bd4d10e61cd9b09f1d91dff7/supabase/migrations/20261031112127_signed_page_worker.sql), version `20261031112127`. All three tables have RLS enabled and no direct anonymous or authenticated grants. The catalog audit found no additional approved dev SQL to apply. | Migration history has timestamp drift. The authenticated security-definer RPC still needs independent review and live signed worker acceptance. |
| P6 pilot readiness | T77 signed engineering acceptance passed for its recorded scope. | T61 document hosts, T70 independent security, T72 dependency risk, T73 privacy/egress, T74 operational Supabase restore, T75 manual accessibility, T76 rights-cleared corpus, T78 practitioner evidence and T79 pilot approval remain open. |

## Agent execution protocol
1. Before editing, inspect current main, open PRs, docs/STATUS.md, frontend/BLUEPRINT.md, workflow v3.1, and relevant ADRs. Record exact SHA and links.
2. For every item classify VERIFIED COMPLETE / PARTIAL / MISSING / BLOCKED, with code paths, tests and evidence. Do not infer completion from a PR title or green CI.
3. Implement bounded vertical slices using existing FastAPI + React/Vite architecture; preserve Pydantic → JSON Schema → generated TS + AJV contracts.
4. One coherent PR per slice; include backend, frontend, migrations, tests, documentation, rollback, and contract drift checks where applicable. Avoid speculative rewrites.
5. Require tenant isolation, signed-user authorization, revocation, stale-write handling, deterministic replay, restart/cold reopen and actual bytes where relevant.
6. Run targeted tests, applicable CI and genuine signed-browser acceptance. Record run URLs, final SHA, failures, skips, independent approvals and residual risks.
7. Never mark a task complete without direct evidence. Never merge on CI green alone if required independent legal/security/privacy review or live gates remain open.

## P0 — Reconcile baseline and unblock safe work
- [ ] P0.1 Audit current main and open PRs; record F1–F6 status, final SHAs, CI run links and remaining gates in docs/STATUS.md.
- [ ] P0.2 Compare blueprint and workflow v3.1 against code and tests; create a traceability matrix with acceptance IDs, implementation locations and evidence.
- [ ] P0.3 Review any pending F5/F6 blockers, including permission-scoped recovery, bounded DOCX previews, saved human review before commit, superseded recheck, and changed-intake inventory rendering. Verify before changing.
- [ ] P0.4 Confirm dependency versions, licensing and zero-egress policy; do not add AGPL dependencies.

## P1 — Security, intake and deterministic evidence
- [ ] P1.1 Harden XML discovery using defusedxml; prohibit DTD, entities and external references; test malicious DOCX/XML and safe fixtures.
- [ ] P1.2 Audit file intake, SHA-256 and size checks, org isolation, corruption rejection, retries and authorized readback.
- [ ] P1.3 Audit inventory preservation, changed-intake confirmation, identity mapping and cross-source coverage with real backend + browser.
- [ ] P1.4 Verify page-space transforms and raster overlay alignment on scanned/rotated/cropped PDFs; never treat OCR crops as proven location.
- [ ] P1.5 Confirm uncertainty states, unsupported-language handling, deterministic findings and no false NOT_IN_INVENTORY before confirmation.

## P2 — Reviewer workspace (F4)
- [ ] P2.1 Audit findings table, filters, keyboard actions, accessibility, locale NL/FR/EN and honest status semantics.
- [ ] P2.2 Verify split DOCX/PDF viewer, source pixels, selectable crops, OCR X-ray and legal redline with precise provenance.
- [ ] P2.3 Verify independent human decisions, durable receipts, lost-ack reconciliation, permission/revocation and cold reopening.
- [ ] P2.4 Run genuine signed-browser acceptance and record exact evidence.

## P3 — Correction and recheck (F5)
- [ ] P3.1 Exact DOCX anchors and bounded before/after previews; fail closed on unsupported or ambiguous edits.
- [ ] P3.2 Require saved human review before commit; permission-scoped recovery; suppress recheck for superseded drafts.
- [ ] P3.3 Durable commit, activation, recheck bound to activated version and old/new report comparison.
- [ ] P3.4 Test interrupted commits, unknown outcomes, derivative cleanup, concurrent writes, stale versions, restart and revocation.
- [ ] P3.5 Genuine signed-browser preview → review → commit → activate → recheck → compare → cold reopen.

## P4 — Export and historical reopening (F6)
- [ ] P4.1 Backend reviewed export: authorization, manifest, hashes, signatures and deterministic artifact integrity.
- [ ] P4.2 Frontend export workspace: explicit provenance, limitations, review state and download authorization.
- [ ] P4.3 Historical snapshots and originals: SQL authorization, signed access, revocation and cold reopening of exact bytes.
- [ ] P4.4 Full signed-browser export/reopen acceptance, including changed intake and failure cases.

## P5 — Selective SetDoc / Vaquill-inspired usability (not feature parity)
- [ ] P5.1 Research exact features and licenses against primary sources before adopting; document suitability and security boundaries.
- [ ] P5.2 Improve document navigation: synchronized outline, page jumps, citation-to-evidence focus and stable deep links.
- [ ] P5.3 Add safe reviewer ergonomics: side-by-side comparison, annotation affordances and structured evidence notes, with human-owned decisions.
- [ ] P5.4 Assess optional document assembly/templates only where they support bounded CaseProof corrections; exclude general-purpose editing and unverified AI claims.
- [ ] P5.5 Accessibility, performance and large-document resilience acceptance for every adopted feature.

## P6 — Pilot and release gates
- [ ] P6.1 Execute 3–5 authorized synthetic or consented NL/FR dossiers with seeded errors and two independent reviewers.
- [ ] P6.2 Record false positives, missed findings, time-to-review, uncertainty, usability and failure recovery.
- [ ] P6.3 Complete legal, security, privacy and retention reviews; validate no mandatory model and no unauthorized egress.
- [ ] P6.4 Publish deployment/rollback/runbook and signed evidence index; obtain required independent approvals.
- [ ] P6.5 Only then decide pilot release; no automatic production authorization from a merged PR.

## Required task record
For each task: **ID | owner (if assigned) | baseline SHA | state | scope | affected contracts | backend/frontend paths | tests | CI URL | browser evidence | risk | rollback | reviewer decision**.

## Definition of done
Code merged into intended branch; generated contracts consistent; applicable tests and CI green with skips explained; negative authorization and lifecycle tests passing; real signed-browser journey where required; exact final SHA and evidence links recorded; independent gates explicitly approved. Otherwise remain OPEN or BLOCKED.

## PR batching and CI efficiency policy
- Prefer **large, cohesive milestone PRs** over small PRs: batch P0+P1, P2+P3, P4+P5, and P6 where dependencies and current repository state permit. Do not reopen already accepted functionality merely to fit a batch.
- Complete related backend, frontend, generated contracts, tests, documentation and rollback notes together before pushing. Use local targeted checks first; consolidate fixes into a small number of commits and pushes.
- Run expensive full CI after the coherent change set is ready; avoid repeated pushes solely to trigger CI. Never suppress mandatory branch protection, security, contract, or signed-browser acceptance checks to save time.
- Keep each PR independently reviewable, revertible and bounded by one milestone outcome. Split only when security risk, dependency order or reviewability requires it.
- Merge only after final-head CI and applicable independent acceptance gates; update docs/STATUS.md with the final SHA and run links.
