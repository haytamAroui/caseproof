# Stage 4 — Research-only historical discovery and explicit composition

Signed, revision-bound Word discovery derives an exact current mirror identity (act, NUMAC, subdivision, language, article and document digest), not a lawyer-selected edition. The explicit applicable-date cue comes from Stage 3. A separately reviewed, checksum-pinned technical crosswalk maps that exact identity to a source-native Lexifina key. The existing NativeHistoryIndex selects the source-native version or an explicit reason for abstention. Independent exact record display policy and current signed rights gate are rechecked before serialization. The UI distinguishes a historical research lead, mapping provenance, mirror baseline/later change and no-lead reasons. No source body or historical candidate authorizes a verified article, legal support, corpus publication or signed release.

## Operator-only configuration (disabled by default)

Use protected, absolute, immutable local artifact paths and out-of-band trusted digests. Nothing is downloaded or approved by these settings. Configure all four catalog values as a unit:

- `CASEPROOF_LEGAL_DISCOVERY_CATALOG_PATH`
- `CASEPROOF_LEGAL_DISCOVERY_CATALOG_SHA256`
- `CASEPROOF_LEGAL_DISCOVERY_DISPLAY_POLICY_PATH`
- `CASEPROOF_LEGAL_DISCOVERY_DISPLAY_POLICY_SHA256`

For history, additionally configure all four:

- `CASEPROOF_LEGAL_DISCOVERY_HISTORY_PATH`
- `CASEPROOF_LEGAL_DISCOVERY_HISTORY_SHA256`
- `CASEPROOF_LEGAL_DISCOVERY_MAPPING_PATH`
- `CASEPROOF_LEGAL_DISCOVERY_MAPPING_SHA256`

The mapping schema is `caseproof-reviewed-historical-research-mapping-v1`, with operator-reviewed scope `reviewed_research_identity_only`; local-acceptance-only mapping fixtures are refused by normal composition. Source registry match does NOT grant permission. The separately operator-reviewed **metadata-display-only** policy JSON uses this shape (placeholder example, not a rights grant):

```json
{
  "schema": "caseproof-discovery-display-policy-v1",
  "scope": "reviewed_metadata_display_only",
  "catalog_sha256": "<catalog SHA256>",
  "history_sha256": "<history SHA256 or null for catalog-only>",
  "mapping_sha256": "<mapping SHA256 or null for catalog-only>",
  "expires_on": "YYYY-MM-DD",
  "records": [
    {"numac": "<exact NUMAC>", "language": "fr", "blob_sha256": "<exact blob SHA256>", "review_id": "<actual operator review receipt>"}
  ],
  "history_mappings": [
    {"review_id": "<actual technical mapping review receipt>", "evidence_sha256": "<review evidence SHA256>"}
  ]
}
```

For catalog-only use JSON null for history/mapping digests and an empty historical list. Real operator authorization is required for displayed metadata; do not generate fake review identifiers or promote fixtures. Each policy entry is bound to the exact candidate or mapping; file replacement/deletion/expiry denies display until explicitly reviewed reload. An unconfigured or invalid pair cannot become enabled via a request parameter. Packaged/dev compositions pass the ports only with signed storage and rights infrastructure.

## Limits

Local acceptance mappings demonstrate technical identity, not lawyer approvals; normal app startup refuses the local-only mapping scope. Other history candidates are not installed as production mappings. A source-native reported date can be an observation baseline or a later recorded amendment, not an actual legal commencement date. The independent manual official-source audit remains 11/20 strict combined matches. Example Dutch official locator correction inspected manually: NUMAC 2013O29545, `language=nl&lg_txt=n&numac_search=2013O29545`. An unavailable pinned ELI remains unavailable; never automatically synthesize a legacy official link or silently substitute a French source. Actual text, applicable edition, reuse rights and reviewed release remain separate.

Packaged-composition regressions must also run on the full checkout at the approved CI gate. No production authorization, deployment, migration, official acquisition, or paid AI calls are part of this batch.

## Optional official publication links for a missing indexed article

The packaged ASGI factory and signed development factory use the **same**
`legal_discovery_research_ports` loader. Catalog-only installations behave as
before. A lookup can still return no candidate when a separately scoped
research link is available. The link is a place to investigate, not an article,
a legal opinion, or evidence that the quoted wording applies on a given date.

**Operator setup, not an installation performed by this change:**

1. Keep the four existing catalog/display-policy settings above. In protected
   storage **outside the application checkout**, install a bounded, reviewed
   metadata manifest and a **separate** per-link display policy; mount both
   read-only to the API service. Never use a document uploaded by a dossier
   user, URLs, test fixtures or repository proposals as policy. The digests
   must be distributed separately by the operator who reviewed the exact
   bytes; hashing an untrusted file does not authorize anything.
2. All four settings are required as a unit (no request, UI or default
   override): `CASEPROOF_LEGAL_DISCOVERY_RESEARCH_LOCATORS_PATH`,
   `CASEPROOF_LEGAL_DISCOVERY_RESEARCH_LOCATORS_SHA256`,
   `CASEPROOF_LEGAL_DISCOVERY_LOCATOR_POLICY_PATH`,
   `CASEPROOF_LEGAL_DISCOVERY_LOCATOR_POLICY_SHA256`. Missing or
   inconsistent explicit settings fail startup. The metadata manifest
   binds the exact pinned catalog. History is still optional and separately
   controlled. No official text or PDF is acquired, cached, published or
   transmitted by this feature.
3. The second JSON document has schema
   `caseproof-discovery-locator-display-policy-v1`, scope
   `reviewed_locator_links_only`, exact `catalog_sha256` and
   `locator_sha256`, UTC date bounds `valid_from` and `expires_on` (inclusive,
   no more than 366 days apart), and `grants` (at most 4,096). Each grant
   names the **exact** `record_sha256` (canonical digest of all selector,
   witness, temporal scope and link fields), `role`, `url`, and the
   operator's actual `review_id`. No wildcard or grant inferred from a
   source record. An empty list authorizes no links. Out-of-manifest or
   duplicate grants are invalid. No grant file or reviewer credentials are
   provided by CaseProof.
4. Removing, replacing or changing either the locator manifest or its policy,
   revoking the catalog display policy, or the end of validity denies links.
   A changed, independently reviewed bundle requires explicit new pins and a
   restart. The signed user's dossier rights and actual revision must still
   pass. A locator has no path to a verified corpus, model, lawyer decision,
   or export approval.

**Production boundary:** test/demo approvals are not publisher permissions.
A link policy does not settle rights for downloading, quoting, caching or
exporting law; each operation needs its own authority. It does not certify
that Justel is current, that an historical version applies or that an
amendment resolves a particular case. Release to firms still requires
official comparisons, reviewed time/transition mappings and a signed FR/NL
workflow on real authorized data for the intended coverage. Unsupported
acts, dates, languages and article subdivisions must remain explicit.

### Optional packaged-container wiring

The stock Compose file deliberately does not inherit these host variables.
`docker/compose.legal-discovery.json` is an explicit Compose overlay
(JSON is valid YAML); it does not change the default stack. With actual
reviewed artifacts and two dedicated operator-owned directories, set
`CASEPROOF_RESEARCH_ARTIFACTS_DIR` (absolute directory containing only
`catalog.sqlite`, `locators.json`) and `CASEPROOF_RESEARCH_POLICIES_DIR`
(separate absolute directory containing only `catalog-display.json`,
`locator-display.json`). Do not mount a home directory, client repository,
dossier store or secret directory. The API reads both mounts, cannot write
either, and receives all four independently reviewed SHA-256 pins. No files
are mounted into the proxy, OCR service or write authorizer. A missing
directory or unset pin must fail rather than creating storage or enabling
unprotected operation. This overlay enables **locator discovery, not
historical research**; the latter still requires its separately reviewed
history configuration.

With the normal signed deployment variables already provided, an operator
can validate the combined Compose configuration without displaying its
secret values or starting any services:

```sh
docker compose -f docker/docker-compose.prod.yml -f docker/compose.legal-discovery.json config --quiet
```

This command checks Compose configuration only; it does not validate legal
sources or replace acceptance through the signed workflow.
