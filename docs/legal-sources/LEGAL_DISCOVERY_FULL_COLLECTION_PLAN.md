# Full Belgian legal-source discovery: implementation batch 2

**Goal**: go beyond the 40-file pilot and build a comprehensive deterministic reference discovery layer, using the actual pinned repository collections rather than synthetic-only fixtures. This supplements, never replaces, CaseProof's approved-source verification engine.

## Scope and workstreams

| Workstream | Deliverable |
|---|---|
| Full LawCodex collection | All 34,639 FR/NL Markdown files from the pinned 2026-10-15 snapshot, with inventory, per-document diagnostics, explicit coverage exclusions and reproducible metadata index. |
| Generic lookup | Exact NUMAC and article, language, jurisdiction, instrument identity and date; ambiguous source stays ambiguous. |
| Lexifina | Pinned historical leads with immutable version and amendment evidence; distinguish reported in-force date from legally applicable edition. |
| Cross-checks | Hypered iterata-md, Legalize and OpenJusticeBe as distinct provenance leads, never corroboration by vote or automatic repairs. |
| Dossier integration | Frozen-draft citation spans, separate candidate status and exact source links; no unreviewed content or promotions into engine verdicts. |
| Acceptance | Predeclared real-source queries, FR/NL and federal/regional coverage, negative/ambiguous inputs, deterministic rebuild, corruption and privacy tests. |

LawCodex's own [pinned inventory](https://github.com/LawCodex/be/tree/cbfb9da3336b0360cd663b8aadecefabd950ef4e) reports 17,320 French files and 17,319 Dutch files, 17,326 distinct texts. It excludes ordinary royal decrees, ministerial orders, a number of repealed texts, scanned-only sources, German consolidated text, judgments and EU legislation. These exclusions must be represented as limitations, not inferred nonexistence of law. Counts are publisher-repository claims until independently reconciled by the importer.

## Data architecture

- Acquire or mount the pinned mirror outside the source-code repository; verify exact commit and content digest; do not copy source-body files into the CaseProof repository or send dossier content to a mirror.
- One immutable manifest per source snapshot, with source, commit, file path, content digest, reported source/edition dates and coverage reason counts.
- Represent document identity separately from article identity. Preserve legal numbering and explicit qualifiers; enforce exact language and source scope. Resolve using local parameterized lookup only; no model/network in the resolver.
- Store only the metadata needed to discover an article. Enforce size bounds and disk checks, bounded parsing, reproducible ordering, atomic build and read-only open with manifest/digest verification. An incomplete import must not present itself as complete.
- Preserve cross-check disagreement as separate diagnostics and provenance; do not decide applicable date or substitute a different act. Historical records remain leads.
- Keep existing approved source corpus, rights and release ledger, deterministic verdicts and signed exports unchanged. Actual article text use requires the established review/rights process. The runtime adapter is injected only after explicit configuration and display authorization.

## Batch acceptance and release gates

Local/offline engineering tests and real-mirror ingestion may run today. No GitHub Actions dispatch, PR creation, merge, database changes or deployment in this batch. The full collection build must report total files attempted, read, parsed, rejected and missing by category/language, article and ambiguity counts, index hash and reproducibility, actual lookup tests, and remaining gaps. Historical/cross-check evidence must state exact source commit and sample coverage. Do not equate synthetic or engineering tests with independent legal review.

At the next review, inspect the cumulative branches, run integrated CI once the user lifts the pause, then the signed FR/NL workflow. Independently validate source rights and applicable versions against official evidence before promotion to approved legal corpus.
