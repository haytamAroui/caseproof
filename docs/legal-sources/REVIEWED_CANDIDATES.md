# Preparing a local Belgian corpus candidate

This operator path produces an **unpublished candidate**, not legal approval, a current-law claim, a case pin, or a release. It sends nothing over the network. The repository's bilingual examples are synthetic; their stored original and article digests are denied by this path even when an older pack says "official". Genuine source review is required. No Belgian edition or right to reproduce publisher material is granted by this change.

## Trust boundaries and inputs

1. Obtain the publisher's language-specific bytes under the approved #298 registry. An enacting-law record, a search result, a translation, a pending capture or a PDF OCR transcription is not a reviewed consolidation. Use separate resources for FR and NL.
2. Keep a separate operator-approved, read-only object directory (files named by full SHA-256). Obtain the reviewed input plan digest **out of band**. Computing the SHA of an untrusted plan and presenting it as its own approval is not validation. Store real rights and reviewer evidence privately, never in the dossier or CI logs.
3. For each selected act, subdivision and language, give the source its own edition ID. Give the candidate a separately declared `pack_version`. Thus Book 5 and Book 8 can use different actual editions without giving two incompatible versions to the same act in the legacy citation checker. Multiple candidate editions of the same component, duplicate identifiers and collisions are refused. This mechanism never chooses a date applicable to a matter.
4. The independent inventory must list expected article IDs from a separately preserved table of contents: `schema=caseproof-reviewed-inventory-v1`, five component identity fields, `expected_articles`, `table_of_contents_sha256`, `reviewer`. Each provision must be marked `include`, `excluded`, `repealed` or `pending_review`; the last three require a bounded reason. Each article has a reviewed language-independent provision ID. A missing language appears as pending in its own inventory, never as translated content. The named subset does not imply the complete book has been checked.
5. The `caseproof-reviewed-input-v1` plan declares `pack_version` and `components`. Each component has `act,subdivision,language,edition_id,resource_id,source_uri,original_sha256,inventory_sha256,acquisition_receipt_sha256,rights_receipt_sha256,provisions`. If no article is eligible, supply null values for original, URI, acquisition and rights; do not supply a source. Each included article declares `article,provision_id,state,article_sha256,review_receipt_sha256,publication_digests`.
6. The review envelope `caseproof-reviewed-acquisition-v1` binds the identity, source URI, original digest, named reviewer, actual acquisition method, and `capture_receipt_sha256` for the #298 receipt. The `caseproof-reviewed-pack-build-rights-v1` envelope separately binds identity and bytes, the reviewer, a dated decision-evidence digest and the explicit `prepare_unpublished_candidate` authorization. This limited action cannot authorize publication, export or AI transfer. Re-evaluate current permissions for those later actions. Never infer permission from a public URL.
7. For each included article the `caseproof-reviewed-span-v1` receipt binds the five component identity fields, article, provision ID, original and derived text digests, exact Unicode start/end offsets into the original UTF-8 capture or preserved PDF layout/static HTML semantic layer, raw span digest, evidence digests, and reviewer identity. A linked original-publication object is not proof of its authority by itself; this candidate claims only `consolidation_only`. The #299 independent review must validate the source, relationship and operation before any stronger representation.
8. Do not copy acquisition dates to legal effective dates or inject parser aliases, temporal overrides or per-article source overrides into the plan. #301 owns the separate attested temporal record. If visual/layout extraction makes a footnote, a bilingual column or a repeated heading ambiguous, do not approve the span. Split or reacquire a faithfully bounded source with documented provenance, or list the article as pending.

## Operator commands

Run on a trusted host with the current operator-approved #298 registry. Pass its exact private file and independently approved SHA-256 together. The importer hashes the bounded raw bytes and parses those same bytes. It refuses mismatched pins, invalid registries and symlinked paths. The file and digest must be obtained independently of the untrusted spec/plan: a hash authenticates the selected bytes against the trusted pin, not the underlying permissions. Do not retain a stale pin after rights change. The shipped locator registry grants no operations; omitting the paired options cannot grant any. A registry lacking current store/extract permission for the exact act, subdivision and language rejects preparation. The spec supplies the corresponding original local files, preserved PDF layer where applicable and UTC acquisition timestamps. It does not choose versions in place of the plan.

```bash
uv run --locked python -m scripts.prepare_reviewed_corpus prepare \
  --spec "$CAPTURES/bundles.json" --plan "$APPROVED_PLAN" \
  --expected-plan-sha256 "$EXTERNAL_PLAN_PIN" --objects "$REVIEWED_OBJECTS" \
  --registry "$CURRENT_OPERATOR_REGISTRY" --expected-registry-sha256 "$EXTERNAL_REGISTRY_PIN" \
  --out "$NEW_PRIVATE_CANDIDATE_DIR"
uv run --locked python -m scripts.prepare_reviewed_corpus verify \
  --candidate "$NEW_PRIVATE_CANDIDATE_DIR" --trusted-manifest-sha256 "$EXTERNAL_MANIFEST_PIN"
```

Preparation requires a fresh destination and has no publishing/install command. The preparation receipt names the SHA-256 of the exact registry bytes used; the downstream reader must still check the latest approved registry and operation-specific rights before use. `candidate.pack` contains the originals: restrict it accordingly. `manifest.json` is canonical JSON with independent logical and ZIP-byte digests, opt-in component edition pins, exact per-language coverage, source offsets, missing IDs and evidence links. The manifest digest is not a digital signature or a legal approval. Never point a matter at the staging directory.

## Transport compatibility and bounded work

The stored ZIP format uses one original or PDF-layout blob per digest, deterministic timestamps/member order, independent derived article digests and a version marker. The reader also opens old ZIP_STORED packs with per-article source/layer copies. Both paths keep the 40 MiB archive limit and work and entry-count bounds; v2 rejects unreferenced members, missing blobs and wrong digests. The historical logical pack digest is unchanged when only transport layout changes. A previously frozen pack never needs rewriting.

The input, proof schemas and negative examples are executable in `tests/test_reviewed_corpus_pack.py`. Those examples describe invented classroom shapes, not Belgian law. Run that suite alongside `tests/test_belgian_corpus_pipeline.py`, `tests/test_corpus.py` and `tests/test_legal_reference_adversarial.py`. No official source, operational rights claim, commercial readiness, benchmark score or real legal validation follows from green synthetic tests.

Static HTML support is deliberately narrow: one language-tagged main, UTF-8 bytes, simple semantic blocks and inline text. The importer independently derives the same layer from the unchanged original on reopening; unsupported markup, external styles, mixed language, ambiguous columns, active or hidden content are quarantined. No claim is made about support for a live publisher page until an approved capture actually passes. For plain-text imports the capture receipt must say text/plain; HTML may not masquerade as plain text.


## Integrated checks, not publication
For a matter-scoped review, `bind_reviewed_candidate` opens the candidate by
its independently approved manifest digest and matches the dated catalogue to
its logical pack. Every included provision must name an exact reviewed
resource, and its operation rights (store, extract, display) must still hold.
Every temporal interval must match the act, subdivision, language, edition,
article, exact original and derived text, and a publication receipt expressly
listed for that provision. A missing publication, future review, wrong
subdivision, or revoked use right refuses selection. A correction cannot
silently relabel an earlier edition. A scoped reviewed publication is evidence
for the recorded relation, not a conclusion that this law governs this case.

The release service must **separately authorize** selection before supplying
`released_selection_for` to the ordinary signed workbench. No release adapter
or real publisher authorization is installed by this batch. The packaged
fixture lane requires both `CASEPROOF_SUPABASE_PROFILE=disposable-test`
(with its explicit non-DEV target) and `CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE=synthetic-only`.
Its allowed fixture identifiers are restricted to synthetic URNs and the
reserved fixture.invalid test namespace; reports label it as fictitious.
The switch is rejected for development, staging and pilot. Existing offline
file readers remain available; they do not activate any legal source.

Run locally (synthetic only): `uv run --locked pytest -q
tests/test_source_acquisition_to_candidate.py tests/test_edition_resolution.py`.
The bilingual handoff exercises acquisition, candidate reopening, reviewed
publication evidence and operation rights, dated selection, and the actual
dossier snapshot/contract with an in-memory store. It is not a live signing,
database, real publisher, or lawyer approval test.
