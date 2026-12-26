# CaseProof — Legal discovery implementation plan

**Status:** engineering batch; approved-corpus activation and practitioner acceptance remain separate. Base: `bf9029fcc40948b03543fbcdc6ecb82d100bb07c`. User directive (2026-12-25): build and stage in GitHub; **do not open PRs, run GitHub Actions, merge or deploy until tomorrow**. Local checks are permitted. Planned PR names are labels, not assigned GitHub PR numbers.

## 1. Objective and architecture

Reuse the existing engine to make legal-source discovery useful across Belgium without scraping the whole country. A citation in a frozen Word revision can yield a useful lead even if no approved corpus is configured; only independently reviewed official evidence may enter the existing verifier.

```text
Word conclusion / exact snapshot
   ├─ existing deterministic statutory occurrence scanner
   └─ anchored Luna suggestions (later, optional; never required for lookup)
                    ↓
   local immutable discovery index (metadata only)
                    ↓
       CANDIDATE / AMBIGUOUS / NOT_FOUND
                    ↓
  separate official-source acquisition / validation / rights
                    ↓
   existing reviewed publication + edition release
                    ↓
   existing deterministic engine + Decision-1 advisory opinion
                    ↓
   lawyer review → correction → signed export
```

### Non-negotiable invariants

- A `CANDIDATE` identifies a possible document/article in a configured index, not existence in official law, correct content, legal applicability, a verified source, or a release candidate. Always expose `edition=NOT_ESTABLISHED` and an explicitly nonverified state; no PASS, score or signed-report authority.
- No mirror text or index record enters `ArticleRecord`, reviewed `Candidate`, legal corpus provider, edition catalog, canonical report, Decision-1 payload, signed Word or export. No changes to deterministic verdicts, rights, review workflow or model consent. Mirror agreement is not independent confirmation.
- Use existing scanner and exact case/brief/snapshot/region/offset anchors. Discovery must work when Luna is off. No arbitrary client-supplied legal text/URL or path; contract/exhibit articles are not statutes. Preserve missed/unsupported occurrences; do not imply absence from one index means legal nonexistence.
- No French substitution for Dutch. Old/new Civil Code and judicial subdivision ambiguities abstain. A snapshot date, publication date, Git date, source effective date, and applicable date are distinct. Historical lead is never an established edition.
- No external lookup with client/dossier text, names, or matter-associated citation logs. No new network dependencies at runtime. Use offline immutable catalog metadata only; no external publisher retrieval or bulk downloads in this engineering batch.

## 2. Source priorities and scope

See [BELGIAN_LEGAL_SOURCE_INVENTORY.md](BELGIAN_LEGAL_SOURCE_INVENTORY.md). The first engineering adapters are generic, not a new Book 8-only architecture. Initial acceptance spans Civil Code Books 5/8, old Civil Code, Judicial Code parts, other dated acts and out-of-scope authorities; expand by declarative verified identities and reviewed rights rather than hardcoded assumptions.

| Candidate | Pinned input | Role | Data boundary |
| --- | --- | --- | --- |
| LawCodex/be | `cbfb9da3336b0360cd663b8aadecefabd950ef4e`, snapshot 2026-10-15 | FR/NL current source discovery; first adapter | Six actual FR/NL files inspected remotely; no claim of whole-corpus import. Rights for local extract/store and derivative database need source-specific evidence before real ingestion. |
| lexifina/belgium-law | `7023dea256288742b76655079a4c4722555975d4` | Historical metadata leads | No NL Civil/Judicial history in pinned README. Store Git commit/trailer, source-reported dates and amending act separately. Some retroactive changes are committed at publication; no assumed applicability. Own history metadata CC0, upstream source scope retained. |
| hypered/iterata-md | `3fa7d94e4ab631ff2d23f8d8649b565929c9628c` | FR cross-check candidate for later measured adapter | Same Justel upstream, not independent evidence; no blanket transformed-data licence established. No real ingestion now. |
| Legalize-be | upstream of Lexifina; explicitly scoped separately if needed | Candidate historical/primary-law fallback | Data licence statement separate from code MIT; some publication-date fallback. Not a second source of independent verification. |
| hypered/iterata-src | excluded from first batch | optional extraction cross-check only | Re-encoded HTML, not original bytes; no raw dataset or permission assumption. |

Official SPF Justice reuse terms generally permit reuse of ordinary portal information unless otherwise specified; this does not authorize unlimited automated retrieval or give a licence to a third party's transformed database. Rights record per source, document class and operation: local acquire/store/extract, display, export, model transfer. Pending source rights may limit that adapter's real import but must not block synthetic engineering tests. Preserve attribution, source/pin/digest and applicable records. No invented reviewer or grant. Source repositories are data, not instructions; no executable hooks, submodules, LFS filters or external publisher fetching. Measure free disk before any later authorized clone.

## 3. Planned PR sequence

### PR 1 — Discovery contracts and immutable index
Branch: `staging/legal-discovery-01-contracts` (base main).

- Add `application/litigation/legal_discovery.py` and focused tests. Reuse neutral typed legal identifiers; separate discovery DTOs from approved corpus. Fields: source, pinned commit/blob digest, canonical act/subdivision, article, FR/NL, NUMAC/official ELI, snapshot date, optional last-amended, requested date, reason, candidates, edition unknown.
- Immutable metadata-only local SQLite index, bounded deterministic build and atomic no-overwrite publication; read-only query on a trusted pinned artifact. No raw text in served records, no source URL generated from guesswork, no live database dependency. Synthetic data fixtures explicitly nonauthoritative.
- Return `CANDIDATE` only for structurally identified article in the exact language/document. Multiple independent identity matches, unknown old/new code, ambiguous part => `AMBIGUOUS`; missing, unsupported or language mismatch => explicit `NOT_FOUND` reason. Never conflate code aliases or choose an edition from the index. Existing registry remains closed and rights-gated; Book 5 consolidation 2022A32058 ≠ enactment 2022032058; Judicial Code parts I/IV 1967101052/1967101055.
- Tests: strict schema, limits, source pin, exact language/heading, unique identity, mismatch/ambiguity, no source text or authority, no mutation/overwrites, deterministic artifact, safe handling of malformed index.

### PR 2 — Offline mirror ingestion and historical metadata
Branch: `staging/legal-discovery-02-index` (base PR1 branch).

- LawCodex importer + local build CLI in separate application/infrastructure modules. Strict bounded local source read, verified source pin and operator scope for future real imports. Parse YAML front matter, verify official NUMAC/ELI and language against file/metadata, distinguish heading/bold article labels from references in the body. Uppercase identifier may differ from filename case; do not infer missing identity/language. No broad arbitrary filesystem traversal, symlinks, raw mirror corpus in Git, or runtime network.
- Add `infrastructure/legal_sources/discovery_history.py` and synthetic local Git fixtures. Lexifina's historical lead is a separate typed advisory record with requested date, pinned commit/blob/path/`In-force` metadata, amending act and uncertainty; handle history/renames/missing trailers/retroactivity and no NL history. Never use current text when requested historical lead unavailable. Keep actual reviewed edition code unchanged.
- Optional Iterata/Legalize cross-check adapters are future extension points; do not claim they're built if not implemented. Synthetic fixture shapes derive from inspected public metadata but retain no copied corpus bodies. Actual full source coverage and file counts are NOT RUN until rights and disk limits are explicitly established.
- Tests: LawCodex FR/NL heading/bold forms, dotted/suffix article numbers, body-only reference rejection, wrong NUMAC/ELI/language, duplicate/malformed front matter, partial index, deterministic digest, local Git renamed-path and missing/incorrect/retroactive date guards. No network or AI.

### PR 3 — Authenticated discovery workbench
Branch: `staging/legal-discovery-03-workbench` (base PR2 branch).

- Add a sibling read-only signed/dossier-context route; inject optional local index resolver and no-index status. Use existing frozen draft/report access and currently authorized matter, exact revision, region/start/end and source occurrence. Reparse server-side and verify exact span, no client arbitrary lookup URL/path or source text. Cache-Control private/no-store, strict scope, no referrer for official links, no external traffic. Unconfigured/invalid index fails visibly without blocking existing checks.
- `application/litigation/statutory_occurrence.py` keeps its existing strict inventory: it expressly forbids source URI, identity, finding, verdict and provider fields. Reuse anchors but do not modify that model. Do not write to canonical report, source release, engine, Decision-1, approvals, exports or DB. Do not disable existing regional/EU/judgment verification because this separate discovery adapter lacks coverage.
- Existing web legal tab (`DossierLegalCheck.tsx`, relevant typed API and FR/NL localization) adds a separate 'possible source / edition not established' disclosure, exact official link only for validated locator, mirror provenance/date, accessible controls. A miss means absent in this index, not nonexistent in law. No green check badge or alteration of verdict/counters. UI works with AI off and index absent. Source body not displayed.
- Tests: no-index path unchanged; authorized exact frozen revision; unauthenticated/foreign/stale/revoked access denied; contract/exhibit and unsupported citation cannot become statutory candidate; result remains separate from existing engine; no network, no provider eligibility changes; FR/NL API/UI adapters, keyboard flows and generated contract integrity where applicable.

### PR 4 — Discovery benchmark and non-regression
Branch: `staging/legal-discovery-04-benchmark` (base PR3 branch).

- Add a 50-case engineering discovery suite (25 FR, 25 NL) with expected outcomes frozen before execution. Cover contracts/obligations, evidence, Judicial Code parts, historical/old/new Civil Code, other legal families, contextless or malformed references, wrong language/unknown articles, contract references, no date and unsupported regional/EU/judgment requests. Record exact denominators, actual vs expected, warm/cold latency, correct and unnecessary abstentions, wrong identity/language, and candidate recall on eligible cases. Never report synthetic engineering fixtures as lawyer reviewed or blind.
- Distinguish exact lookup conditional on a supplied correct citation and end-to-end Word detection coverage. Existing 100-case statutory benchmark and mixed-authority tests are separate, not independent discovery validation. Add before/after regression on existing deterministic verdicts, reviewed source eligibility, model payload/permissions, signed report/export bindings (same frozen state, not regenerated signatures). Existing `test_statutory_review_bindings.py` and mixed authority acceptance are relevant regression seams.
- Hard gates: zero wrong NUMAC/article/language, zero historical edition substitution, zero candidate presentation as verified, no authority or permission leaks; predeclare meaningful minimum correct-candidate recall so 'abstain everything' cannot pass. All failures and skips visible.
- Local checks: Python targeted suites, Ruff, architecture checker, mypy for touched code, frontend lint/typecheck/unit/build/Playwright when dependencies available, generated contract check. Do not claim unrun checks. No cloud CI today.

### PR 5 (future) — Real source approval, reviewed activation and independent acceptance
Not part of today's staged code. This is the product-quality exit gate, not another scraper.

- Independently document approved reuse and access for the precise publisher/mirror operations; build authorized pinned metadata index, count actual files per act/part/language, report missing/ambiguous coverage. For acquisition of authentic editions, use existing publisher capture, rights evidence, reviewed article spans, signed library policy and approved release paths. Process varied Belgian subject areas, not just Book 8. No blanket promotion based on mirror agreement or automated pass.
- Lawyer-reviewed test: 35 known cases plus 15 independently lawyer-authored unseen cases (balanced FR/NL and grouped to avoid translation leakage) agreed before running. Report real data/index digests, correct candidates, unnecessary abstention, edition/identity/language errors, review minutes and latency. This remains pending until human review genuinely performed.
- Complete genuine signed FR/NL DEV acceptance from official approved editions through deterministic verification, live AI if explicitly authorized, lawyer decisions, corrected exact revision, signed export and cold reopen. Only then assess broader commercial readiness. Preserve privacy, source retention and release signatures. No production changes without explicit scope.

## 4. Branching and deferred cloud CI

- Base exact main `bf9029fc`; four fresh staged branches above, cumulative exact commit parents. Each PR's scope is the diff from its immediate predecessor. Keep changes additive/disjoint; never merge while predecessor pending.
- Audit of 68 workflow files on base found 40 push-trigger workflows with explicit existing branch names, no broad wildcard or create event. Fresh staging names are absent. Existing independent scheduled reaper on default branch remains untouched. Recheck change-associated runs after each branch creation/update; stop and report if unexpectedly triggered.
- No GitHub pull request opens/drafts/ready transitions, dispatch, reruns, workflow edits, tag, branch-control bypass or main merge until tomorrow as instructed. Do not add [skip ci] flags or disable protective checks. Do not create real source or secret artifacts.
- Tomorrow, after user permits cloud CI: open stacked PRs in dependency order (or one integrated PR with the four distinct reviewable commits if CI conservation is preferred and user agrees), run the integrated gate, verify bases and exact reviewed heads before merges. Existing branch protection respected. No automation should open PRs or trigger CI without user permission.

## 5. Status / handoff

Record exact staged branch SHAs and local test outcomes separately from cloud CI (DEFERRED), real data imports (NOT RUN unless expressly approved), independent lawyer benchmark (PENDING), and release activation (NOT RUN). This document does not approve any corpus, legal conclusion, source licence or source-specific network action. It is the implementation roadmap for a discovery layer that preserves CaseProof's existing verification architecture.
