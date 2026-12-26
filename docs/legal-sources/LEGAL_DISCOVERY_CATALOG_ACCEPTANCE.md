# Expanded catalog: engineering evidence

The earlier 50-case synthetic index test used fabricated old-code article-to-document
**associations**. Some synthetic document identifiers happened to exist in the real
mirror. Those old fixture associations are not law and remain isolated by
`synthetic:test` provenance; their frozen digest is unchanged.

This separate acceptance fixture pins 52 FR/NL discovery queries and independently
inspected metadata expectations from LawCodex/be at commit
`cbfb9da3336b0360cd663b8aadecefabd950ef4e`, retrieval snapshot 2026-10-15.
Expected responses were finalized before lookup. Independent preflight found
sole escaped repeal tombstones in both languages of CoBAT 4/1 and old Civil Code
1134, changing four provisional positives to intended abstentions. A non-tombstone
old-code dated pair was added. The provisional SHA-256
`a5e4727077dded643ab01df6fc324d7dc52640ac4083e6e008bae919cb9c3849` is retained
in the fixture. The final expected-outcome pin is
`b079339ae1d3cfde31fc206b8501ceaabdd790fdc9029658296c3b73c9eeee96`.
No actual lookup output was used to change the labels. For each of 34 expected candidates,
the fixture records the path, blob SHA-256, Git blob object ID, exact article
marker location, title, source identity and dates. It includes constitutional
law, criminal law, economic and company codes, taxation, Flemish and Walloon
codes, Brussels planning and a separate regional ordinance, employment,
nationality, a federal royal decree, property, inheritance, tort, civil special
contracts, procedure, and explicitly old Civil Code. Cases include article
formats with Roman segments, colon, slash, letter prefix and multiple dots.
The 18 expected abstentions cover repealed article tombstones, missing articles and document identities,
duplicate identity paths, unavailable requested language, foreign jurisdiction,
conflicting explicit identity, and old/new ambiguity. Some positive cases ask
for a date preceding the mirror's legislation: finding a current document's
identity must NEVER establish that historical edition.

Only metadata and marker line numbers are retained. The fixture does not contain
law text, extracted claims, reviewer decisions, or a representation of legal
applicability. Its expectations are developer-inspected, NOT an independent
lawyer holdout, authenticated legal publication, or proof of reuse permission.

Run explicitly against an authorized operator-generated immutable catalog:

```sh
uv run --locked python -m scripts.run_legal_discovery_catalog_benchmark \
  --catalog /path/catalog.sqlite --sha256 <operator-build-sha256> \
  --include-aliases --rebuild /path/second-independent-build.sqlite \
  --output /tmp/catalog-engineering-report.json
uv run --locked pytest -q tests/test_legal_discovery_catalog_benchmark.py
```

The ordinary tests do not acquire a real mirror or require a large operator
catalog. They verify the frozen gold data, scoring boundary, reproducible
synthetic builds, wrong digest and byte corruption rejection, synthetic
isolation, and network abstention. The explicit acceptance reports all 52
observations, candidate recall denominators, wrong identity/language/metadata,
correct/unnecessary abstentions, authority upgrades, initial hash/open latency
and warm lookup p50/p95. A second artifact must be independent (not the same
file); both its SHA-256 and observations must match. When omitted, full rebuild
repeatability is clearly marked not tested. The separate optional 24-query
canonical-alias lane uses only already-frozen expected identities (12 FR/NL
pairs). It covers explicit newer criminal law, constitution, economic and company
codes, nationality, Civil Code Books 3/4/6/7, judicial procedure, social criminal
code and explicitly old Civil Code, without changing direct-query expectations.
No model or publisher calls occur.

A clean score on this bounded mirror sample does not establish complete Belgian
legal coverage, legal version accuracy, actual reuse rights, statutory review
accuracy, browser or signed export acceptance, or production readiness. Preserve
the independently reviewed practitioner holdout and canonical verification
separation in LEGAL_DISCOVERY_ACCEPTANCE.md.


## Local final engineering receipt — 2026-12-25

Two independently constructed immutable SQLite catalogs, from the same complete
pinned local Git object tree, produced identical bytes, identical build reports,
and identical lookup observations. Neither catalog nor source checkout is an
approved corpus or a redistributable product asset.

| Receipt | Recorded result |
| --- | --- |
| Pinned source commit | `cbfb9da3336b0360cd663b8aadecefabd950ef4e` |
| Source tree/blob manifest SHA-256 | `bc1e5b16a0c86af192936a56f7b0014226eb72ac388d6a43969d3df89e13b580` |
| Both complete catalog SHA-256 values | `62f1b5b39694497f2d3bc0662d2ec532f7beccac3b129cf033193654fa7d862b` |
| Direct fixture SHA-256 | `b079339ae1d3cfde31fc206b8501ceaabdd790fdc9029658296c3b73c9eeee96` |
| Canonical alias fixture SHA-256 (canonical JSON of alternate queries and their existing gold labels) | `a3bba60555aa067b32e220de7a4003bd039effef3684714ac21e13545318b6ce` |
| Direct metadata queries | 52/52: FR 26/26, NL 26/26 |
| Expected direct candidates / abstentions | 34/34 and 18/18 |
| Alternate canonical alias queries (not 24 additional independent citations) | 24/24 |
| Wrong identity, language, article, or required provenance | 0 |
| Incorrect authority/edition upgrades | 0 |
| Unnecessary direct abstentions | 0 |
| Wrong catalog hash | Refused |
| Direct lookup latency (local, warm p50/p95) | 0.6902 / 0.8851 ms |
| Alias lookup latency (local, warm p50/p95) | 0.4913 / 0.8965 ms |
| Initial pin verification and lookup | 60.2565 ms |
| DNS / socket connection guards during comparison | Enabled; no network calls observed |

The full importer scanned 34,639 source files (FR 17,320; NL 17,319), accepted
34,637 metadata documents (FR 17,320; NL 17,317), and quarantined two metadata
conflicts because their ELI date and document signature date disagreed. It
retained 626,103 eligible structural article-marker occurrences across 625,096
distinct document/article keys. 33,573 accepted documents have retained markers;
1,064 do not. Diagnostics report 36,372 empty or repealed labels, 19,238
unsupported structural labels, 5,178 regional-variant labels and 12 labels
outside their identified Civil Code book; 883 duplicate-active-label groups
remain ambiguous rather than being silently chosen. These counts describe the
parser's coverage of this mirror, not complete coverage of Belgian legislation.
Unknown metadata remain unknown; none of these records establishes an applicable
historical edition, authentic publication, rights clearance, or legal verdict.

No CI, PR, merge, deployed environment, production data, or model calls were
needed for this local acceptance. The independent practitioner holdout and
full product/verified source acceptance are separate gates, not claimed here.
