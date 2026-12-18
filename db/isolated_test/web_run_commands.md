# Isolated Web run: exact commands

Run only after the verified isolated ref and its keys are handed over. Nothing here targets
the shared dev project, and the boot check below refuses a key that names another project.

## 1. Install the schema

Apply `supabase/migrations` in filename order with the Supabase CLI against the isolated
project, then the one generated test-only file:

    psql "$ISOLATED_DB_URL" -v ON_ERROR_STOP=1 -f db/isolated_test/020_document_edit_schema.sql

Prove the eight signed-route RPCs are present before pointing a browser at it:

    uv run python -m apps.api.isolated_schema_check --dsn "$ISOLATED_DB_URL"

Expect `ISOLATED_SCHEMA_COMPLETE`. `ISOLATED_SCHEMA_INCOMPLETE` lists what is missing and
exits non-zero.

## 2. Create the two accounts and the grant

Two GoTrue users in the isolated project: the designated reviewer and the second account.
Then the reviewer only, per `acceptance_criteria.md`:

    -- org membership: the precondition the RPC guard checks
    update caseproof.organization_members
       set actions = array['case:read','evidence:read','finding:write','review:request','draft:edit']
     where org_id = :org and user_id = :reviewer;

    -- the matter grant: this is what confines the authority to the named fictional case
    insert into caseproof._m1_matter_grants
      (org_id, case_id, user_id, active, role, permissions)
    values
      (:org, :fictional_case, :reviewer, true, 'reviewer',
       array['case:read','evidence:read','evidence:upload','draft:check','review:request','draft:edit']);

The second account gets neither row change. It keeps its own ordinary membership.

## 3. Start the API

    export CASEPROOF_ISOLATED_TESTS=YES
    export CASEPROOF_ISOLATED_PROJECT_REF=<20-char isolated ref>
    export CASEPROOF_DEV_PUBLISHABLE_KEY=<isolated publishable key>
    export CASEPROOF_DEV_AUTH_ADMIN_KEY=<isolated secret key>      # server-side only, never in the bundle
    export CASEPROOF_RECEIPT_HMAC_SECRET=<fresh 32-byte hex>
    export CASEPROOF_LEGAL_CORPUS_BY_CASE='{"<fr-case-id>": "/srv/packs/fr", "<nl-case-id>": "/srv/packs/nl"}'
    uv run uvicorn apps.api.dev_live_entry:app --host 127.0.0.1 --port 8000

Boot fails closed if the ref is missing, if the flag is missing, if the ref is the shared dev
ref, if the ref is not 20 lowercase alphanumerics, or if a JWT-shaped key names a different
project. An opaque `sb_publishable_` key carries no readable ref and is not checked.

## 4. Start the Web app

    cd frontend && npm ci && npm run dev        # http://127.0.0.1:5173

Vite proxies `/v2` to `http://127.0.0.1:8000`. Sign in through the UI with the reviewer
account, never with a service key.

## 5. The walkthrough, once per dossier

FR first (`Conclusions.docx`, `Piece-01.pdf`, `Piece-02.pdf`, `Bordereau.txt`), then NL
(`Conclusies.docx`, `Stuk-01.pdf`, `Stuk-02.pdf`, `Inventaris.txt`). For each, in the browser:

1. import the dossier and confirm the intake inventory shows four sources;
2. open the report and confirm the page findings render: a citation absent from the cited PDF
   page but located on another page says so, and a PDF with no readable text says
   `exhibit_pdf_text_unavailable_check_impossible`, not "not found";
3. correct the Word document, reimport, and confirm a new immutable version appears with the
   same brief id and the page finding flips to the cited page;
4. save the reviewer decision, then change the exhibit and confirm the decision is reported
   stale (`review stale after exhibit change`), not silently kept;
5. request the signed export for the correct revision and role, and keep the artefact;
6. sign in as the second account and confirm the same case denies review, correction and
   export with `42501`.

Capture, per dossier: the import inventory, the page finding before and after correction, the
decision state before and after the exhibit change, the signed export artefact, and the
second-account refusal.

## 3b. Chosen legal corpus, per matter

`CASEPROOF_LEGAL_CORPUS_BY_CASE` is the only thing that gives a Web matter a legal corpus. It is a
JSON object mapping a case id to a local corpus directory, read when the process starts. There is no
default, no "latest" and no network lookup: a matter that is not listed has no corpus.

Each directory is a pinned pack: `corpus-manifest.toml` declares every article with its act, article
number, language, version, `source_uri`, acquisition date and text digest, and `act-aliases.toml`
declares the parser-code aliases and the version chosen per act. Validate a pack before pointing at
it with `uv run --locked python -m scripts.local_legal_corpus prepare --corpus <dir> --output <zip>`,
which loads it through the same ingestion path and reports its digest.

Real legal text is never committed to this repository. Keep packs outside it, and keep their
provenance with them (the official publication URI and the version label read from the page header,
for example a Justel capture named `justel-capture-<date>-update-<date>`). The manifest declares an
edition; it never claims applicability or currency.

Truthful states, all exercised by `tests/test_web_legal_corpus_binding.py`:

- a matter not listed: the legal screen says "No corpus is chosen for this matter. No article can be
  found, so nothing is marked as found", the run carries no legal observations, and the offline legal
  pack export answers 409 `chosen_corpus_unavailable`;
- a quotation that occurs verbatim in the chosen article: PASS, with the article's version, source URI
  and text digest on the row; a quotation that does not: FAIL;
- an edition the pack does not contain: UNDETERMINED `requested_version_absent_from_chosen_corpus`,
  never a silent substitution.

The Web intake creates the case id, so the order is: import the dossier, read the matter's case id,
add it to the map, restart the API, then run the check. A pack changed under a running process is not
picked up; restart again after any change.

## What this does not do

No hosted apply happens until the ref and keys are handed over. Nothing here writes to the
shared dev project, and no command in this file bypasses a guard.

One behaviour to expect while walking through: a refused dossier read (403 or 404 on a `/v2/matters/`
request that is not one of the documented recovery, export or editor boundaries) ends the browser
session and returns the UI to the sign-in page. That is the masked-resource rule, not an expiry, so
check the API log for the refusal before signing in again.
