# Full Belgian legal-source discovery batch — engineering evidence

Date: 25 December 2026. Staging branch `staging/legal-discovery-05-full-collection` builds on the four earlier discovery branches, not main. The scope was explicitly expanded from the 40-file pilot to the complete pinned LawCodex collection, Lexifina historical and supplementary mirror discovery. This is not a release of verified legislation, an authorized commercial corpus, or production acceptance.

## 1. Full actual LawCodex catalog

- Pinned source: [LawCodex/be cbfb9da3336b0360cd663b8aadecefabd950ef4e](https://github.com/LawCodex/be/tree/cbfb9da3336b0360cd663b8aadecefabd950ef4e), source snapshot 2026-10-15.
- Fully hydrated pinned Git objects (160 MiB pack), no working-tree or raw text committed to CaseProof. Source bytes inspected: 731,697,204. Local streaming importer checks object SHA-1 against pinned tree and independently records SHA-256 metadata.
- Whole source-tree/blob manifest SHA-256: `bc1e5b16a0c86af192936a56f7b0014226eb72ac388d6a43969d3df89e13b580`.
- All **34,639/34,639** files accounted for: **34,637** accepted document records, two Dutch documents quarantined for ELI/header date disagreement (`2026005948`, `2024202653`). No inferred fixes. FR 17,320, NL 17,317. Independent SQLite aggregate finds 17,286 unique NUMAC identifiers (17,279 present in both languages); this is not the repository's stated 17,326 distinct texts because some paths/representations share identifiers.
- **626,103** active structural article markers (313,048 FR / 313,055 NL), **625,096** distinct document/article keys. 33,573 documents contain retained markers and 1,064 do not. This does not claim that all 626,103 markers resolve unambiguously, or that those articles are verified or applicable.

| Document class | Accepted language files |
|---|---:|
| Acts | 13,307 |
| Decrees | 15,924 |
| Ordinances | 3,577 |
| Cooperation agreements | 1,223 |
| Royal decrees | 358 |
| Codes | 172 |
| Decree-laws | 74 |
| Constitutions | 2 |

Regional metadata includes 5,690 Flanders, 4,427 Wallonia, 4,279 Brussels, 3,367 French Community, 1,738 German-speaking Community files and 15,136 without explicit region. Unspecified region is not relabeled federal. The source metadata says jurisdiction `be`; no country/issuer inferred from a title.

Of 686,903 structural labels observed, 626,103 retained, 19,238 unsupported, 5,178 region-specific variants, 36,372 empty or repeal-only, 12 out-of-book excluded: exact reconciliation. 883 repeated active article groups remain ambiguous. 72 repeated NUMAC/language groups (36 distinct NUMACs, FR and NL paths) carry conflicting type classifications and do not resolve even with a narrowing type selector. Six mirror-status repeal documents have no retained article markers. 1,225 documents lack ELI, 1,829 publication date, 28,205 last-amended date in accepted metadata. Missing stays null. Unsupported annex/editorial, words and formatting are not silently converted into article identities.

Two independent genuine full builds, separate output files, produced the **same 54,722,560 bytes / SHA-256 `62f1b5b39694497f2d3bc0662d2ec532f7beccac3b129cf033193654fa7d862b`**. Independent SQLite audit reconciled both; integrity and foreign key check clean, no wrong provenance or repeal document with active markers, no source authority established. Artifacts remain private local operator files, not GitHub or production storage.

## 2. Deterministic reference lookup and approval boundary

Exact NUMAC, language, article, explicit title/type/date/region selectors. Dates identify the cited instrument, never prove applicability. Curated code grouping maps were independently checked against 86 exact bilingual pinned paths in 12 canonical act groups, including all nine modern Civil books (Book 2 title 3 only), old Civil, Judicial and Criminal Procedure, economic/company, Constitution, nationality, social criminal, explicit 2024 criminal, private international and 2017 wellbeing code. Competing identities, wrong language, incomplete dates and unknown selectors abstain. A bare unspecified criminal/Civil Code cannot select old versus new. Mirror metadata, including candidate titles and URLs, is never source text or authority.

The signed route accepts the broad catalog only with explicit operator injection and a separate display policy. It binds exact frozen Word spans, retains partial-coverage warnings and does not change legal verdicts, reviews or signed exports. The previous narrow route remains supported. `prepare_registry_handoff` is a read-only operator helper: actual Book 8 art 8.5 FR/NL matches the existing registry; actual Economic I.1 and Constitution 23 FR/NL require registry review. All six returned `rights_granted=False`, `source_verified=False`. Existing acquisition, rights, reviewed edition and release rules are unchanged. No candidate can create a registry entry or grant rights.

## 3. Actual engineering acceptance

52 independently predeclared FR/NL metadata cases (34 candidates, 18 expected abstentions) and 24 alternative canonical-alias lookups, all passed on both independent real artifacts. Alternate aliases reuse expected identity metadata, not 24 independent lawyer citations. Zero wrong document/language/hash/ELI/date metadata or authority/edition upgrade; wrong digest rejected. Warm p95 below 1 ms in local run; initial hash/lookup roughly 60 ms. These are developer-validated source checks, not independent lawyer holdout or legal interpretation. See [expanded catalog acceptance](LEGAL_DISCOVERY_CATALOG_ACCEPTANCE.md). Source snapshot provenance and synthetic benchmarks remain separate.

## 4. Actual Lexifina full historical index

[Lexifina pin 7023dea256288742b76655079a4c4722555975d4](https://github.com/lexifina/belgium-law/tree/7023dea256288742b76655079a4c4722555975d4). Full bare history clone, 144,666 reachable commits. All 35 manifest-recognized FR/NL act roots, 29 documented date spans. 15,935 current article files (FR 14,507 / NL 1,428), 13,765 text-bearing and 2,170 repeal markers, 16,016 distinct source-native historical keys including removed records. 29,125 version events across 2,147 article-changing commits. 60,159 raw article changes, 15,517 exact path moves reconciled, 25,734 hash-verified unique blobs inspected, no pinned-tree mismatches. All 417 documented retroactive notes captured, 1,137 unresolved histories (1,060 documented gaps, 103 nonunique mirror dates, 11 unmatched-note events; overlapping flags). 209 German Constitution article files outside FR/NL adapter. Native source keys are not inferred NUMACs or applicable editions.

Final private metadata-only artifact: 13,575,318 bytes, SHA-256 `19a162afc15391c785aa13b9e03cc63b57944b3131bb6eb6ef6b6d3667a675ba`. Persisted lookup requires pinned SHA and exact source-native act/article/date/language. Nine real persisted queries passed appropriate lead/abstention, including documented retroactivity, old-Civil repeal and pre-first-version abstention. No legally applicable edition or automatic use in verification is established.

### Lexifina declared instrument inventory (separate from article history)

Full pinned tree 421,624 paths, including 130,737 record.json and 130,736 text.md paths. All text.md remained unread. Two case-law metadata records deliberately excluded unread. All remaining **130,735** instrument metadata records indexed, **130,711** explicitly declared unique NUMAC identifiers (24 records native ID only, no declared NUMAC). 130,731 titles, 130,713 publication dates; 67,394 reported in-force values use mirror publication-day fallback and are never treated as legal applicability. 93,599 have FR record-language metadata or an explicit source-URL language hint, 37,136 unknown language. Neither a URL hint nor an unknown language certifies actual body language. Origins include OpenJustice/eTAAMB, Justel, Vlaamse Codex, and unknown copies. No source body or judgment content entered the inventory.

Private SQLite metadata index 133,779,456 bytes, integrity OK and sealed read-only: SHA-256 `f61147358470a4c996db8ab4685729f457231b00744a93a7692ad37f217ee719`. Exact NUMAC overlap with final LawCodex: 16,790; 113,921 only in Lexifina, 496 only in LawCodex relative to this pair. Exact lookup preserves missing/unknown language; no article verification.

## 5. Systematic complementary mirror inventories

All three full pinned Git trees obtained with advertised blobless fetch; no Git blob objects fetched during whole-tree metadata inventory. Separate selected source-file probes tested real article-marker parsing (five of seven actual Python sample reads successful; two transport timeouts, connector metadata/markers independently inspected; do not report those two as executed parser passes). Penal Code 1867060850 art 1 was parsed on all three mirrors, demonstrating source-format compatibility, not current applicability. Hypered Constitution art 23 and employment act art 37 also parsed. Legalize inline headings, tombstones, source pin, exact path/identity and FR-only are guarded.

| Mirror | Pinned commit | Metadata path rows | Unique FR NUMAC keys |
|---|---|---:|---:|
| [Hypered iterata-md](https://github.com/hypered/iterata-md/tree/3fa7d94e4ab631ff2d23f8d8649b565929c9628c) | `3fa7d94e4ab631ff2d23f8d8649b565929c9628c` | 251,037 | 251,037 |
| [Legalize](https://github.com/legalize-dev/legalize-be/tree/da37dfb18b17b06f8f8dc74c0d724cca22292bee) | `da37dfb18b17b06f8f8dc74c0d724cca22292bee` | 17,743 | 17,743 |
| [OpenJusticeBE](https://github.com/openjusticebe/be_laws_fr/tree/8818eb544dc38f2d1d8200fc1cf0907d4ea2953f) | `8818eb544dc38f2d1d8200fc1cf0907d4ea2953f` | 116 | 115 |

Combined private immutable SQLite `tree-leads` manifest: **268,896** path rows and **251,037** unique FR keys; Hypered covers every key in the other two mirrored trees. **234,096 FR metadata keys** missing from LawCodex when comparing same NUMAC and declared language (not article identifiers). LawCodex 34,565 unique NUMAC/language keys; mirror intersections 16,941 Hypered, 16,132 Legalize, 71 OpenJustice. Duplicate real lookup 1870B30450 preserves three paths; NL lookup abstains. Manifest 40,853,504 bytes, SHA-256 `622f4aefc3be970b3ad3bead33d5c93a1c1c5a71ac79f58a7d68edf15945c008`. Whole-tree locator/article availability is explicitly NOT_INSPECTED; exact document path metadata is not confirmed law text or independent legal corroboration. OpenJustice's pinned repository is incomplete; no blanket commercial licence inferred.

## 6. Unified deterministic source research

Independent exact SQL set reconciliation across LawCodex catalog, the supplementary mirror manifest and Lexifina's declared instrument metadata yields **264,640 unique NUMAC strings across all three artifact families** (17,286 LawCodex, 251,037 other mirrors, 130,711 Lexifina; overlapping identifiers counted once). This is an identifier inventory, NOT 264,640 verified, unique currently applicable laws. Historical keys with no explicit NUMAC are not counted. No source vote or guessed match upgrades any status.

One local operator lookup command combines the pinned sources with separate results. Actual end-to-end CLI research smoke:
- `2014029352`, art 1 FR: primary NOT_FOUND, supplementary mirror DOCUMENT_LEADS and Lexifina DOCUMENT_LEAD; primary remains NOT_FOUND and registry handoff NO_HANDOFF.
- `1967101052`, art 19 FR, requested 2015-01-01 + explicit Lexifina native `code-judiciaire/art-019`: primary CANDIDATE, registry identity match, mirror document leads, native HISTORICAL_LEAD. Historical identity binding remains NOT_ESTABLISHED; no applicable edition, right or source verification certified.

See [local operator runbook](LEGAL_DISCOVERY_LOCAL_RESEARCH.md) for reproducible offline builds/lookup. Full index data and research receipts are outside the Git repository. The web signed route currently consumes the primary LawCodex catalog only; supplementary document/history lead research and registry handoff are offline operator tools, not hidden automatic source promotion or browser deployment. `be-eli-mcp` is a connector, not a bulk corpus; its publisher calls were not executed. No raw publisher scraping or new official acquisition. All mirrors remain leads, not corroborating authorities.

## 7. Local checks and next review

Final targeted offline Python suite: **174 passed, 67 subtests passed**, one installed dependency deprecation warning. Full frontend Vitest: **283 passed in 45 files**. Focused API/UI tests, Ruff, strict mypy and architecture boundary checks passed; frontend lint, TypeScript and build passed (existing bundle-size warning). No browser/live signed acceptance claimed: prior Chromium download was unavailable. No new cloud CI, PR creation, merge, deployment, database migration or paid model call in this batch.

When the user lifts the CI pause, review the cumulative five branches and run the integrated CI once. Then test real signed FR/NL browser integration with explicit approved index display configuration; separately onboard official publisher sources and historical editions through the existing rights/review/release system, and conduct the practitioner holdout. Full discovery metadata coverage must never be sold as official verified coverage.
