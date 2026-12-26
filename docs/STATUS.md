# CaseProof — engineering state and dated evidence

## 23 December 2026 — Stacked pre-commercial scaling & readiness series (`PR #288`–`#293`, open for review)

The hashes in parentheses identify PR heads. See each PR for current CI after the rebase onto `05e236da`.

Six stacked PRs built sequentially from `main` (`5759e30c`, PR #287 merged) without autonomous merges, live `caseproof-dev`/production mutations, or paid AI calls:

| PR | Branch / Base | Scope | Verification snapshot (before rebase) |
|---|---|---|---|
| **#288** | `feat/pr288-multi-exhibit-intake` → `main` (`f6ef2ed3`) | 1–50 PDF exhibits, 300 pp/PDF, 1,000 dossier pp, 50 MiB/file, 500 MB combined, migration #80 | 41 passed, 1 skipped (`disposable`), 0 failed |
| **#289** | `feat/pr289-scalable-processing-ocr` → `#288` (`f53cb3fd`) | Batched visual processing, priority scheduler, immutable OCR cache (migration #81), quality gate & progress UI | 35 passed, 0 failed |
| **#290** | `feat/pr290-cross-exhibit-reconciliation` → `#289` (`05e236da`) | Chronological reconciliation across authorized exhibits (FR/NL/EN, JSON/MD/DOCX export, accessible UI) | 31 passed, 0 failed |
| **#291** | `feat/pr291-belgian-legal-corpus` → `#290` (`b840805a`) | Versioned offline Belgian legal corpus pipeline (Book 5, Book 8, Judicial Code, WER/CDE, Justel/ELI metadata, ADR 0043) | 29 passed, 0 failed |
| **#292** | `feat/pr292-semantic-reliability` → `#291` (`bdcdb612`) | Decision-1 rubric v6 (same 2 models), bilingual deterministic safeguards across 6 failure axes, frozen 48-case dual-layer benchmark | 29 passed, 0 failed |
| **#293** | `feat/pr293-staging-production-readiness` → `#292` (open) | Isolated `staging` profile & Compose overlay, zero-downtime key-overlap & Fernet rotation, expanded PG17/offline backup-restore drills, read-only branch-protection auditor, `SEC-01..16` preflight | Verified on PR #293 CI |

All 7 external/owner gates remain **OPEN** (`owner_branch_protection_verified`, `live_credential_rotation_completed`, `independent_security_assessment_signed`, `confidentiality_and_dpa_signed`, `live_staging_provider_restore_verified`, `subprocessor_register_signed`, `practitioner_pilot_validated`). `production_client_data_authorized` remains `false`.

## Server evidence reconciliation — 21 December 2026

New dossier snapshots carry advisory evidence_status on exhibit findings, before the server receipt and snapshot hash. The input is the bounded draft paragraph and nonempty lines of the cited physical page's derived text. Source/version, PDF page and half-open Unicode character offsets identify the passages within source_text_context. This does not search other pages or documents. Partial, unavailable or unreliable contexts require manual inspection.

Rechecks compute fresh results. Frozen reports and release downloads never rerun the rules. JSON, Markdown and annotated DOCX include the advisory when present. Human decisions stay bound to the reference and snapshot. Existing rights, review and release checks still apply. The browser uses local evidence reconciliation only for legacy findings without the field. Signing and omitted-reservation cues remain separate.

Tests exercise FastAPI with synthetic storage and visual inputs, signed release fixtures and Playwright against loopback FastAPI as well as controlled browser fixtures. No production or real-dossier acceptance is claimed.

## 19–21 December 2026 — Reconciled `main` merges (`PR #243`, `#265`–`#279`, baseline `7e091844`)

| PR(s) | Scope merged on `main` | Observed verification (synthetic/dev) | Remaining open gates |
|---|---|---|---|
| **#243** | Redesigned `frontend/` 3-pane workspace shell & legal editorial system | Frontend CI + Playwright green | Unassisted practitioner UX observation (`M5`) |
| **#265, #266** | Whole-pleading verification workflow; isolated OCR second read & quotation spacing | Backend + FR/NL signed journey green | Representative real-dossier recall |
| **#269** | Signed source-rights recording API, FR/NL/EN panel & `caseproof-dev` migration `20261220032500` | Backend/frontend CI + live dev migration verified | External security/privacy review (`SEC-04`/`SEC-10`) |
| **#270** | 100-case deterministic FR/NL accuracy benchmark (Wave 1 & 2 fixes: `56 → 100/100`) | 0 paid calls, full CI green | Independent lawyer-authored blind dossiers |
| **#272** | 180-page bilingual synthetic Belgian dossier validation (`22/22`, 12 OCR scanned pages) | Real `LocalPDFOCR`, full CI green | Real messy court-bundle stress (`P5-03`) |
| **#267, #271, #273–#276** | Opt-in Requesty EU Luna multipass + Decision-1 v5, Postgres private spend ledger (`20261220161500`), 100-claim blind regression fixture, 50-case neutral replay (`34/50` exact, `0` unflagged false clear) | Live synthetic FR/NL runs + signed DOCX release & cleanup verified; `corpus.json` marked `provenance_verified: false` | Requesty EU residency audit (`SEC-09`); **Pilot 1 stays AI OFF**; native consent pinned to 1 dev fixture |
| **#277, #278, #279** | Deterministic FR/NL invoice-payment & preliminary-expert guards, cross-passage reconciliation (56/56 backend/frontend parity), frozen server-side `evidence_status` in snapshots & exports (`7e091844`) | `35` CI passed, `1` skipped, `0` failed; 50-case replay `missed_warnings: 4 → 0`, `extra_warnings: 0` | Cited-page-only scope (no cross-exhibit search); pilot accuracy & `SEC-01..16` (`0/16` approved) |

Open non-feature release blockers as of `7e091844`: de-hardcoding `ldwmocpxwskvhoojndrd` (17 runtime/script files + 10 tests + 1 SQL proposal), clean natural-order migration replay ([ADR 0037](adr/0037-migration-history-reconciliation.md) / Issue #216), non-dev ASGI + isolated OCR worker + TLS packaging, five Belgian litigator interviews (`M5-01`), credential rotation (Issue #214), EUIPO/BOIP trademark (`OPS-01`), and `SEC-01..16` sign-off.

## 6 December 2026 - Local workspace: prior request wording

- The Word recheck now highlights explicit FR/NL request-like paragraphs
  from the previous draft whose exact wording is absent from the current
  draft, even if they have no citation. Reordered exact text remains
  matched. A differently worded request is not classified as withdrawn.
- The list uses the two authorized frozen Word originals. It adds no
  decision, transfer, legal conclusion, or new write permissions.

## 6 December 2026 - Local workspace: stronger factual exhibit checks

- The evidence search can now recover one sufficiently distinctive literal
  quote without a reference code. If an explicit code exists, search still
  requires that code. Look-alike text, multiple quoted phrases, and unreadable
  scans must not be presented as found proof.
- On the same named object and exact identifier, narrow FR/NL rules flag
  materially different milestones: sent for signature versus signed,
  dispatched versus delivered, or invoice sent versus paid. The original
  on-demand preview rechecks the same cue from the preserved bytes. A warning
  points to the gap in that one passage, not a finding about the whole case.
- Claims that do not match these specific patterns remain unassessed. No
  legal rule applicability, human decision, or export status is inferred.

## 6 December 2026 - Local workspace: assertion and source together

- Opening an exhibit lead now keeps the questioned assertion, the selected
  excerpt, and the exact original PDF page together in the official review
  workspace. The comparison stacks on narrow screens. It does not record a
  decision or give the exhibit binding legal authority.
- Every page render still requires exact snapshot and private original
  readback. The Chrome fixture suite passed 19 cases including desktop
  and mobile comparison, stale snapshots and wrong PDF digests.

## 6 December 2026 - Local integration: isolated signed Storage harness

- An opt-in probe for the existing disposable CLI fresh-profile runner
  uses the profile's own loopback API and synthetic GoTrue identities.
  It exercises signed original upload/hash readback, denied outsider access
  and post-revocation denial. It logs no credentials or provider responses.
- The runner still requires its isolated CI context and stops only the
  temporary unlinked profile. The new probe was tested with substituted
  transport; the genuine Supabase container run was not performed. This
  does not verify exhibit replacement, claim persistence or signed export.

## 6 December 2026 - Local integration: blind-holdout scoring

- An offline [FR/NL scoring procedure](WHOLE_PLEADING_HOLDOUT.md) ties the
  original packet to a frozen output roster, prior blind baseline, and
  separately adjudicated labels. It reports missed issues, wrong evidence,
  overclaims, abstentions, false alerts and timing separately by language.
- This is a measurement tool, not a result. No labels, pilot metrics,
  independently verified reviewer identities, or signed acceptance exist.

## 6 December 2026 - Local integration: decision persistence rehearsal

- The unmounted claim-review composition evaluates current evidence before
  accepting a retry, separates the human disposition from the attestation,
  and requires the adapter to write the decision and audit transactionally.
- Cold SQLite coverage demonstrates rollback, unchanged retries, and history
  isolation after modeled replacement. A candidate trace retains the exact
  exhibit locator without rationale or actor identity. No installed route,
  migration, genuine signed-user acceptance, or signed export has changed.

## 6 December 2026 - Local integration: candidate claim-evidence statement

- Offline-only rehearsal for one reviewer/request, confirmation, Word version,
  and exact exhibit passage. No route, migration, key configuration or human
  decision write. The issuer authority, atomic persistence and signed export
  are still open. See [ADR 0040](adr/0040-version-bound-claim-review.md).
- Prior exact local head b91d320: locked WSL Python suite 3,176 passed,
  18 skipped; browser review and claim coverage 38 passed on fixtures.
  Neither run is cloud CI or genuine signed-user acceptance.

## 6 December 2026 - Local integration: exact paragraph inspection and blind review packet

- The reviewer can reopen one complete bounded paragraph from the authorized
  original Word file. The API checks the frozen receipt, original bytes and
  current scope. Changes during the read discard the preview. Inspection
  is not a recorded lawyer decision, a Word rendering or filing approval.
- The protected genuine-account harness includes inspection, stale
  confirmation and revocation tests. It was not run live in this local
  round. Durable whole-claim review and its export remain open.
- An eight-dossier FR/NL blind packet generator prepares DOCX, exhibit PDF
  (including image-only scans), prior drafts and fictional authority captures.
  Opaque IDs and a digest manifest tie the blank form to the evidence;
  no independent reviewer has supplied labels or acceptance results.
- Recheck can compare exact main-body paragraph wording in the two authorized
  originals, including uncited text. Unmatched text may be a reformulation;
  the comparison neither infers omission nor transfers review.

## 6 December 2026 - Local integration: coherent offline legal editions

- New dossier checks abstain when an act's corpus declares multiple editions
  and no edition was selected. A selected edition never falls back to an
  article from another version or language; FR/NL reviewer copy explains
  the difference. Existing signed snapshots and standalone offline replay
  keep their original interpretation.
- This is a local integration increment, not a release or a claim that the
  article governed the facts. See [ADR 0043](adr/0043-coherent-offline-corpus-editions.md).
  Semantic support, omissions, independently reviewed signed acceptance,
  and the practitioner pilot are not closed by this change.

## 6 December 2026 - Local integration: exact quotation versus conclusion

- New FR/NL advisory leads compare one uniquely matched full quotation with
  the explicitly linked next-paragraph conclusion. The reviewer sees the exact
  passages for a possible omitted condition or permission turned into an
  obligation. Different predicates, unpinned versions and ambiguous wording
  abstain; no lead can mark support or filing readiness.
- [ADR 0044](adr/0044-direct-quotation-inference-leads.md) records the bounded
  rule and its limits. Independent review and the pilot remain open.

## 6 December 2026 - Pleading assertions, source links and explicit gaps

- The signed, read-only pleading coverage screen prioritizes additional FR/NL
  factual and legal wording cues, including uncited receipt and signature
  assertions. These are candidates, not an exhaustive claim inventory.
- Cited passages get a separate review queue. Direct links require exact
  reference offsets and matching text in the preserved draft. Legal links
  point to the existing pinned corpus version; mapped exhibits can open
  the authorized, digest-checked original PDF page. Weakly tracked
  references, unmapped pages, and omitted links remain visible.
- Existing signed report and source grants remain the authority. This
  work does not record signed claim decisions, assess semantic support,
  add a corpus resolver or change filing status. The merged #263 rehearsal
  did not close genuine signed review acceptance. No deployment, client
  data or external model calls are part of this change.

## 5 December 2026 - Combined review, recheck and export candidate (CP-09 to CP-11)

Newly computed frozen reports keep the number of paragraphs encountered in
scanned Word regions, independently of reference hits or candidate extraction.
The workspace, recheck comparison and release preview use that same read-only
scope; new Markdown and Word exports repeat the limitation upfront. Older
reports without the count remain readable and released bytes are not rebuilt.
Counts do not identify deleted assertions, carry prior review, or record a
paragraph decision. Durable paragraph attestation and currentness under a
reviewed transaction remain separate acceptance work within this track.

## 5 December 2026 - Exhibit changes between frozen report versions

The existing correction comparison identifies exhibits added, absent, or
changed between the two preserved reports, even when no reference points to
that exhibit. Matching uses the stable document identity, never the filename.
A different version is visible even when the file digest stayed the same.
Missing or ambiguous source manifests produce "could not be compared".

This is a read-only comparison. It does not activate a replacement exhibit,
establish which report is current, or record or carry forward a claim decision.

## 5 December 2026 - Roadmap candidate: identifier-anchored exhibit passages

The current dossier can request local, identifier-based exhibit passage leads
for an exact Word claim candidate. Search compares structured reference codes
rather than dates or amounts alone. It uses bounded, authorized PDF text and
binds each result to the original digest, source version, physical page and
exact derived text offsets. The reviewer can open the same preserved PDF page.
Each matched exhibit gets one result before repeat passages can use remaining
slots; each page action identifies its source filename. The order is not a
ranking of evidential strength.
Sources whose text is unavailable or outside processing limits leave an
incomplete search, never an assertion that evidence does not exist.

The read is rejected when exhibit versions are replaced, even with unchanged
Word, and authorization and source identity are rechecked before return.
This is advisory only. Durable claim-level human decisions, atomic exhibit
dependency guards on new writes, wider retrieval and blinded evaluation are
not delivered by this slice. No provider, client data, migration, or deployment.

## 5 December 2026 - Separate factual assertions and legal conclusions

The current signed-dossier coverage read now returns independent Word
subspans for a bounded French/Dutch notice-to-immediate-termination inference.
The factual reference hint stays separate from the legal one. An explicitly
cited pinned source with a recognized prior-notice condition can produce a
review lead; the exact text digest must match the frozen source. No source
search, factual proof check or general legal support assessment is implied.
The coverage panel can also mark an exact substring of a returned passage
for this browser session; it does not persist, export, or authorize a decision.

## 5 December 2026 - Integrated Word review and offline overstatement lead

The local integration combines the legal-verifier fixes, neutral quotation
labels, selected-paragraph advice and detached-original export verification.
A bounded offline rule now compares a complete matched quotation about a
judge's exceptional discretion on the burden of proof with an explicitly
linked inference in the next main-body paragraph. If the inference makes
that change automatic, the review shows both anchored passages as a possible
overstatement while the literal quote match remains intact. Negated,
qualified or unlinked statements do not trigger this adjacent rule.
Claim support remains unassessed; absence of a lead is not clearance.

The focused fixtures use fictional French and Dutch Word documents. They
exercise the parser, pinned article comparison and review contract. Separate
Edge tests verify that both passages and the unassessed label are displayed.
This is not general argument verification or a real model recall measurement.

## 5 December 2026 - Explicit next-paragraph model advice (isolated candidate)

The current signed dossier review can preview one complete next extracted
main-body paragraph beside the pinned article. The reviewer must explicitly
send that exact paragraph. The request accepts a selection ID, not text, and
the host must grant the derived scope rather than reuse a citation-only
release. Case, draft snapshot, original DOCX digest, text offsets, selected
text, and pinned corpus identity bind the selection. Changed source versions
block dispatch; preview alone sends nothing to a provider. Neither the signed
report nor the legal review ledger is modified by this advisory.

In 24 synthetic FR/NL Word fixtures, all 24 previews showed the intended
paragraph. 21 reached the mock verifier with the exact selected claim alone
(including seven planted wrong conclusions); three stopped at the existing
missing-source check. This measures input delivery, not model accuracy.
Public/default composition remains model-off. No live model or client data.

## 5 December 2026 - Export scope and detached Word verification (local candidate)

Coverage in the offline HTML, Markdown and annotated DOCX exports now explains
that citation checks do not assess whether a source supports an argument and do
not establish recall of every material claim. New offline packs record the
HTML reading-view version in the checkpointed payload; the current verifier
still reopens older packs without rewriting the preserved HTML.

For a separate original Word file, use
`python -m scripts.verify_offline_legal_pack review.zip --expected-sha256 <trusted-checkpoint> --original-docx original.docx`.
This compares file bytes to the recorded snapshot binding. It does not certify
authorship, applicability or whether the argument is correct. Without the
original file, the CLI reports its integrity as not checked; no original DOCX
is added to the pack.

Local validation: 156 tests passed; three historical-verifier tests skipped
because their specific commits are unavailable. Ruff and mypy passed. A pack
generated by the previous checkout reopened and matched its detached DOCX.
No model calls, cloud acceptance or deployment.

## 4 December 2026 - Missing-source handling and legal advisory boundary audit

The fresh-v1 [replay](LEGAL_REVIEW_BENCHMARK.md) matched 12/12 after the
evidence policy fix, with an unchanged model rubric. The original, untuned
fresh score remains 9/12. Hardened the frozen-input and advisory boundaries
against malformed or incomplete responses and tested provider downtime,
unavailable evidence and genuine disagreement separately. 368 selected
Windows-compatible backend tests, 145 web unit tests, 12 browser tests, build
and affected lint passed. No push, staging or deployment.

## 4 December 2026 - Fresh bilingual verifier benchmark (local feature branch)

The unchanged v4 verifier on 12 newly frozen synthetic excerpts matched
[9/12 exactly](LEGAL_REVIEW_BENCHMARK.md): all six planted warnings and all
three faithful controls. The three missing-context cases were routed to
manual review with a generic explanation, not the expected precise diagnosis.
No false clearance or false warning was returned in this run. 24 EU provider
calls, no retries or client files; 60 focused tests and Ruff passed. This is
not practitioner or whole-dossier acceptance. No push or deployment.

## 4 December 2026 - Verifier v4 source selection (local feature branch)

At `ce0268e2`, the evidence question now explicitly includes confirmation
of faithful paraphrases and rejects unrelated transactions. The guard still
requires both source selections to agree. The fixed synthetic challenge
[matched 12/12](LEGAL_REVIEW_BENCHMARK.md) on one live run (prior v3: 10/12);
three missing sources still abstained locally. 18 EU provider calls, no
retries or client files. 352 selected Windows-compatible regressions and
affected Ruff passed. Not an independent or repeated accuracy measurement.
No push or deployment.

## 4 December 2026 - Verifier v3 calibration (local feature branch)

At `bc373ae7`, Decision-1 now distinguishes normative scope from the scope of
factual evidence and targets the source paragraph containing the decisive
exception, condition or evidence limit. The existing disagreement guard is
unchanged. [The live rerun](LEGAL_REVIEW_BENCHMARK.md) matched 10/12 on the
same authored fixtures, up from 9/12. All three original misses recovered;
two different cases now abstain rather than returning an ungrounded result.
18 existing EU model requests, no retries or client files. Locked Ubuntu WSL:
361 selected regressions passed; focused Windows: 58 tests and Ruff passed.
No push or deployment; the reused challenge is not independent validation.

## 4 December 2026 - Bilingual benchmark rerun (local feature branch)

Two distinct measurements on the application code at `da0cb1d7`:

- [Live selected-reference challenge](LEGAL_REVIEW_BENCHMARK.md): 9/12 exact
  matches (earlier pre-hardening run 7/12), 18 EU provider calls, no private
  text. Four of six adverse cases received anchored warnings; two were sent to
  manual review. Three faithful controls produced no warnings and all three
  incomplete-source cases abstained locally.
- [Offline Word review ranking](PLEADING_TRIAGE_BENCHMARK.md): eight synthetic
  DOCX, 56 labelled paragraphs, register frozen at `df1a4d2b`. At three slots
  per dossier, priority order found 12/16 seeded gaps versus 8/16 in document
  order. Four lower-ranked gaps remain visible in the full queue. The result
  is not independent practitioner validation or a measurement of time saved.

Locked Ubuntu WSL run: 356 selected regressions passed, including the nine
resource-limited parser tests that require Linux. Ruff and the benchmark
script's mypy check passed. No push, staging or deployment.

## 4 December 2026 - Wording cues for pleading review (local feature branch)

The coverage panel prioritizes passages without an inline reference when
their FR/NL wording signals a possible legal conclusion or a factual dispute.
Within each tier, passages with no nearby reference come first. Unflagged
passages remain in the queue. An allowlisted cue is not a finding about truth,
materiality, applicable law or source support; detection quality has not been
measured on practitioner documents. No model calls, writes to review decisions,
push or deployment. Local Windows: 238 focused pytest tests, 145 Vitest tests,
10 synthetic Edge regressions, affected lint and compiled build passed.

## 4 December 2026 - Nearby citation context (local feature branch)

The pleading coverage panel lists passages without a close reference first.
For a passage without its own detected marker, the scanner can show the
immediately previous or next citation-bearing passage in the same derived Word
paragraph. It never jumps across an omitted passage, paragraph or DOCX part,
and it shows both candidates instead of silently choosing one. The browser
checks scope, adjacency, offsets and region identity before rendering context.
This is navigation to draft text only, not a finding of support, applicability
or even a validated citation. No model or decision writes. Local Windows:
237 focused pytest tests, 145 Vitest tests, eight synthetic Edge regressions,
affected lint and compiled build passed. No push, staging or cloud CI.

## 4 December 2026 - Pleading coverage triage (local feature branch)

The official review screen can now run the existing read-only claim-candidate
endpoint on demand for the exact current DOCX snapshot. The FR/NL/EN panel
shows derived passages with no article or exhibit marker detected in that
passage, counts omitted segments and unscanned parts, and rejects stale or
mismatched responses. A marker is not a verified citation; a missing marker
is not an unsupported claim and could be covered by nearby context. The
conservative segmentation version is v3 (numbered list prefixes stay with
their passage). No models or report/decision writes are required.

Local Windows evidence: 235 focused Python tests, 145 Vitest tests, six Edge
regressions, compiled build, changed-file lint and a compiled-browser run
against the real synthetic loopback demo and DOCX. No push, staging or cloud
CI. Recall and claim materiality are unmeasured; neighboring-context mapping,
missing evidence search and full semantic coverage remain open.

## 4 December 2026 - Optional legal review, local feature branch only

On `caseproof-legal-verification`, explicit gaps in the pinned legal extract
abstain locally before either provider can receive text. Immediately before
each remaining call the development dossier route rechecks the signed active
bundle, any enforced processing rights and the separate destination release.
A changed bundle blocks the next call or discards the response if a call
already started. These point-in-time checks cannot recall sent data.
The author-labelled challenge uses 18 simulated requests for 12 fixtures;
three abstentions require no provider and score no draft anchor. This is not a
new live accuracy result. Local Windows: 217 focused regressions, Ruff and diff
check pass. No cloud CI or staging rollout on this branch change.

**Open:** The existing signed data-rights ledger does not authorize an external
model processor. Before client activation, review a tenant-scoped destination
grant and atomic stage reservation under real database privileges. Keep the
advisor off by default. Whole-document extraction, independent coverage and
missed-evidence recovery remain separate product work; this advisor checks a
selected legal reference and never issues a filing decision.

## 24–25 November 2026 — Pre-filing truth-audit Waves 1–3 merged (`main` `44824863`); M5 & SEC gates remain OPEN

**Strategy & UI lock:** [Product Strategy (24 Nov 2026)](PRODUCT_STRATEGY_2026-11-24.md) and [ADR 0038](adr/0038-pre-filing-truth-layer-and-competitive-strategy.md) align CaseProof as **Step 3 — Independent Pre-Filing Truth Audit** downstream of drafting/bundling and upstream of court filing, with `frontend/` (React + strict TypeScript + `pdfjs-dist`, FR/NL/EN) locked as the sole official UI and 0% LLM in the Pilot Core verdict path.

**Merged PR chain on `main`:**
- [PR #231](https://github.com/haytamAroui/caseproof/pull/231) (`24df4e0e`, incorporating [PR #232](https://github.com/haytamAroui/caseproof/pull/232)): Belgian interactive demo, 2026 legal UX design system & FR/NL/EN localization, 4-state epistemic triage strip, fail-closed report banners, progressive unconfirmed inventory support (`BE-01`), targeted FR/NL lexical status-cue flag (`BE-02`), read-side canonical JSON SHA-256 verification restored, and factual verification preserved after correction.
- [PR #233](https://github.com/haytamAroui/caseproof/pull/233) (`a079976e`): HMAC receipt signing key separation from Supabase admin key + zero-downtime key rotation (`BE-06` / P1-7), structured per-file corrupt/locked intake diagnostics (`BE-05`), Belgian FR/NL `Decimal` currency & `DD/MM/YYYY` date normalization with strict fail-closed abstention (`BE-08` / P5-02), Word round-trip `carried` vs `superseded` parity (`BE-04`), real PostgreSQL 17 integrity check wired into `m1-m2-integrated-disposable-ci.yml` (`CI-01`), unlocated factual claim warnings (`DEMO-01`), and `FE-01`..`FE-07` cockpit UX polish.
- [PR #234](https://github.com/haytamAroui/caseproof/pull/234) (`44824863`, incorporating [PR #235](https://github.com/haytamAroui/caseproof/pull/235)): Omitted-reservation cue contract (`ReservationCueFlagView`) with negative controls (sentence-outside-quote reservation, clause-boundary splits, repeated-quote abstention), complete loopback FastAPI 5-trap FR/NL partner demo (`scripts/run_prefiling_partner_demo.py`) serving the compiled `frontend/dist` under `/workspace/` with canonical 4-source intake, full cockpit `/v2/` routes, sorted reports catalog, coverage denominators, frozen-report support-chip clarity, and real `annotated_docx()` export, plus the synthetic 5-dossier FR/NL M5 benchmark harness (`scripts/run_m5_fr_nl_benchmark.py`).
- [PR #237](https://github.com/haytamAroui/caseproof/pull/237) (`4f2ab321`) & [PR #238](https://github.com/haytamAroui/caseproof/pull/238) (`f420cb93`): Synced Nov 24 deployed `caseproof-dev` SQL (`20261124030604`, `20261124030659`) byte-for-byte into `supabase/migrations/` (`74 → 76` local files, `78` dev applied rows), wired real PostgreSQL 17 conditions & `'omission'` SQL behavioral tests into CI (`8 passed, 0 skipped`), and corrected stale applied proposal headers.
- [PR #239](https://github.com/haytamAroui/caseproof/pull/239) (`68c4c40e`): Implemented **Final Filing PDF ↔ Verified DOCX Parity Check** (`application/litigation/filing_pdf_parity.py`, `infrastructure/parsers/filing_pdf_parity_adapter.py`, `POST /v2/.../dossier/releases/filing-pdf-parity` on API + partner demo, and localized FR/NL/EN `ExportsScreen` panel) — **19/19 automatic `main` workflows `success`**, 0 failures.
- [PR #240](https://github.com/haytamAroui/caseproof/pull/240) (`41655b3b`): Added automated `SEC-07` canary log-sanitization suite (`tests/test_sec07_log_sanitization.py`), `SEC-11` adversarial DOCX/ZIP-bomb + active-PDF suite (`tests/test_sec11_adversarial_file_security.py`), [SEC-01 Threat Model](security/THREAT_MODEL_2026-11-25.md), [SEC-13 Incident Response Runbook](security/INCIDENT_RESPONSE_RUNBOOK_2026-11-25.md), [Owner & External Gates Checklist](security/OWNER_EXTERNAL_GATES_CHECKLIST_2026-11-25.md), and `M5-01` scorecard Q8 — **19/19 automatic `main` workflows `success`**, 0 failures.

**Verified CI on `main` `44824863`:** All automatic post-merge workflows succeeded (**19 workflow runs `success`, 1 expected conditional `skipped`, 0 failures**; 23 jobs passed, 4 conditionally skipped). Real compiled-UI end-to-end verification (Playwright against live `run_prefiling_partner_demo.py` serving `frontend/dist`) completed sign-in → 4-source inventory confirmation → explicit check → 3/3 human decisions → correction preview/commit/recheck → sorted reports reopening → real `annotated_docx()` export containing corrected text and annotations, with 0 unexpected 4xx/5xx responses.

**Live `caseproof-dev` (`ldwmocpxwskvhoojndrd`, Postgres `17.11.0.003`, `eu-central-1`) read-only MCP audit (24–25 Nov 2026):**
- **78 applied migrations** (`SELECT count(*) FROM supabase_migrations.schema_migrations`), including `20261124030604` (`caseproof_signed_matter_conditions`) and `20261124030659` (`caseproof_signed_review_omission_disposition` / `BE-07`). [PR #237](https://github.com/haytamAroui/caseproof/pull/237) (merged into `main` as `4f2ab321`; 20/20 automatic post-merge `main` workflows `success`, 1 expected skip, 0 failures) records both deployed SQL files byte-for-byte into `supabase/migrations/` (`74 → 76` local files) and reconciles the disposable PostgreSQL 17 replay, historical-upgrade, fresh Supabase CLI profile, and lineage manifests. Lineage records **58/59** matching-version receipts as `EXACT_SOURCE`; **1 pre-existing historical migration** remains textually distinct between `caseproof-dev` and the repository (`caseproof_dev_migration_lineage_20261124.json`), so full historical byte-equivalence across all 78 rows is not claimed.
- Read-only catalog checks confirmed `'omission'` is live in `caseproof._rights_legacy_live_review` (`owner=postgres`, `SECURITY DEFINER`, `search_path=""`, ACL `{postgres=X/postgres}`), `caseproof.matter_condition_specs` has forced RLS (`rls_enabled=true`, `rls_forced=true`, 1 policy), and (applied via Dashboard SQL Editor on 25 Nov 2026, verified read-only) `public.caseproof_retention(text, uuid)` now deletes `caseproof.matter_condition_specs` (`fn_def_sha256=414f9c955ecfaa042f94c797f72a151896b2720c0a9bf2f6f088846e60bdde6f`, `owner=postgres`, `SECURITY DEFINER`, `search_path=""`, ACL `{postgres=X/postgres,service_role=X/postgres}`; `supabase_migrations.schema_migrations` remains `78`). Disposable PostgreSQL CI behavioral execution of `scripts/verify_conditions_disposable.py` and `'omission'` RPC calls merged in [PR #238](https://github.com/haytamAroui/caseproof/pull/238) (`f420cb93`, `8 passed, 0 skipped`).
- `get_advisors` returned **0 `ERROR`**, **24 `WARN` instances across 2 security categories** (including 2 new `authenticated_security_definer_function_executable` warnings for `caseproof_append_conditions` / `caseproof_read_conditions`, plus `auth_leaked_password_protection` disabled on dev), **35 `INFO` instances in 1 security category** (`rls_enabled_no_policy` on default-deny private tables), plus 3 performance advisory categories. Independent security review remains open; privileged MCP catalog checks are **not** genuine signed-user live-RLS acceptance.

**GitHub repository protection observation (25 Nov 2026):** Direct force-push to `main` was empirically rejected by GitHub ruleset `GH013` (force-push blocked, PR required, 2/2 required status checks). Owner review of [issue #5](https://github.com/haytamAroui/caseproof/issues/5) remains tracked.

**Companion evidence snapshots added:**
- [M5 Synthetic 5-Dossier Benchmark Baseline (25 Nov 2026)](m5/M5_SYNTHETIC_BENCHMARK_BASELINE_2026-11-25.md)
- [SEC-01..16 Evidence & Field-Level Data-Flow Inventory (25 Nov 2026)](security/SEC_01_16_EVIDENCE_INVENTORY_2026-11-25.md)

**Explicitly NOT closed (release & client-data BLOCKED):**
- `M5-01` / `M5-02`: 5 disconfirming Belgian partner interviews, 2 workflow observations, and 3–5 representative practitioner FR/NL dossier evaluations remain **OPEN** ([partner scorecard](m5/PARTNER_DEMO_AND_INTERVIEW_SCORECARD.md)).
- `SEC-01`–`SEC-16`: No real client document upload is authorized until all 16 controls receive independent security, privacy/DPA, and Belgian professional-secrecy sign-off for the chosen target topology.
- `OPS-01`: EUIPO/BOIP trademark clearance before public branding remains **OPEN**.
- `BE-09`: Optional Level-2 LLM Scout remains **DEFERRED** until after M5 commercial demand is validated.

---

## 5 November 2026 — Signed page worker deployment and tracker reconciliation

The signed page-worker SQL was applied to `caseproof-dev` as `20261105104752`. The recorded SQL matches the repository file `supabase/migrations/20261031112127_signed_page_worker.sql`. Catalog checks confirmed RLS on all three worker tables, no direct anonymous or authenticated table grants, and authenticated execution of the scoped RPC. Supabase Advisor flagged the authenticated security-definer function. Independent security review and live signed worker acceptance remain open. See the [Supabase migration history](https://supabase.com/dashboard/project/ldwmocpxwskvhoojndrd/database/migrations) and [master TODO](CASEPROOF_AGENT_MASTER_TODO.md#5-november-2026--engineering-reconciliation).

[PR #190](https://github.com/haytamAroui/caseproof/pull/190) was closed as superseded. Its bounded table-cell correction and test coverage landed through [PR #191](https://github.com/haytamAroui/caseproof/pull/191).

## 5 November 2026 — Phase A/B signed document-wide DOCX engineering acceptance

[PR #191](https://github.com/haytamAroui/caseproof/pull/191) adds
a structured paragraph/table/textbox editor plus *native Microsoft Word*
DOCX authoring/import (not a browser-hosted full Word clone). The exact
document-wide authorization was deployed to **caseproof-dev only** under
Supabase migration `20261105081249`, with RLS enabled, no direct
anon/authenticated table reads or writes, actor-bound review/reservation,
separate fresh `draft:edit` status, and trusted readback activation.
The dev-only fixture cleanup function was amended to admit the new
document-edit audit actions only with matching run ownership/receipts and
the existing empty-Storage guard. Both changes have source records in
`docs/security/`, outside production's automatic migrations.

**Live signed engineering result PASSED:** [run 42008220354](https://github.com/haytamAroui/caseproof/actions/runs/42008220354)
verified document-wide review, lost-acknowledgment reconciliation, signed
activation, mandatory fresh recheck, historical original integrity,
`draft:edit` revocation, and zero residual fixture cleanup.
See [Phase A/B acceptance matrix](pilot/PHASE_AB_DOCX_EDITOR_ACCEPTANCE_MATRIX.md).

**Not pilot-approved:** Independent Security and actual Microsoft Word /
LibreOffice compatibility are **PENDING — Pilot Partner**. The earlier
local LibreOffice smoke used a synthetic sample only. Full Word-style
editing *inside* CaseProof's browser remains unimplemented. No production
SQL migration has been approved or applied. A green exact-HEAD CI remains
required for merge; CI is not a lawyer's final document approval.

## 4 November 2026 — PR #191 optional DOCX editor integration in review

[Draft PR #191](https://github.com/haytamAroui/caseproof/pull/191)
(stacked on [PR #190](https://github.com/haytamAroui/caseproof/pull/190))
adds source-hash-bound OOXML paragraph/table/textbox plain-text editing,
native `w:ins`/`w:del` revision creation and textual accept/reject,
an offline candidate CLI, a local Microsoft Word candidate handoff,
plus a signed **current-version** FastAPI/React editor to inspect blocks,
stage replacements, preview derivative hashes and download strictly bounded
uncommitted DOCX bytes. Signed browser fixture checks were added; final-head
results remain to be confirmed. New editor work does **not** use or weaken
the reference-scoped F5 reservation authority.

**ADDITIONAL CODE (not deployed):** `apps/api/docx_editor_api.py`
now provides signed document-wide review/commit/status routes using an
explicit `draft:edit` permission in the
[uninstalled SQL proposal](security/DOCX_EDITOR_DOCUMENT_SCOPE_SQL_PROPOSAL.sql),
audited actor-scoped reservation, trusted Storage readback and a distinct
freshly authorized activation RPC. The React UI has review rationale,
durable request ID reconciliation and required recheck navigation.
[Disposable PostgreSQL suite](../scripts/verify_document_editor_disposable.py)
now includes audit rollback and permission-revocation cases; **final-head
CI is not yet verified**, and no approval or live SQL installation occurred.

**NOT complete/NOT merged:** real signed full-document activation, independent
SQL/RLS and Office compatibility approval, loss-aware full-document Word editing
parity, a pixel-faithful embedded OOXML renderer, desktop Word/LibreOffice
round-trip acceptance, generated editor TS/AJV contracts, manual accessibility
and pilot authorization. A local candidate is not an activated/rechecked
CaseProof draft until signed review/activation and fresh verification pass. See
[ADR 0033](adr/0033-optional-word-editor-and-review-boundaries.md).

## 4 November 2026 — PR #185 merged; PR #186 housekeeping and outstanding pilot gates

[PR #185](https://github.com/haytamAroui/caseproof/pull/185) was **squash merged** to `main` as `b162a5f7a08975949a32671cbea774b7f0a7bb09`. Last tested PR head `3c6058a054ffd5172413cba5b90eb9af4bb44586` has **19 succeeded, 4 intentionally skipped, 0 failed** workflow conclusions. [Final signed F6](https://github.com/haytamAroui/caseproof/actions/runs/41829162860), [P6 host/restore/dependency/corpus](https://github.com/haytamAroui/caseproof/actions/runs/41829163280), [frontend](https://github.com/haytamAroui/caseproof/actions/runs/41829163384) and [kernel](https://github.com/haytamAroui/caseproof/actions/runs/41829163374) all succeeded on that head. The combined F6 genuinely exercises F3/F4/F5 paths; their separately skipped jobs are not claimed as passes.

[PR #186](https://github.com/haytamAroui/caseproof/pull/186) reconciles [master TODO](CASEPROOF_AGENT_MASTER_TODO.md) and [task evidence](pilot/P5_P6_ACCEPTANCE_MATRIX.md), and removes the historical branch-only P6 CI guard so future PRs targeting main receive the synthetic P6 checks. This is **housekeeping and repeatable CI**, not a second implementation of P5/P6 or a security/privacy sign-off.

**Pilot NOT approved:** Real Microsoft Word, independent 15-RPC security/role/audit review, disposition of 11 moderate dev dependency advisories (0 production findings on the sampled lockfile), deployment-specific egress/retention and actual Supabase restore, manual AT/WCAG, rights-cleared independent corpus, actual practitioner outcomes and accountable owner approvals remain OPEN. T77 exact-head signed engineering acceptance alone is PASSED. See the evidence ledger for precise requirements. Unchecked external tasks remain unchecked.


## 4 November 2026 — P5/P6 engineering acceptance extended; pilot gate still blocked

[PR #185](https://github.com/haytamAroui/caseproof/pull/185) extends the readable DOCX appendix, snapshot-bound drift reasons and signed reviewer flow with **real LibreOffice Writer 24.2.7.2 synthetic DOCX/PDF/ODT round-trip**, an **isolated PostgreSQL 17 backup/restore with erasure-replay check**, an installed npm supply-chain audit, visible truthful signed-development egress disclosure, and automated NL/FR/EN keyboard/axe/reflow/reduced-motion/forced-color coverage. [Dated evidence matrix](pilot/P5_P6_ACCEPTANCE_MATRIX.md) links the CI receipts and scope. The npm audit classified 11 moderate advisories in **development-only** dependencies, 0 in the production tree; independent advisory remediation/approval remains open. Actual read-only dev SQL catalog/privileged function/grant inspection is in [P6 security triage](pilot/P6_SECURITY_DEPENDENCY_PRIVACY_TRIAGE_2026-11-04.md). Whole-deployment capture, provider/contract and actual Supabase restore are not proven.

**Pilot not approved.** Desktop Microsoft Word host checks, actual assistive-technology testing, independent security sign-off, rights-cleared representative client corpus with two reviewers' adjudication, practitioner utility and owner privacy/retention approval remain **OPEN**. Synthetic CI and previous signed-journey successes do not satisfy real-data authorization. The agent must not merge or mark T61/T70/T73–T79 complete on the basis of code only.

## 2 November 2026 — F2 workflow v3.1 retrofit engineering checks passed

Branch `feat/f2-v31-evidence-inspection` implements canonical page-space display, reference return navigation, OCR/representation uncertainty explanations, explicit authorized source reopening, and cancellation/deadline fences for late renderer results. A mapped finding without a physical PDF target is rejected by the existing viewer boundary. [Audit and evidence](m3/F2_V3_1_AUDIT.md) preserves prior renderer/signed receipts and separates new exact-head acceptance. No new API fields, engine, grants, database, provider or deployment. Executable head `bbec587a553e505afcd2e2cfd8c860dfde1274b1` passed all 18 workflows, including [protected F2 signed acceptance 41442263479](https://github.com/haytamAroui/caseproof/actions/runs/41442263479) with real text/scan source switching, distinct page labels, unchanged findings, revocation and zero-residual cleanup. Frontend: 68 unit and 21 production-build browser tests passed. PR #173 remains subject to owner/independent review; independent release gates remain open. Receipt-only follow-up changes no executable behavior; check its final cloud status before merge.

## 2 November 2026 — F1 workflow v3.1 retrofit engineering checks passed

Branch `feat/f1-v31-session-recovery` closes confirmed F1 gaps from S0/S11–S13: cancelled-read late-status/body fencing, validated memory-only read-navigation recovery after fresh sign-in, and processing/access disclosure. Adds section 23 to the authoritative frontend blueprint, correcting the guide's dangling pointer. Existing contracts, auth/provider/grants and stored data are unchanged. [Audit and evidence](m3/F1_V3_1_AUDIT.md) distinguishes prior genuine signed acceptance from new exact-head checks. Executable head `ffe83b45d42948be9de47b7f89958c31317cfd03` passed 17 ordinary workflows and protected genuine signed-browser [run 41437514935](https://github.com/haytamAroui/caseproof/actions/runs/41437514935), including explicit expiry/relogin/history reopening and independent zero-residual teardown. Frontend: 61 unit and 17 production-build browser tests passed. PR #172 remains subject to owner/independent review and production approval. Receipt-only follow-up changes no executable behavior; check its final cloud status before merge.

## 2 November 2026 — F2 merged; F3 intake engineering exits passed

F2 [PR #166](https://github.com/haytamAroui/caseproof/pull/166) was owner-authorized and squash merged as `c673b0652c5ea5d10c90d1778413d5eea95e4ce6`. Its final head `73d25556ba8932823af4a8fd9990d8473a3ca2ab` passed all 18 checks, including a real-worker regression for browser device pixel ratios below one. This is PR-head evidence; independent security/manual visual/accessibility and production approval remain separate.

F3 [PR #167](https://github.com/haytamAroui/caseproof/pull/167), branch `feat/f3-complete-intake`, implements signed browser matter creation, four-original preflight/reservation/preservation, fresh hash readback and cold retry, inventory/source/page confirmation and explicit check navigation. Local locked suite: 1,943 passed, four separate live gates skipped; 40 frontend tests and static/type/build/UI checks passed. A protected genuine signed-browser journey passed on `5a73070`, including exact-original lost-ack recovery, process restart, confirmation reopening, denial/revocation and zero-residual cleanup. Final code `35cf089` passed all 19 checks, including the protected genuine run [41390550091](https://github.com/haytamAroui/caseproof/actions/runs/41390550091); 16 production-build browser tests passed. Detailed code/receipt status is tracked in [F3 acceptance](m3/F3_INTAKE_ACCEPTANCE.md); this paragraph does not close PR review or production gates.

The installed intake limit is one DOCX, one UTF-8 text inventory and two PDFs, 5 MiB each/12 MB total/64 pages per PDF. No migration, RLS/grant change, new provider or production deployment. F4–F6 and independent representative/security/privacy/manual accessibility acceptance remain open. The 31 October snapshot below is historical.

## Historical baseline — 31 October 2026

**Source of truth:** [ROADMAP M0–M6](ROADMAP.md) and [ADR 0019 vision](adr/0019-evidence-engine-and-first-market.md); one focused product: independent **post-assembly Belgian Stuk/Pièce exhibit verification** through a web-first, four-dimension reviewer. Research comparisons are hypotheses, not an exclusive market claim. Word, authority research, German, local installer and publicly hosted MCP are not v1 prerequisites.

**Historical verified `main` (31 October):** [PR #154](https://github.com/haytamAroui/caseproof/pull/154) squash merged to [`d3374b8f78599b33bff7ce098a746b70af29b094`](https://github.com/haytamAroui/caseproof/commit/d3374b8f78599b33bff7ce098a746b70af29b094). Its 21 post-merge job conclusions were **17 success, 4 intentionally skipped live jobs and 0 failures**. The real-process 200-page PostgreSQL recovery, crash/resume, OCR/visual checks and read-only hosted MCP contract passed as **synthetic/disposable CI**, not as actual production hosting or live OAuth acceptance. PRs #146/#147 (representation gate), #149 (P3 translation/inventory/DOCX coverage), #150 (frozen canonical report) and #151–153 (worker/MCP architecture) are also **merged**; older 'feature-branch candidate' sections below are dated historical log entries.

**Implementation versus gates:** M1/M2 have major signed synthetic/backend evidence; the full real-world corpus and approved client OCR boundary remain open. M3 still lacks user-created matter intake, complete original page/crop browser viewer and applied correction. M4 has bounded JSON/Markdown/DOCX appendix primitives, but not independently accepted corrected DOCX, complete source-link reopens and end-to-end browser release. M5 lawyer interviews, controlled representative validation and priced demand are not proven. SEC-01–16, professional-secrecy approval, deployed OAuth/real consent, restore/retention and independent security review remain separate gates.

**Next development:** complete one authenticated **web M1→M4 journey** with a real-format synthetic NL/FR dossier and negative security/restart/retry cases; run practitioner interviews and deployment confidentiality/egress assessment in parallel. No new isolated verifier authority or Word-first pivot. Previous dated sections document historical heads only.

---

## PostgreSQL two-process recovery + hosted OAuth MCP candidate — 31 October 2026

Feature branch `feat/postgres-process-recovery-hosted-mcp-oauth` builds the missing real-PostgreSQL
200-page worker crash/resume scenario under the actual signed page-job SQL
function (disposable PostgreSQL, synthetic actor role), with lease fencing,
200 verified HMAC artifact readbacks, checkpoint/audit counts, revocation
denial and fresh OS process takeover. Unlike the earlier SQLite recovery
proof, this does not mirror PostgreSQL behavior in a mock.

An independent, optional, stateless MCP JSON-RPC HTTP host and OAuth protected
resource discovery boundary are added, with pinned project Auth /user
verification, resource audience and scope checks, exact read-only canonical
tool projection, host-only per-call content release and no review/approval
writes. This is **an engineering/CI candidate** pending final-head checks.
It does **not** provide a deployed OAuth issuer/client or approved, persistent
firm consent registry, and is NOT a production-validated hosted service.
Read [acceptance and outstanding release gates](m3/POSTGRES_HOSTED_MCP_OAUTH_ACCEPTANCE.md).
Existing web-first lawyer workflow remains the product priority.

## PR #150 — canonical report and processing hardening candidate, 31 October 2026

Implementation: frozen-snapshot MCP dispatch; shared application report projection;
caller/matter/brief/snapshot/destination/expiry-bound host release checked before
return; exact export digests; byte-parity HTTP regressions; isolated fresh PDF
inspection and no reparse on frozen reads; actual signed-upload archive preflight;
privacy-safe OpenTelemetry tool spans/durations with real in-memory SDK capture.
Markdown evidence is inert JSON code-block data; DOCX derivatives refuse external
relationships, macros/active objects and active fields without editing originals.

Local locked suite after these changes: **1,730 passed, 4 skipped**; Ruff, affected
strict mypy and architecture checks passed. Required executable OCR/browser and
PostgreSQL/live workflows remain authoritative for this candidate's exact head.
Cloud readiness is not asserted here. See
[acceptance matrix](m3/CANONICAL_PROCESSING_ACCEPTANCE.md).

Page processing: bounded coordinator and isolated parser composition, immutable
input manifests, per-page checkpoints, persistent deadline, cancellation/revocation
guards, finite local retry and artifact-persistence ports. A 200-page text-bundle
benchmark and separate-process disposable PostgreSQL restart proof are wired to
CI. This does **not** expand the signed dossier's four-page visual budget, install
a live page worker, prove 200-page OCR, or close P1 production acceptance. Hosted
MCP/OAuth remains deferred; no production or live schema change is introduced.

## Representation fidelity v2 — 31 October 2026

PR #142 merged v1 at `53354f0`: optional comparison contract and fixture foundation.
The current `feat/complete-representation-gate` candidate adds signed dossier
integration, bounded region/crop provenance, conservative normalization, immutable
snapshot readback, human inspection UI, executable corpus measurement and signed
acceptance. See [v2 acceptance](m3/REPRESENTATION_GATE_ACCEPTANCE.md).
No calibrated legal-corpus artifact ships; agreement stays unassessed. Cloud executable OCR, browser and signed development receipts are available on
PR #146. Final-head reruns and review status determine acceptance. Dev migrations
`20261030235107` and `20261030235456` are installed; production is unchanged.
No M3 closure, customer-data authorization or production deployment is claimed.
## 30 October 2026 — product vision and current evidence

[ADR 0019](adr/0019-evidence-engine-and-first-market.md), [roadmap](ROADMAP.md) and [workflow](PRODUCT_WORKFLOW.md) now separate the reusable engine ambition from Belgian litigation as the first market. Expansion is conditional on customer pull, technical reuse, measured benefit and commercial commitment with explicit owner approval. This documentation update adds no product features, UI, migration, client-data permission or release.

PR #140 signed-workflow baseline (before representation gate PR #142): PR #140, merge `5ab54710c21d797bd41295754e7a95e4331c0449`; tested head `82330f205084ffa7204540c2cd0bfe6131793d09`, all 15 workflows green. [Dossier](https://github.com/haytamAroui/caseproof/actions/runs/41105503131), [benchmark](https://github.com/haytamAroui/caseproof/actions/runs/41105503677), [CLI](https://github.com/haytamAroui/caseproof/actions/runs/41105503385), [retention](https://github.com/haytamAroui/caseproof/actions/runs/41105503401). Benchmark discovery: 2,627.645 ms, 89,060 KiB API peak RSS, synthetic reference detection 60 TP / 0 FP / 0 FN. Dossier normal/edge counts: 8/9 detected, 3/3 identity-page checked, 5/6 unresolved; fully checked remains false. These are scoped development observations, not legal accuracy, browser acceptance, confidential-client approval or commercial proof. Earlier dated baselines below remain historical.

Next work: validate practitioner pain and total effort; close supported verification/coverage and output gaps for the existing task. Web implementation remains a separately scoped task; no UI work is initiated by this update.
## Representation fidelity candidate — 30 October 2026

Feature branch `feat/representation-conflict`: paired clean/redlined/scan fixture
factory, conservative pixel midline candidate detector, source-bound regional
comparison and unresolved literal-check gate. See [ADR 0020](adr/0020-representation-conflict-gate.md).
Live adapter/persistence/UI wiring remains open; no M3 completion or detector
accuracy claim. Exact CI evidence belongs to the feature PR.

<!-- PR #140 verification receipt; measured code head, not production authorization. -->
## PR #140 OCR hardening verification (30 October 2026)

Code head `d4e0a4d061f2caaebc36ecfa30342c5c6b6a4738` passed signed benchmark,
CLI and retention acceptance. Benchmark run [41104740806](https://github.com/haytamAroui/caseproof/actions/runs/41104740806)
measured 3,248.863 ms discovery and 88,928 KiB API peak RSS, with 60/0/0
reference-detection TP/FP/FN on the synthetic intended-150-page draft.
This is extraction evidence, not legal support accuracy or general corpus recall.
[Raw benchmark artifact](https://github.com/haytamAroui/caseproof/actions/runs/41104740806/artifacts/13001455392)
contains the tested SHA, run ID and input hashes.
[Signed CLI run](https://github.com/haytamAroui/caseproof/actions/runs/41104740765)
verified separate dimensions, saved review, restart, downloaded report and cleanup;
[report artifact](https://github.com/haytamAroui/caseproof/actions/runs/41104740765/artifacts/12999997734).
[Signed retention run](https://github.com/haytamAroui/caseproof/actions/runs/41104740935)
proved immediate access denial, Storage/DB purge, retry and minimal receipt, followed
by zero-residual verification. Full final-head workflow status is recorded in PR #140.

OCR Docker mode uses no networking, the workspace owner's UID/GID, dropped
capabilities, a read-only root, CPU/memory/process/file limits and forced container
cleanup after timeout. A missing sandbox fails closed. The Docker launcher itself
must not inherit the OCR binary address-space limit. Real scan CI includes hostile
PDF metadata/URI data; the separate required network probe proves HTTP denial.
No client-data or production approval follows from these synthetic tests.
Independent security/privacy review and verified backup restore/erasure replay remain open.

# CaseProof — current product scope and status pointer (28 October 2026)

**Active product direction:** [ADR 0018](adr/0018-pre-submission-verification-freeze.md), [ROADMAP M0–M6](ROADMAP.md) and [web workflow](PRODUCT_WORKFLOW.md): pre-submission factual exhibit verification, web-first, Word/MCP optional. The dated reports below are **historical engineering receipts**, not a current Word-mandatory, finance-first or broader litigation product instruction. Follow the roadmap for live-vs-open gate distinctions.

**Historical 28 October narrow proof (superseded by the current receipt above):** [PR #119](https://github.com/haytamAroui/caseproof/pull/119) and [signed synthetic TXT live receipt](m2/LIVE_SIGNED_CORRECTION_RECHECK_2026-10-28.md) establish a particular authenticated TXT source/brief/review/correction/recheck/restart scenario. **Open:** verified full PDF/DOCX/scanned corpus and OCR cropping, reference/page split, web reviewer, released actual DOCX/report, confidentiality review, pilot and paid demand. No claim that other historical M1/M2 status below is current; dates and exact receipts decide what was actually tested.


**30 October 2026 retention engineering update (PR #136):** Two-phase matter
retention is installed on `caseproof-dev` only, with signed creator deletion,
owner/crop/original/review/export denial, 30-day grace, legal-hold checks,
Storage-first purge and minimal pseudonymous erasure receipt. Initial signed
OCR/review/restart/deletion acceptance and teardown passed in
[run 41085730618](https://github.com/haytamAroui/caseproof/actions/runs/41085730618).
Real concurrent Storage-upload denial passed in
[run 41086260235](https://github.com/haytamAroui/caseproof/actions/runs/41086260235).
Canonical deployed migrations: `20261030155817` and `20261030160341`.
See [retention design](security/RETENTION_DESIGN.md) and [backup limitations](../SECURITY.md).
This does not approve confidential client data, full worker egress, legal
accuracy, a production restore procedure or a commercial launch.


**30 October 2026 connected dossier update (PR #138):** The signed backend/API
journey passed on synthetic DOCX + inventory + text PDF + image-only scan:
8 detected, 3 identity/page checks, 5 unresolved, 8 unprocessed DOCX parts; original
hash readbacks, OCR crop, persisted decision, scoped JSON/Markdown/annotated DOCX,
identical cold-restart reopening, stale-review rejection, ungranted/revoked denial
and finally teardown. The separate live unreadable-DOCX negative also passed.
See [exact acceptance evidence and limitations](journey/ACCEPTANCE_RECEIPT.md)
and [eight-task integration audit](journey/IMPLEMENTATION_AUDIT.md).
This proves the stated synthetic backend journey, not full M1–M5 completion,
confidential-client readiness, arbitrary reference recall or commercial demand.

---

## Historical dated status log (retained; superseded for product direction)

### Current product direction — M1 backend-first, M2 may be developed in parallel — 2026-10-26

> **27 October 2026 live M1 update:** Supabase `caseproof-dev` has applied the exact default-private M1 migration `20261027160745`; read-only policy/role/privilege inspection verified deployment. **M1-B is still OPEN**: zero Auth users, matters and grants, absent dedicated least-privilege app DB login, no signed-user actual-db acceptance or independent security signoff. **27 October 2026 later live update:** All 11 private M2 tables and the 2 restricted M1 security-invoker read views are now **installed in `caseproof-dev`** via Supabase MCP (`20261027195417`, `20261027195451`). Verified RLS/private privileges. **M1-B and M2-B are still open** for positive live signed-user matter access, real private Storage bytes and full persisted live correction/recheck, not SQL installation. [Current receipt](m1/M1_M2_LIVE_DEV_MIGRATION_RECEIPT_2026-10-27.md). [Earlier M1 receipt](m1/LIVE_DEV_PRIVATE_MIGRATION_RECEIPT_2026-10-27.md). Earlier dated PR and Supabase snapshots below are historical.

**Principal source:** [Belgian litigation roadmap](ROADMAP.md) and [complete user workflow](PRODUCT_WORKFLOW.md). [ADR 0016](adr/0016-belgian-litigation-product-pivot.md) supersedes *finance-first product sequencing* only; sector-neutral Kernel, constitution, ADR-0011 architecture and finance compatibility remain unchanged. The snapshots below record historical engineering state; their finance-first action recommendations are no longer the active product order.

**Current M1 delivery status:** [M1 Backend Exit Contract](m1/BACKEND_EXIT_CONTRACT.md) defines **M1-A contract freeze**, **M1-B integrated headless backend**, and **M1-C release approval**. M1-A/M1-B are OPEN; frontend and manual lawyer walkthrough are **not M1 backend prerequisites**. After M1-A action/matter semantics are frozen, M2 may begin on contract-tested fake data while hardening/storage/auth in M1-B proceeds. [PR #62](https://github.com/haytamAroui/caseproof/pull/62) merged; [PR #63](https://github.com/haytamAroui/caseproof/pull/63) remains open and CI-verified as an engineering candidate, not a production deployment.

**Historical M1 PR #62 scope (now merged):** [implementation/gate matrix](m1/IMPLEMENTATION.md) and [hexagonal task audit](m1/HEXAGONAL_AUDIT.md). Authenticated *read-side* composition, deterministic preserved-source preview, bounded DOCX/text and PDF page warning labels, immutable versioned Stuk/Pièce mapping proposals and adversarial tests. This does not install matter-write grants, real Storage, customer upload, parser OCR, exhibit review persistence or public API. Keep M1 flagged IN PROGRESS until genuine signed Auth→DB, private custody/recovery and reviewer confirmation succeed. Do not mark M1 complete merely because synthetic CI passes.

**M0 single-PR work:** PIV-00 owner/contract and code-status matrix ([BASELINE](m0/BASELINE.md)), unresolved public claims ([CLAIMS REGISTER](m0/CLAIMS_REGISTER.md)), and PIV-01 synthetic NL/FR/EN/mixed fixtures, validator/tests and pre-registered [BENCHMARK PROTOCOL](m0/BENCHMARK_PROTOCOL.md). No actual human/competitor benchmark, independently adjudicated gold, OCR scan evaluation, or Belgian legal opinion. Acceptance remains conditional on PR-head CI, scope review and evaluation-label adjudication.

**Not implemented:** a production litigation web/Word journey, Stuk/Pièce register, authenticated matter authorization with restricted same-org scope, real confidential Storage, DOCX/OCR/filing integrations, release authority or linked legal bundles. These are PIV-02 onward. Open PR #57 remains an unmerged extraction candidate until separately reviewed; do not credit its changes to current main.

---

# CaseProof / ExceptionDesk — verified engineering status

## 2026-10-23 — Persisted exact text evidence increment

PR #51 is merged at `9dabe59a4ddeea2f9aaed9b4d83c32af67683099`; its
verified feature head passed 881 unit tests, eight real disposable Vault
integration tests, type/lint/architecture and migration checks in
[CI 39938192806](https://github.com/haytamAroui/caseproof/actions/runs/39938192806).

[TEXT-INT-001](tasks/TEXT-INT-001.md) adds internal read composition for the
existing persisted graph plus actual Vault bytes. Its first identity UTF-8
representation reuses original bytes, preserves exact code-point offsets and
separates citation/fidelity from support/approval. A separate-process PostgreSQL
fixture demonstrates recovery and negative cases; new-head CI evidence must
be recorded on its PR. No live migration, new authoritative facts table,
production identity, parser/OCR/LLM pipeline or human decision is introduced.

## 2026-10-23 — Vault integration increment (feature branch)

Base `main` is `901c51d08dfac577d56799889701416e9139940d`, including PRs
#45/#46/#50; its architecture, disposable PostgreSQL and canonical migration
checks were verified successful. PR #49 supplies private filesystem bytes;
PR #50 supplies the disposable DB-API VaultLedger driver. Neither is a live
Supabase Storage deployment. Older snapshots below predate those merges.

[VAULT-INT-001](tasks/VAULT-INT-001.md) adds a real psycopg + filesystem +
coordinator integration command to required PostgreSQL CI. It exercises
fresh-process recovery, retry/concurrency, lost acknowledgments, tampering,
audited availability loss, rollback and scoped denial. New-head CI evidence
must be recorded on its PR before this increment is called verified.
Synthetic actors and postgres-owner fixtures do not establish genuine Auth,
runtime RLS or production read authorization. No live grants, migrations,
storage buckets, HTTP routes or approved decisions are introduced.

**Last verified:** 2026-10-22 UTC against `main` commit `66db73667cc4932995e0376d7f1b7c9279c70041`, merged PR #35. **Not a live release certificate.** Recheck GitHub before acting; this file can become stale.

**Product direction:** ExceptionDesk finance-first supplier invoice ↔ purchase-order exception resolution; CaseProof factual dispute dossiers only after finance validation. Repository name stays `caseproof`. AZComply remains independent.

## Implemented and tested

| Slice | Status and supporting evidence | Not proven / not wired |
|---|---|---|
| Stage 0 / finance reference | Modular Python kernel, initial `Decimal` total-amount discrepancy comparator, CI. | Full VAT, line-item, amendments or customer-facing finance pipeline. |
| Stage 1 KRN-101–109 | In-memory immutable source/representation versions, typed anchors, fidelity vs semantic support, findings, scoped source/issue coverage, promotion gates, provenance, API v2 proposal and adversarial tests. | Persisted complete graph, genuine authenticated approval. |
| S2-001/002/002A | Application access boundary, seven-table canonical `caseproof` migration in dedicated development Supabase project, PostgreSQL 17 disposable RLS/CAS/rollback tests. | Production role and user-issued session-to-live-DB proof. |
| S2-003/005/006 | Remote Supabase `/user` Auth verifier, read-only case adapter, manual signed-user test harness. | Real A/B accounts and completed signed-Auth test run; application wiring. |
| S2-004 / PR #28 | Internal **disposable-only** atomic observation + audit + receipt proof with concurrent and failure tests. | Production transaction service, human decision/approval route. |
| S2-007 / PR #29 | Synthetic two-tenant RLS and revocation fixture; protected manual genuine-Auth workflow. | Real signed-user test, live least-privilege DB session binding and revocation tests. |
| S2-008 / PRs #30–33 | Durable graph design; **disposable** SQL source/representation/anchor graph, typed locator codec and read-only PostgreSQL JSONB reconstruction. | Installed graph migration, full finding/assessment/coverage persistence, object-backed source authenticity. |
| S2-009 / PRs #34–35 | **Internal** put-once/read-back Vault protocol + recovery; **disposable** PostgreSQL pending-intent, case revision, audited availability and idempotent replay proof. | Real private Storage bucket, verified object bytes, real VaultLedger driver, availability-head publication. |

**CI snapshot:** main `66db736` had successful `Kernel boundary` run [39746350280](https://github.com/haytamAroui/caseproof/actions/runs/39746350280) and migration integrity run [39746350518](https://github.com/haytamAroui/caseproof/actions/runs/39746350518). The PR #35 test branch passed 778 Python tests + PostgreSQL 17 fixture in [39745880251](https://github.com/haytamAroui/caseproof/actions/runs/39745880251). **Fixtures and unit doubles are not proof of cloud authorization or customer readiness.**

## Architecture contract consolidation (stacked proposal, NOT merged)

[ADR 0011](adr/0011-architecture-freeze-and-first-finance-slice.md) freezes the original six-responsibility architecture and shifts execution to parallel secure-foundation and synthetic-only finance product tracks. [Architecture baseline](../contracts/architecture_baseline_v1.json) and [Action catalog](../contracts/action_catalog.v1.json) are checked by tests: API ↔ KRN-102 ↔ persistence exact locator round trip (canonical `sheet_range`, PDF decimal strings, text normalization, sheet table ID), all uninstalled v2 approval actions blocked, no new permission grants or enabled routes. This feature PR is **stacked on unmerged PR #36**; no statement here implies it is live on main or deployed.

## Real blockers — must remain open until verified

**SEC-01: owner-controlled merge protection.** Repeated main CI succeeds; architecture negative-control PR #4 failed explicitly on `forbidden import domains.finance.reconciliation` in [run 39555343328](https://github.com/haytamAroui/caseproof/actions/runs/39555343328). GitHub rulesets query returned an empty list on 2026-10-22 and branch protection read returned 403 to the connector. **Neither proves main is protected.** Owner must enable/prove branch protection, mandatory status checks and review. [Issue #5](https://github.com/haytamAroui/caseproof/issues/5) stays open until verified. Never merge sabotage PR #4.

**[SEC-02: real signed Auth and secure DB runtime](https://github.com/haytamAroui/caseproof/issues/37).** Create two separate confirmed **development** Auth accounts, configure approved protected GitHub environment, run S2-007 manual workflow, then implement/test true verified bearer-to-least-privilege tenant DB authorization, session revocation and pool cleanup. Signed Auth→synthetic SQL claims in the fixture is **not** true live database identity propagation.

**[STORAGE-01: actual immutable private bytes](https://github.com/haytamAroui/caseproof/issues/38).** No private bucket/real object bridge, scanning/quarantine, row-level object access, signed URL threat tests, persistent object availability recovery, or verified external Storage transaction boundary.

**[DATA-01: durable kernel and authorized decisions](https://github.com/haytamAroui/caseproof/issues/39).** S2-008 proposal schema remains under `db/proposals/`. No installed representation/anchor/assessment/coverage/head migrations; no server-bound `/v2` approval route, authenticated human-attestation policy, or fully persisted case resolution.

**OPS-01: crash recovery and [MVP-01 end-to-end product](https://github.com/haytamAroui/caseproof/issues/40).** S2-010 leased durable workers/recovery unimplemented. The current `apps/api/main.py` is a development-only `/v1/claims` in-memory app trusting caller-provided `X-Tenant-Id`. `apps/web` does not exist. No real invoice/PO upload, extraction, issue inbox, review or export customer journey.

## Next work — prioritize an actual usable outcome

1. **Resolve SEC-01** with owner-approved merge enforcement; don't silently relax constitution C13/C25.
2. **Connect trusted Auth and data layer:** SEC-02 real signed-user integration + least-privilege app DB session, scoped positive and negative test evidence.
3. **Implement real private Vault:** STORAGE-01 private bucket adapter, proper intent/availability migration/ledger, verified byte read-back and automatic quarantine/reconciliation (no direct public URL).
4. **Finish the narrow persisted evidence/decision graph**, not another full suite of unrelated prototypes. Retain exact source/version/anchor/coverage/revision and audit semantics.
5. **One complete deterministic finance vertical slice:** signed-in user uploads invoice + PO, inspects exact cited source, sees discrepancy, records permitted human resolution and downloads evidence-linked report.
6. Validate customer time saved; only then implement optional agent orchestration, ERP/Peppol integrations and dispute expansion.

**Do not invent** real accounts, Storage buckets, approval status, CI checks, revenue or deployment. Update this file after each substantive change; mark human approval/production states separately.

## EI-001 — integrated extraction candidate runtime (feature branch)

Branch `feat/evidence-intelligence-v1`, based on main `6e8290faa638f3d1159add37e52a3558a870a7ba`. Adds Requesty-only HTTP integration, bounded discovery/extraction/repair strategies, independent entity boundaries, item-level quote and signal checks, rejected-candidate/conflict ledger, Kernel finding/link/coverage projection and disposable PostgreSQL checkpoints/events. [ADR 0012](adr/0012-evidence-intelligence-candidate-runtime.md) and [task/persistence review](tasks/EI-001.md) delimit scope. No Kernel changes, production migration, provider SDK, live model request, customer documents, approval route or deployment. Finance-first product remains; construction is an experimental second vocabulary only.

Local locked pytest (988 tests), Ruff, strict extraction mypy, architecture check, compilation and offline demo pass. Real PostgreSQL recovery tests are wired into CI, not locally executed; the final suite count and cloud results will be recorded on the combined PR. Live provider quality/cost baseline **not measured**. Production Auth/Vault authorization, rich parsers, reviewer UI/decisions, durable accepted evidence graph and independently verifiable dossier remain open gates.

## EI-002 — source-preserving document intake (stacked feature PR)

Branch `feat/document-intake-extraction`, based on PR #53 HEAD `26b2946e2775045eed5372b9c05a72372d2ddf85` (still open, not silently merged). Implements bounded Linux PDF/XML/MIME parsers, page/path/part mappings, checkpointed normalization and explicit failures, internal authorization+Vault composition, native XML scalar citations and deterministic UBL comparison. The shared extraction runtime is reused without Kernel changes. [ADR 0013](adr/0013-document-normalization-and-evaluation.md), [review/test specification](tasks/EI-002.md).

Four repository-owned synthetic files and an evaluator distinguish scripted safety checks from opt-in live Requesty measurement. Requesty credentials/model are **not configured here**; no live model accuracy or cost is claimed. No production route, canonical migration, mailbox, customer upload, OCR service or deployment. The MIME extension affects the internal/disposable Vault reference only. Production identity, malware scanning/isolation, review/decision and dossier gates remain open. Final local/CI evidence belongs to the combined PR.

## EI-003 — synthetic reviewer workflow and draft export (stacked feature PR)

Branch `feat/reviewer-resolution-pack`, based on open PR #54 HEAD `7cff7a211a72b348103b86e76c372c4283146d1a`; prerequisites remain unmerged. Adds frozen review recommendations, append-only correction/history, disposable atomic revision/audit/receipt repository, loopback-only synthetic workbench and bounded integrity-verifiable draft export. [ADR 0014](adr/0014-review-recommendations-and-draft-pack.md) and [data/access/test review](tasks/EI-003.md) preserve disabled approval authority. Kernel, canonical migration, installed grants and public production routes remain unchanged.

Default UI persistence is explicitly session memory; real PostgreSQL replay/restart/CAS/revocation/rollback and browser flows are wired into CI. Local browser installation was unavailable; cloud runner's installed Chrome will run the browser checks. Refero subscription is inactive; design extends the existing prototype using bundled craft guidance. No real human attestation, production Auth/DB/Vault or legal/payment approval is claimed. All verification outcomes are recorded on the PR after actual execution.

## EI-004 — internal leased extraction execution (stacked feature PR)

Branch `feat/durable-extraction-worker`, based on open #55 HEAD `8ebcd60fd342ae09b9276520b2bafce47c62cee6`. Adds immutable source-referenced job plans, internal authenticated scheduling, disposable PostgreSQL database-time leases/heartbeats/attempts/events, transaction-bound checkpoint fencing, bounded retry/cancellation and source-to-review worker composition. [ADR 0015](adr/0015-leased-document-jobs.md), [data/test review](tasks/EI-004.md). Received replies replay under the original run; unresolved dispatches never retry automatically. Execution completion cannot approve evidence or legal/payment decisions.

SQL remains disposable, routes unmounted, sources synthetic and inference scripted in tests. No provider/routing/dependency changes, live Requesty call, Kernel change, production migration, role grant or worker deployment. This is a recovery reference; real service identity/delegation, least-privilege Auth/DB, production Storage, accepted evidence/decision graph, external-effects outbox and customer outcome gates remain open. CI verification results will be recorded on the combined PR.


**M0 language correction in PR #62:** NL / FR / EN are the equal product-language targets for UI, search/workflow and supported output; M0 v1 fixtures remain historical, while M0 v2 adds English and trilingual examples. This does not establish production translations, retrieval quality or approved benchmark results.


## Word synthetic spike (development branch)

The Word development branch has progressed beyond its original read-only spike; the current synthetic search, citation, download and authentication candidates are described below. It has not been tested in a Word host and does not close M3 or the M1/M2 live integration gates. See `apps/word_addin/README.md`.


## M2 bounded source preview candidate

An opt-in internal check-store adapter can derive PDF/DOCX previews from verified original bytes using the existing bounded parser and evidence indexer. The default remains unchanged; DOCX physical pages remain unverified and parser warnings retain partial coverage. This is disposable engineering only, not signed-user/live database, OCR, Word, or M1/M2 release acceptance. No customer data or production routes are authorized.


## M3 private lexical search candidate

An unmounted search adapter reads only a version-pinned M2 private-matter bundle, checks signed identity and both draft-check and evidence-read grants, returns bounded literal matches with representation and source identifiers, and revalidates access and snapshot before return. Partial or missing source coverage is disclosed. It is connected to the synthetic Word development pane, not to a production route or live-authenticated matter. Search tests use synthetic identities.


## M3 synthetic Word citation development

The development task pane and localhost-only synthetic API support selecting a unique body passage, searching a synthetic matter, viewing a bounded text excerpt and inserting a uniquely mapped exhibit citation. The synthetic client rechecks source search and document body/selection before insertion, and blocks retries following an unknown outcome. Automated tests use a mocked Word host; no real Office host, save/reopen, coauthoring, tracked changes, actual signed session, private source viewer or authorized live edit has been verified. Body-text comparison is not atomic compare-and-swap. M3 remains open and confidential documents must not be used.


## Word authentication adaptation candidate

The PR adds a Vaquill-derived Office dialog/PKCE adapter, public-key-only Supabase SDK composition with in-memory storage, an opt-in development sign-in form, and a bounded DOCX slice reader. It has mock Office tests and a real SDK PKCE URL test, not a real Word host or real Supabase login. The API remains unmounted and live citation editing is disabled; see `apps/word_addin/README.md`.


## M1–M3 loopback composition candidate

A loopback-only injected development app combines versioned factual checking, matter-scoped evidence search, and guarded original-byte download. Original reads require evidence permission, source inclusion, matching SHA-256 and a second authorization/snapshot check; responses are attachments and no-store. Disposable PostgreSQL acceptance uses synthetic identity and an owner fixture; it does not prove least-privilege live RLS, private Supabase Storage, real session revocation, Word-host behavior or customer readiness. The API is not mounted in `main.py`.

## Genuine signed Auth to disposable RLS receipt

[Manual run 40531773053](https://github.com/haytamAroui/caseproof/actions/runs/40531773053) passed on main commit `866158a51c780dad88a63d48769282f96addfc8a`: three real Supabase dev identities were signed in and tested against a least-privilege disposable PostgreSQL RLS fixture; the job reported cleanup of all ephemeral identities. On 2026-10-27, at the owner's explicit direction, migration `20261027160745_caseproof_m1_dev_atomic_private_grants` was applied to the empty `caseproof-dev` project. Read-only inspection confirmed the M1 grant table, RLS enabled, and replacement of legacy case/document policies. Independent human security review has not been verified. The M2 brief tables are absent. This does not test real signed users against the live database, live Storage, the PR branch's M2 composition, or an Office host.

### PR #147 corrective follow-up (31 October 2026; feature branch)

Removed word-overlap exemptions: regional comparisons without geometry still gate
all references on their page. Added serialized comparison-presence, coverage and
not-assessed/conflict/unreliable fields, plus explicit engine/rules versions.
Regression coverage includes unrelated regional conflicts and clean common-word
regions with unknown coverage. Full web rendering, geometry-based scoping and live
adapter/crop acceptance remain open. Cloud CI must pass on the new head before
merge; prior-head green results do not verify this correction.

## Product planning refinement — 31 October 2026 (PR #141)

The [detailed direction update](PRODUCT_DEFINITION_2026-10-31.md) is a proposed acceptance plan, not delivered software. PR #146 (`bcd52ff`) and #147 (`ff154a1`) were open at review with passing independent CI; integration is not proven. Preserve #146 regional anchors while assessing #147 normalization/coverage/versioning fixes; no merge or supersession is claimed. Local packaging, new exports, qualified signatures and German remain conditional work. No confidential-client authorization or paid validation follows from documentation.


## PR #148 read-only MCP contract correction — 31 October 2026

The optional [MCP contract ADR 0021](adr/0021-readonly-mcp-adapter-contract.md)
reserves representation ADR 0020 and remains a proposal. Two read-only tools share
headless HTTP discovery/export functions. Host identity stays outside model inputs;
unknown/write arguments are rejected before access. Content release defaults denied
until the host separately approves the exact matter/destination for each call.
Detached listing copies prevent consumers from mutating the dispatch schemas.
No MCP server, remote-model egress, installer, live acceptance or client-data approval
is delivered. Local and cloud verification evidence belongs to the current PR head.
### #146/#147 combined branch review — 31 October 2026

#146 now includes #147's explicit serialized coverage and rules version while
retaining validated raw-offset regional selection. Unlocated comparisons remain
page gates, including no-quotation references. Source/text binding is checked
before offsets can exempt a disjoint region. Shared ligature/soft-hyphen folding
retains original codepoint ranges. This is a branch integration, not a main merge
or customer release. The existing signout cancellation regression is retained.
Current-head cloud/live receipts must supersede historical run references.


## Executable verification contract/report candidate — 31 October 2026

Feature `feat/verification-contract-report` implements the signed dossier gaps in
P3-01..04, structured/hidden DOCX omission accounting, translation/OCR coexistence,
identity abstention and consistent frozen web/JSON/Markdown/DOCX output. See
[matrix](m3/VERIFICATION_CONTRACT_ACCEPTANCE.md). No migration, confidential input,
new provider, local installer, Word host or legal/practitioner approval. Exact tests
and cloud/live receipts belong to the PR; no complete M3/M4 release claim.

## 1 November 2026 — dossier correction and recheck candidate (PR #159)

The canonical dossier service now includes source/snapshot-bound DOCX correction
preview, two-phase reserve/upload/fresh-readback/activate commit, idempotent retry
and canonical recheck of the active new draft. The SQL implementation remains a
**reviewed-installation proposal**, not a live deployment. Pending revisions leave
the current manifest/signature unchanged; activation switches the manifest and
invalidates dependent confirmation/review snapshots without changing originals.

The dedicated disposable PostgreSQL workflow passed on candidate `58eb209`,
including concurrent activation, competing children, audit rollback, fresh report
persistence and revoked access. Subsequent hardening binds reservations to the
exact parent snapshot and reference; use the PR's current commit CI as authority.
Local full-suite evidence before that hardening: 1,880 passed, four skipped.

The protected dossier workflow has opt-in correction/replay/recheck/cold-restart
acceptance with pre-upload cleanup registration. It remains unexecuted against
shared staging because the proposed schema has not been independently reviewed
and installed. No migration was applied and no client data was processed. Formal
M1/M2 acceptance, representative accuracy and independent security/legal approval
remain open. See `docs/m1/DRAFT_REVISION_PERSISTENCE_DESIGN.md` and PR #159.

### Development installation update

At the owner's explicit request, connected Supabase MCP applied the exact draft
revision SQL as `20261031234906` to `caseproof-dev`. Post-install grants, RLS and
search_path were inspected; no revision data was created. This supersedes the
uninstalled-schema status above. See `docs/m1/LIVE_DRAFT_REVISION_INSTALLATION.md`.
Genuine signed correction/recheck acceptance remains pending.

## 1 November — merged M0–M2 baseline and closure follow-up

PR #159 merged as `05576ba`. Protected live run 41258188700 passed the genuine-user
correction/recheck, cold restart, revocation and zero-residual cleanup gates on code
`9c587f4`; failed-fixture recovery 41258188830 passed. Installed revision/cleanup
migrations and those receipts supersede earlier pending-install/run entries.
See `docs/m0/M0_M2_CLOSURE_STATUS_2026-11-01.md` for remaining actual evidence gates.
The follow-up detects English Exhibit labels as explicitly unsupported review
items and adds a completeness validator for genuine independent submissions.
Neither change fabricates outside assessments or grants confidential-client use.

## 1 November — PR #161 deployment evidence and model-note controls

Branch `docs/deployment-retention-model-authority` adds ADR 0025, four explicit
mode evidence/retention records, a completeness CLI, separate immutable model notes
and synthetic namespace capture CI. Model annotations cannot supply canonical
finding or human-decision fields; no provider, persistence or production route is
introduced. Hashes, references, verdicts and timing are treated as potentially
sensitive. Backup expiry/restore/re-deletion and legal holds require evidence.

Local locked suite: 1,899 passed, four live gates skipped; added profile regression
also passes. Cloud capture [41279255356](https://github.com/haytamAroui/caseproof/actions/runs/41279255356)
passed actual bitmap OCR, missing-input failure/retry, loopback control and denied
outbound probe with no captured non-loopback traffic. This is OCR-namespace-only,
not full deployment-mode approval. Final-head checks remain authoritative on the PR.
Named owners, configured per-mode retention, whole-deployment capture and independent
SEC-01–16 approval remain open. No database, production or customer data changes.

## 1 November — structured frontend foundation candidate

Branch `feat/frontend-foundation` adds the unmounted `frontend` React/Vite/TypeScript client, ADR 0026, Python-generated response projection/schema/types, precompiled CSP-compatible runtime validation, feature import checks and session cancellation/cache clearing. First screen is read-only exact-snapshot inspection. No viewer engine, matter intake, review writes, login provider or production route is connected. Existing temporary clients remain regression references. Cloud CI and browser artifacts on the PR are authoritative; full M3/M4 and confidential-client acceptance remain open.

### UI foundation specification consolidation

`frontend/BLUEPRINT.md` is the single maintained frontend execution and acceptance entry point. It incorporates corrected workspace UX while preserving generated backend contracts, authorized durable decisions, honest uncertainty, measured viewer geometry and deployment evidence. Client guidance files and ADR 0026 link to it; no new UI capability or acceptance is claimed by this documentation consolidation.

## M3 rules and CI candidate — 1 November 2026

`feat/m3-rules` extends the single frontend blueprint with database ownership and product philosophy, executable design/security policy, stronger AST boundaries and deliberate negative controls. It does not add a database schema, viewer or signed-user UI feature. CI evidence on the PR determines acceptance.

## M3 permitted-matter navigation candidate — 1 November 2026

Branch `feat/m3-permitted-matter-navigation` starts P02/F1 after merged #163.
The real frontend now consumes a generated, bounded read-only catalog projection
over the existing signed matter adapter, only in the loopback development
composition. Matter selection pre-fills the preserved-report form; brief/snapshot
identifiers remain required. No migration, production mount, auth-provider change
or client data. See [frontend blueprint increment](../frontend/BLUEPRINT.md#20-m3-implementation-increment--permitted-matter-navigation).

Local affected Python tests: 15 passed; frontend unit/architecture tests: 29 passed;
lint, typing, generated-contract checks, policy and production build passed.
Local Playwright could not launch because Chromium is absent and its download
returned an invalid archive. Cloud/browser results are pending at this entry.
F1 genuine signed-browser acceptance and the remaining F2–F6 flows stay open.

## Complete F1 candidate — 1 November 2026

Branch `feat/f1-signed-workspace` implements same-origin existing-provider password
sign-in, verified access expiry, memory-only host, provider sign-out, idle expiry and
masked-read clearing, explicit loopback static runtime and authorized frozen-report
keyset navigation. ADR 0027 and frontend blueprint section 21 define scope,
authority, proposal/rollback and acceptance. No new provider, client database SDK,
refresh-token persistence, production mount or client data.

A read-only catalog function proposal over the existing membership/grants/snapshots
is prepared; it is not installed at this entry. Synthetic browser and actual
disposable PostgreSQL checks are added. Protected genuine signed browser workflow
requires native dev function installation and the exact reviewed protected branch;
it reuses registered synthetic fixtures and finally zero-residual cleanup. No live
F1 completion or independent security review is claimed before actual receipts.

### F1 engineering exit evidence — supersedes pending state above

PR #165 code head `dfafb5769349c95cb1f5adcad09887251d4279cd` passed 18 automatic
PR workflows and the separate [protected genuine signed browser run](https://github.com/haytamAroui/caseproof/actions/runs/41349381335).
Actual password login, authorized matter/report navigation, cold reload/relogin,
foreign/ungranted/current-grant revocation and browser-clock expiry passed, followed
by `ZERO_RESIDUAL_VERIFIED`. Native dev migration `20261101205446` is installed and
recorded byte-for-byte. F1 engineering exit tests are passed; PR/human review and
independent security/production gates remain open. [Measured record](m3/F1_SIGNED_WORKSPACE_ACCEPTANCE.md).
F2 viewer, F3 intake, F4 review, F5 correction and F6 output are unchanged/open.

## F2 evidence viewer candidate — after merged F1

F1 #165 is merged at `66ca9f0`. Branch `feat/f2-evidence-viewer` implements the
frozen-reference source projection/download, hash-bound binary transport and
replaceable lazy PDF.js candidate with explicit same-origin worker, bounded
page/text/pixel budgets, zoom/rotation/navigation, selectable derived text and
uncertainty-preserving search boxes. No database migration, verdict mutation,
review write, production deployment or client documents.

Same-fixture isolated-server/PDF.js comparison and browser/source-scope/genuine
signed acceptance are added; measured results are pending at this entry. No F2
engine adoption or full M3 completion is claimed before actual receipts. Legacy
raster geometry without page-box provenance is disclosed and unprojected.


## F2 engineering exits passed — 1 November 2026

F1 #165 is merged at `66ca9f0`. F2 PR #166 final code `210326c` passed all
17 ordinary workflows and the protected genuine signed-development browser run
[41353602246](https://github.com/haytamAroui/caseproof/actions/runs/41353602246),
including hash-bound frozen source rendering, zoom/rotation, current-grant denial,
private-view clearing and `ZERO_RESIDUAL_VERIFIED`. The measured same-fixture
comparison selects pinned PDF.js 6.5.438; isolated Poppler remains test-only.
[Retained measurements and acceptance limits](m3/F2_VIEWER_ACCEPTANCE.md).

No new migration, client documents or production deployment. Legacy raster boxes
without full page geometry remain disclosed and unprojected. PR review,
independent security/privacy/manual accessibility and deployment approval remain
separate. F3–F6 and full M3 remain open. Earlier candidate entries are historical.


## F5 correction lifecycle — signed development evidence (3 November 2026)

The supported correction workspace is implemented in [PR #177](https://github.com/haytamAroui/caseproof/pull/177).
[Signed run 41574806741](https://github.com/haytamAroui/caseproof/actions/runs/41574806741)
passed at `526b8ef2`: exact preview, lost-ack commit/activation, durable recovery,
recheck/comparison, unchanged original bytes, cold reopening, independent new
review state, revoked access denial, and zero-residual cleanup. Recovery and
fixture registration are installed in `caseproof-dev` with matching migration
files. Final amended-head CI and current engineering readiness are recorded in
the PR; security/legal/privacy approval and production release remain separate.
See [F5 acceptance](m3/F5_IMPLEMENTATION_ACCEPTANCE.md) for scope, limitations and
the earlier unexplained sign-in failure.

## P0/P1 reconciliation — 3 November 2026

The branch `feat/p0-p1-security-intake-evidence` builds on main merge
`b7f25332616de55d9c12371faa0f83c0da8de921`. The entries below preserve
historical PR-head evidence; they are not evidence that the P0/P1 branch has
passed its own final-head CI or independent review.

| Stage | Merged PR / merge commit | Historical signed acceptance |
| --- | --- | --- |
| F3 intake | [#175](https://github.com/haytamAroui/caseproof/pull/175), `6c4f3c3aace7e0583904168b8d4b37743a2c6c79` | [run 41479540389](https://github.com/haytamAroui/caseproof/actions/runs/41479540389), head `2c480bd4e4c837e3bc145d898012903690e2bf0d` |
| F4 review | [#176](https://github.com/haytamAroui/caseproof/pull/176), `fa16f0ceff2a42a23264f439d98fa9c461d3432a` | [run 41509411466](https://github.com/haytamAroui/caseproof/actions/runs/41509411466), head `eb3e2b96c04307d61921c590444a5be74520a851` |
| F5 correction | [#177](https://github.com/haytamAroui/caseproof/pull/177), `84bd2e1e98551a7e60137a61f8b2c6cd79805a14` | [run 41585147215](https://github.com/haytamAroui/caseproof/actions/runs/41585147215), head `fcde19a668e0b09dbd3f91b985ff37283775e6d3` |
| F6 release | [#178](https://github.com/haytamAroui/caseproof/pull/178), `43550e971ad194d1515296962430ad997a4155bb` | [run 41623751514](https://github.com/haytamAroui/caseproof/actions/runs/41623751514), head `c0e7d44b42b137c80b568e44ccbce28acad3ee97` |

The F5 PR description includes an earlier blocker report; the final merged
head contains subsequent changes. Current regression entry points include
`tests/test_f5_correction_routes.py` for bounded previews and actor-bound review,
`frontend/src/shared/api/transport.ts` for action-scoped recovery denial, and
`frontend/src/features/corrections/CorrectionRecovery.tsx` plus the recheck
route for superseded drafts. Changed-intake controls are exercised by
`frontend/tests/intake.spec.ts` and `scripts/workspace_f6_live.py`.

Workflow-to-route and acceptance mappings remain in `frontend/BLUEPRINT.md`
(section 23) and `docs/CASEPROOF_AGENT_MASTER_TODO.md` (sections 4 and 8).
Current lockfiles control installed versions; no additional runtime or frontend
package was introduced by this hardening. The package/encoding limits in
`infrastructure/parsers/safe_docx_xml.py` constrain discovery but do not create
an OS sandbox or demonstrate a production egress boundary.

Final-head cloud checks, protected signed-browser acceptance, independent
security/privacy/legal review, representative evidence and production approval
remain separate gates. Historical acceptance does not replace those gates.

### P0/P1 final-head engineering evidence

PR [#182](https://github.com/haytamAroui/caseproof/pull/182) code head
`eafd389e325839c06390e74f32c2890f6b128195` passed 18 workflows; four
branch-specific historical workflows were skipped. The [genuine signed F6
run](https://github.com/haytamAroui/caseproof/actions/runs/41666612121)
covered the changed-intake and F3–F6 lifecycle, printed 4 → physical PDF 6,
revocation, and `M05_STORAGE_EMPTY_VERIFIED` / `ZERO_RESIDUAL_VERIFIED`.
The [same-fixture viewer comparison](https://github.com/haytamAroui/caseproof/actions/runs/41666612697)
and [frontend CI](https://github.com/haytamAroui/caseproof/actions/runs/41666612052)
also passed. These receipts do not establish correctness at any later code head.

The S0–S13 [code/evidence matrix](audits/P0_P1_TRACEABILITY_2026-11-03.md)
identifies stage paths, tests and limits; the [lockfile license inventory](audits/P0_DEPENDENCY_LICENSE_INVENTORY_2026-11-03.md)
records declared licenses for development and conditional dependencies. It is
not independent legal clearance or a complete third-party-notices review.

The [OCR namespace packet capture](https://github.com/haytamAroui/caseproof/actions/runs/41666612265)
is not a whole-deployment egress measurement. The `/workspace` browser CSP is
same-origin, but that does not stop server-side Auth/Storage traffic; the
installed signed development journey uses remote services. No offline or
zero-egress deployment is certified. A whole-perimeter test needs an actual
specified deployment configuration, runtime and operator/security/privacy
owners. Existing deployment assessment profiles remain incomplete. No
independent security/evidence or legal/privacy approval is recorded.

For completeness, the signed-navigation F1 retrofit merged in
[PR #172](https://github.com/haytamAroui/caseproof/pull/172), merge commit
`b46b30fe0b84708d396b33263de9c493b06b96aa`, with historical [signed run
41438132346](https://github.com/haytamAroui/caseproof/actions/runs/41438132346)
at head `a66348e76c3881bc53e079595b465622fd6b604e`. F2 inspection merged in
[PR #173](https://github.com/haytamAroui/caseproof/pull/173), merge commit
`fc44fdca16829b213137fbb7ceb717b1cefee270`, with historical [signed run
41443170522](https://github.com/haytamAroui/caseproof/actions/runs/41443170522)
at head `41072716621c9bbd676d4bceb91062f5344bf33b`. These historical run
links are not new-head acceptance.

### P1 parser acceptance in progress — 4 November 2026

Draft PR [#187](https://github.com/haytamAroui/caseproof/pull/187) extends synthetic XML and hostile-archive acceptance. See [P1 parser acceptance](p1/PARSER_ACCEPTANCE_2026-11-04.md) for scope, initial CI evidence and open security and capacity gates. Final-head CI and independent review remain required.

## 26 December 2026 — Legal discovery consolidation candidate

The 14 staging tips form one stack through `3934f9b6` (75 commits ahead of `bf9029fc`). The French dated-title route test now checks the exact bounded variants introduced in stage 12. New signed-route controls cover a unique match, competing titles, another language and another signature date. Discovery remains non-verifying.

Local targeted checks on retrieved sources passed (437 discovery tests plus 781 subtests, 13 CI contract/security tests, 33 PR workflows linted). These are not full cloud CI or live evidence. Cloud acceptance pending. On the prior main push, 19 workflows failed before runner assignment. GitHub annotated run 51702049063 with a payment/spending-limit error. No billing change was made.

PR jobs cancel superseded runs per workflow and PR. Non-PR events use independent run IDs. Optional workflows ignore documentation-only edits and selected backend checks ignore frontend-only paths. Kernel architecture and PostgreSQL checks remain unfiltered, as does P6. Existing targeted allowlists remain unchanged. Dependency caches use uv.lock or the appropriate npm lockfile. No virtual environment, dossier, credentials, test result or database is explicitly cached. Review branch rules before adding a path-filtered workflow as a required check.
