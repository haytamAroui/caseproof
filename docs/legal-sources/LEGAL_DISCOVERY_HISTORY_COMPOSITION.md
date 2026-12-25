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
