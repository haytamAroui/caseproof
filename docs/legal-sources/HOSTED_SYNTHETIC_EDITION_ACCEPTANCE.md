# Hosted DEV acceptance: synthetic historical statute editions

**Scope:** Exercise the production-shaped signed **API** against the real, isolated `caseproof-dev` Auth, Storage, and PostgreSQL services. The FastAPI/signer/OCR processes run on the protected GitHub runner. This is not a public-site deployment, a browser UX test, an accuracy benchmark, or approval of Belgian law. Model dispatch is disabled. Neither original Gazette files nor client materials are inputs.

A historical *dossier* run (PR174) isn't a historical *statute edition* run. This manually dispatched test creates one short-lived matter per language, under the parent fixture harness. It binds that matter only to two **invented** Book 8 fixture editions (“red” in 2020 and “blue” in 2024). The DOCX quotes the older passage for a date in 2022. The local fixture's publication PDF is synthetic placeholder material; opening it proves artifact linkage, not legal content.

## Operator steps

1. Review and merge this driver on `main`. Apply and independently verify approved migration `20261223140000_caseproof_reviewed_edition_choices.sql` on DEV **only**.
2. On GitHub verify the current `main` SHA and check for an existing `dev-edition.yml` workflow run before launching. Use that result if it already covers the desired commit; do not dispatch a second job for it.
3. Run **Protected FR then NL synthetic legal edition acceptance** once from `main`. No project, case ID, account, corpus path, document, or provider option is accepted. The only configured environment is protected `caseproof-dev` (project `ldwmocpxwskvhoojndrd`, original storage bucket `caseproof-originals-dev`). The three necessary protected secrets are the DEV auth-admin and publishable keys, and an independent DEV receipt-signing secret. Do not copy their values to logs.

Each language must show one `DEV_EDITION_SIGNED_RESULT` followed by `ZERO_RESIDUAL_VERIFIED` before proceeding. The allowlisted evidence has commit, language, review parent/child hashes, edition request and signed-release IDs, and exact original DOCX, signed DOCX and publication hashes. Preserve both result lines **and** successful teardown evidence. A failed stage or missing marker is not a pass and should be diagnosed before relaunch.

## What must actually match

- The parent verdict is `edition_choice_required`. A signed reviewer selects the 2020 edition via `POST /v2/matters/{case}/briefs/{brief}/dossier/snapshots/{parent}/legal-edition-choices` with `If-Match: snapshot_id:{parent}`. Identical request replay must return the same child. The parent's frozen route must remain undecided.
- The selected child must show the expected older source digest, not only the article ID. Applicability remains `human_review_required`. The freshly downloaded publication PDF's SHA-256 must equal the signed route's approved synthetic publication metadata.
- The ungranted and foreign synthetic accounts must first be refused the edition choice, leaving the same parent. The actual choice and exported projection must name the signed reviewer and the same request, reference, edition, catalog and parent.
- A generated synthetic reviewer records a qualified decision on that exact child. This fixture has precisely one detected finding. Once it is reviewed the release must attest `complete_review` for that finding; it does not certify legal applicability, dossier-wide claim coverage or a human legal approval. The downloaded DOCX, not a preview, must reopen, name the 2020 edition and say it is not legal authority. Its SHA-256 must match the release manifest. The server-side verifier checks the receipt, source DOCX hash, matter/brief/release/child IDs, review request IDs and statutory evidence projection. The original source DOCX and annotated output are **not expected to share a hash**.
- Exact signed hashes are generated per run because the matter, revision and requests are unique; no fixed golden signed hash is evidence for a new run.

The wrapper journals newly created run ownership before using DEV resources. On exit it removes only run-owned fixtures and verifies emptiness; the workflow's always-run finalizer retries scoped cleanup for recorded run IDs on interruption. The edition-choice rows cascade with the step's synthetic matter. No installation, migration, production mutation or paid provider call is part of this test.
