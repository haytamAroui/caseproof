# Acquire one Belgian public legislative resource

Use from the repository root. This is separate from case intake. Never put a case identifier, client name, quote, document upload or provider key into registry fields, URLs or this command. No provider, Supabase or web account is necessary.

1. Inspect the built-in inventory without network access:

       python -m scripts.acquire_belgian_sources inspect-registry

2. Before capture, have the responsible operator document the exact resource, representation, operation(s), access method and scope, and the legal or contractual basis, in a **trusted operator copy** of [registry.v1.json](registry.v1.json) conforming to [registry.schema.json](registry.schema.json). Do not use a supplied dossier file as the registry. A private operator directory is required. The distributed records have verified locator metadata but **no standing grants** for the mixed publisher HTML. Obtaining approval for a particular bounded capture is not authorization for bulk copying. A refusal with the standard registry is expected.

3. To import a legally held publisher capture into private quarantine without connecting to any service:

       python -m scripts.acquire_belgian_sources --registry operator-registry.json import-local --resource be.civil.book8.fr.justel --input public-statute.html --out private-quarantine

   Raw HTML or publisher text with the original title, number, language and table-of-contents header is needed. A bare quoted article is not an issuer-labelled document. Local import requires current store + extract permission; original HTTPS provenance is **not** inferred.

4. For an individually authorized HTTPS acquisition, use the same registry and replace the subcommand:

       python -m scripts.acquire_belgian_sources --registry operator-registry.json fetch-one --resource be.civil.book8.fr.justel --out private-quarantine

   This additionally requires acquire permission. Only allowlisted HTTPS locations are reachable; no URL argument, cookies, automatic redirects to unreviewed locations, retries, bulk loop, or proxy credentials. Limits: 8 MiB, 15-second deadline checked between reads, bounded socket timeout, at most four approved locations including the initial URL. Receiving a 429 writes a diagnostic (including Retry-After when valid); handle it manually and respect the publisher. Do not retry access refusals by another route.

5. Read the one-line receipt. Exit 2 denotes a refusal/failure; the normal success is `identity_matched_pending_review`, never approval. Each run stores a new acquisition receipt and, only for matching content, the immutable-by-name original at `objects/<sha256>`. Keep the entire private quarantine outside the pack library, public folders, git and CI artifacts. Filesystem ACLs and retention are the operator's responsibility. Existing bytes are compared before reusing a digest address. If an interrupted local write is detected, quarantine it and re-acquire under the normal independent rights checks; never overwrite it to force success.

6. A trusted downstream reviewer must bind the actual bytes to source ID, language, edition, subdivision, rights and review scope. Do not treat a user-supplied receipt or a local import as proof of publication. A receipt is not a legal article, a signing certificate, an approval of OCR accuracy, a grant of rights or evidence of applicability on a date.

Tests: `python -m pytest -q tests/test_public_legal_source_acquisition.py tests/test_belgian_corpus_pipeline.py`. Network tests use a local fake publisher; they are not live publisher acceptance. Policy rationale, primary references and corrected locators: [ADR 0047](../adr/0047-belgian-public-source-intake.md).
