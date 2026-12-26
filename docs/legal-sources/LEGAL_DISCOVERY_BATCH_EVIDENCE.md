# Belgian legal discovery — real-data batch evidence

Date: 2026-12-25. Engineering test only, not a lawyer-approved corpus.

## Staging sequence
See [implementation plan](LEGAL_DISCOVERY_IMPLEMENTATION_PLAN.md).
- staging/legal-discovery-01-contracts: candidate-only contract
- staging/legal-discovery-02-index: pinned import and historical lead adapter
- staging/legal-discovery-03-workbench: signed read-only API and FR/NL UI
- staging/legal-discovery-04-benchmark: benchmark and real-file importer hardening

Main baseline bf9029fcc40948b03543fbcdc6ecb82d100bb07c. No PRs, merge, CI dispatch, deployment, migration, paid AI calls or corpus release in this batch.

## Actual source import
[LawCodex/be](https://github.com/LawCodex/be/tree/cbfb9da3336b0360cd663b8aadecefabd950ef4e), pinned snapshot 2026-10-15. Actual selected files fetched outside CaseProof; no bodies or source repositories committed.

- 40/40 selected files, 9,862,634 raw bytes.
- 7,916 candidate metadata records: 3,959 FR, 3,957 NL. 3,947 paired identities, 12 FR-only and 10 NL-only.
- Excluded 3,604 empty/repeal-only labels, 518 unsupported structural labels, 4 out-of-book bare labels; zero strict duplicate headings.
- Two old Civil Code records 1804032151 and 1804032152 contain only excluded empty/repeal-only labels; this is a coverage limitation.
- Real CLI dry-run and import passed; the local read-only metadata-only index is 4,722,688 bytes; SHA-256 6a1ac7bc3cb4711078dfa09f44a46fa4f3a96a41243353b24e419937b9ad1a42. Deterministic rebuild matches.
- Scope-limited engineering attestation permits local metadata testing only; no independent legal/display/release approval.

## Real lookup smoke
28/28, median 5.13 ms, p95 7.24 ms on local test. Book 5 art 5.73, Book 8 art 8.5, Judicial art 870 present FR/NL. Article 5.181 body mention is not a duplicate. Article 5.270 absent in both LawCodex files. Repealed old articles 516/517/544 excluded; fake 5.9999/8700 absent. Old Civil 356.4 FR / 356-4 NL opposite exact-form queries abstain. Ambiguous old/new Civil Code returns AMBIGUOUS. A 2001 query for Book 5 art 5.73 remains identity-only, not historical text. Zero wrong NUMAC/language candidates and all editions NOT_ESTABLISHED. Unsupported grammar (regional names, compound suffix/subdivisions) not silently normalized.

## Additional actual mirror evidence
- [Lexifina](https://github.com/lexifina/belgium-law/tree/7023dea256288742b76655079a4c4722555975d4): inspected real FR historical Judicial art 19, old commit 5d21fb3017c58864a75f220ae3e6b6ddb3e0b136 (reported in-force 2014-05-15); amendment 3e1af27aeea89564ed2cad4949da2c59e3b5748b/NUMAC 2014009267 (reported in-force 2014-02-03). Independent ancestry verification unavailable; no applicable edition established. Book 5 art 5.73 and Judicial art 870 present; old arts 1134/1382 repeal placeholders. Full history index/installer not yet activated; Dutch historical coverage absent per README.
- [Hypered iterata-md](https://github.com/hypered/iterata-md/tree/3fa7d94e4ab631ff2d23f8d8649b565929c9628c): actual FR Book 5 2022A32058, old Civil Book II 1804032151, Judicial I 1967101052. Art 5.270 present here but absent from LawCodex. No inferred repair.
- [Legalize](https://github.com/legalize-dev/legalize-be/tree/da37dfb18b17b06f8f8dc74c0d724cca22292bee): Judicial Part I present; Book 5 and old Civil Book II missing in inspected snapshot; enactment 2022032058 does not substitute for consolidation 2022A32058.
- These are actual checks, not whole imports. Other inventory sources not imported. Mirrors agreeing is not independent confirmation. No official-source fetch in this importer.

## Local validation
115 targeted backend tests and 47 subtests passed; Ruff, targeted mypy and architecture passed. Full frontend Vitest 273 tests / 45 files, lint, typecheck, build, contract and policy checks passed. Browser tests prepared but not executed because Chromium unavailable and download denied. Separate frozen synthetic benchmark 50/50: 28 correct candidates, 22 correct abstentions, zero wrong candidates or upgrades. Independent lawyer-reviewed 35 + unseen 15 not run.

## Next
Extend real historical ingestion with exact version metadata and maintain provenance, expand unsupported article grammar; handle other repositories as discovery inputs. Complete rights and official-source review separately. After CI pause, review staged branches in order, run integrated CI and signed workflow acceptance. Runtime remains disabled pending authorized index configuration; no discovered candidate becomes verified law or alters engine/AI/human/export decisions.
