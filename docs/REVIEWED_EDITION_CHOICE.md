# Selecting a reviewed statutory edition

When a dated provision has exactly one independently approved historical edition, but the matter's selected corpus version is different, the dossier can offer that edition. It does **not** choose the edition automatically or decide the legal applicability of a date. Missing evidence, multiple candidates, uncertain dates, corpus-pack changes and unavailable rights require review, not substitution.

**Reviewer action.** The current report shows the offered identifier and the date taken from the draft. A signed-in, authorized reviewer explicitly chooses it. Only that occurrence is rechecked against the approved article text. This can still produce a failed quotation or an unresolved finding. Other occurrences, Word content and older signed results do not change. The new snapshot must be reviewed separately; earlier sign-offs and AI opinions are not inherited. Historical snapshots have no selection control.

**HTTP contract.** POST `/v2/matters/{case}/briefs/{brief}/dossier/snapshots/{parent}/legal-edition-choices` with the signed bearer, `If-Match: snapshot_id:{parent}` and an opaque UUID `request_id`. The JSON body contains `request_id`, `reference_id`, `catalog_sha256` and `edition_id`. No client path, document bytes, full text, actor identity or asserted verdict is accepted. A successful response contains the same identifiers, the server-resolved actor and the parent and child snapshot hashes. Do not retry with a different request ID after a possibly successful response. Conflicting choices require reloading current state; revoked reviewer rights never turn into a successful replay.

**Persistence.** The private journal, parent-to-child transition and signed snapshot insert are committed in the same PostgreSQL transaction (migration `20261223140000_caseproof_reviewed_edition_choices.sql`). One current lineage per Word/source revision is enforced under a matter lock; snapshot bytes remain immutable. The private write-authorizer supports one new typed operation only. Supabase authenticated clients cannot directly execute the privileged commit RPC or access the ledger table. Source rights, current Word, pack/catalog pins and actor privileges are checked again. A new Word/source revision is a different verification scope and does not inherit the choice. This operation does not authorize an external model call.

**Local validation.** `tests/test_reviewed_edition_choice.py` exercises the HTTP endpoint and isolated authorizer. `tests/test_reviewed_edition_postgres.py` requires a purpose-built disposable Unix-socket cluster and refuses a remote database. It covers authorization, retries, rollback, immutable snapshots and a real two-connection race. `frontend/tests/reviewed-edition-choice.spec.ts` exercises explicit selection and child navigation in French and Dutch with a synthetic HTTP transport. Neither a live migration nor a production rollout is implied by these tests.

### New release versus a file already signed

For a new signed release, preview, or unsigned export, require the exact active matter release, reviewed manifest and logical pack. If the check used a dated catalogue, its digest must still be the approved one, whether a lawyer chose an edition or the deterministic resolver matched it automatically. A catalogue correction requires a new check and review; no silent substitution.

For a file already signed, the verified, matter-scoped manifest names the frozen release. Re-pinning the matter alone does not destroy that file: the exact old release must still be published, separately approved, and permitted for citation export in that matter **today**. Historical retrieval may describe a superseded catalogue but cannot sign it as current law. Removing the matter, withdrawing the old release or revoking the source grant denies access. Older signed manifests without a top-level release pin may use an unambiguous per-row release ID; if neither was recorded, only a matching current release is usable, never a guessed historical release.

### Reproducing the two-era signed workflow locally

Run from the repository root, without a publisher API key, real matter, production signing service or network:
```sh
uv run --locked pytest -q tests/test_signed_multiera_workflow.py tests/test_historical_statutory_export.py
```

For each language the first test builds independent synthetic FR and NL source objects from two editions, installs their independently pinned synthetic operator release, and checks a real Word paragraph naming a historical date. The signed API routes create an immutable child only on explicit choice, return the actual approved issue PDF, record a separate reviewer decision, and issue and download a real DOCX. The test reopens the bytes and verifies the manifest against the same source, selected edition, reviewer decision and child snapshot. Withdrawal of citation permission must hide the signed file without rewriting the report.

The SQLite operator ledger, source/edition parsers, signed scope/receipt checks, Word and PDF formats, API handlers and artifact verification run locally. Identity, document Storage and the application SQL write transport are disposable fixtures; these tests do **not** prove hosted authentication, production publication permissions, the content of Belgian law or real lawyer approval. Use the independent PostgreSQL tests for SQL scope/transaction checks, and an authorized DEV scenario before making a hosted end-to-end claim.

### Reproduce the 84-migration database regression

From the repository root, as a normal Linux/WSL user with PostgreSQL server tools and `pgcrypto` installed locally and the project test dependencies (including `psycopg`) available:

```sh
python -m scripts.run_reviewed_edition_postgres
```

This creates a private, temporary PostgreSQL cluster listening **only on its own Unix socket**, loads the synthetic Auth/Storage bootstrap, compares the 84 version receipts against the exact tracked filename order, and runs all six non-skipped PostgreSQL choice/release and signed geometry tests. It checks SQL privileges, transaction rollback, a real two-reviewer race, and the continued validity of a signed file after an edition change, and exact signed geometry order, scope, PROCESS rights, payload integrity and budget behavior. It stops and removes the private cluster before reporting success. It does not use a DSN, existing database, application secrets, Supabase cloud, the paid AI service, or client files. A changed migration inventory requires deliberate review; this is not a Supabase upgrade test.

If PostgreSQL is not on `PATH`, provide `--pg-bindir /path/to/postgresql/bin`; for an unpacked local installation, `--pg-libdir /path/to/its/libraries` is optional. The runner was exercised on local PostgreSQL 16.16.
