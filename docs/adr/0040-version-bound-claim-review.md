# ADR 0040: Version-bound human claim review

Status: Proposed. No schema, grant, deployment or new approval authority is
authorized by this proposal. Applies to CP-05 and CP-10.

## Context

The existing dossier transaction locks the matter and checks current bundle
signature and latest confirmation before recording a Reference Review.
The application reopens the signed report by checking both its hash and server
receipt. The SQL snapshot action checks the snapshot hash and dossier metadata,
not the server receipt. Inserting a claim into snapshot JSON is therefore not
sufficient evidence authority for a new direct signed-user write. The reference
decision table is also not a valid place to represent a claim decision: its
contract assumes a reference finding and the finding's attested regions.

An identifier-based hit is only a passage to consider. The same contract number
can appear in a signed copy, a routing log and a dispute. A reviewer needs to
open the source and decide what it establishes; neither search result order nor
a matching string is a decision.

The signed evidence preview is a read-only implementation slice. It opens
only the selected exhibit and exact Word version, reconstructs the passage
from digest-verified PDF bytes, and rechecks matter scope, processing rights
and snapshot confirmation before returning. Its fingerprint is a locator
integrity value, not proof of human inspection, permission to persist, or a
durable receipt. No caller-supplied excerpt is accepted.

### Source replacement prerequisite

The current signed intake RPC, `caseproof_dev_register_bundle`, takes the
matter lock but refuses a new registration if originals already exist.
`caseproof_dossier_draft_activate` takes the same lock but only activates a
draft revision. `dossier_current_signature` excludes reserved/superseded drafts;
it does not model an active exhibit version. A stale read caused by inserting
an exhibit row in a disposable fixture is not evidence of an existing signed
exhibit replacement operation. The replacement path must atomically select the
new active exhibit under this same lock, keep the old bytes addressable for
authorized history, and feed the identical active-version set to both the
manifest and signature. Do not add a second source of source-currentness.

## Proposed boundary

Reuse the dossier lock, signed actor, matter grants, current bundle signature,
latest confirmation and audit activity. Add two distinct operations:

1. The server verifies the frozen report receipt, reopens the verified DOCX and
   exact exhibit, resolves a specific claim and PDF passage, and issues a
   narrowly scoped evidence attestation. The claim ID and offsets cannot be
   minted by a browser. An attestation is not a human decision.
2. The signed reviewer records a disposition and rationale against that
   attestation. The database derives actor and tenant from the signed session,
   locks the same matter, checks current grants/rights and recomputes current
   bundle signature and confirmation before validating the attestation and
   appending the decision and audit record together. Never use an authenticated
   caller's snapshot JSON or a bare fingerprint as authority.

Choose the attestation writer/verification transport only after a least-
privilege review. It must not grant original promotion, review submission or
general SQL/Storage permissions to the server verifier. A hash binds bytes;
it proves neither delivery of the original to the human nor that the human
understood it. Rendering stays separate from the human's explicit disposition.

## Relationships and lifecycle

```text
organization / matter
  -> frozen snapshot + confirmation -> exact draft version + claim anchor
  -> current exhibit version -> preserved PDF page + text-layer digest + span
  -> evidence attestation (scope above, plus bound signed reviewer)
  -> append-only claim decision + audit event (same transaction)
```

Retain only identifiers, digests and offsets in the attestation. Use typed
columns, composite matter-scoped parent keys, UTC DB timestamps, and a
request-ID uniqueness constraint scoped to the matter. An exact actor/input
retry returns the same result only while the scope is current. A conflicting
retry does not append another decision. The currentness check precedes the
replay response. Add a scoped read index for snapshot/claim only when the query
needs it. Use private storage for the existing originals, no direct decision
table mutation grants, and existing matter retention/hold handling. Do not mix
claim decisions into Reference Review completeness or release gates.

When an exhibit is replaced with Word unchanged, the old decision must stay
historical, marked for revalidation, and must not approve or count for the new
snapshot. The first release intentionally does not carry decisions across
snapshots; a conservative false stale is preferable to a false current decision.
If rollback is needed, disable the new route and retain audited history under
existing retention policy; do not rewrite or silently delete decisions.

## Evidence required before shipping

- FR/NL: different exhibits sharing one identifier; exact source and its
  original page are inspectable; an unchanged source supports a new deliberate
  human decision, never an automated verdict.
- Replacing the exhibit, even with identical text but changed bytes, makes the
  prior binding ineligible with unchanged Word. A new review requires a new
  attestation. With two independent disposable PostgreSQL sessions, exercise
  both orderings with the actual replacement action: replacement first rejects
  the old write; review first commits a historical receipt that loses
  currentness once the replacement commits. After reconnecting, verify both
  the visible historical receipt and the absence of a current decision.
- Signed-role integration tests cover wrong matter, revoked access, stale
  confirmation, currentness-before-replay, audit rollback and exactly-once
  retries. Mocked bearer tests alone do not satisfy the database gate.
- Independently review the choice of attestation authority and the SQL/RLS
  changes before activation. Run exact-head CI and keep migration approval,
  live signed acceptance and pilot evidence separate.

## Exhibit activation review checklist (proposed; no migration)

The pure replacement planning module is a behavioral specification. It
compares inputs and returns a candidate active set; it is not installed
authorization or a replacement action. In particular it cannot prove that
private readback is provisioned or the caller holds a signed grant.

```text
organization + matter
  -> exhibit document
       -> immutable document versions (existing original Storage mapping)
       -> one current version (proposed pointer scoped to same document)
       -> reservation (actor + request; expected active set + confirmation)
  -> immutable confirmed snapshot
  -> append-only activation and decision audit
```

- Reserve using existing signed matter and upload permissions; bytes remain
  private and ineligible for verification until upload and trusted readback
  succeed. Activation compares the parent version, full current source set,
  confirmation, complete version catalogue, and reserved digest/length. The
  old version and its bytes are not patched or deleted. Do not copy the draft
  activation's broad credential exposure into the future exhibit adapter.
- In one database transaction lock the matter first, check current signed actor
  and signed rights, verify the narrow attestation, change only that exhibit's
  active pointer and append its audit event. Reuse **one** active-source query
  for manifest, signature and rights. A new exhibit version invalidates the
  previous confirmation even if the PDF bytes or Word are identical.
- The active pointer needs one matter-scoped unique key per document and a
  composite parent reference that cannot target another document or tenant.
  Historical lookup should continue to use existing authorized exact-version
  routing, not list superseded objects as active. No direct mutation grant.
- Keep unknown outcomes reconcilable by exact request; a completed activation
  receipt may be historical, not permission to reapply it. A replacement
  audit failure must abort activation. Rollback disables the new route without
  deleting old originals, audit or decisions.
- Before implementation approval, review the attestation/activation permissions
  separately from the human decision permission. In disposable PostgreSQL,
  evaluate activated versus historical visibility, both commit orderings and
  an injected audit failure, with actual roles. The pure tests do not satisfy
  this acceptance.

### Offline issuer/verifier rehearsal (unmounted)

The candidate v1 statement binds organization, matter, reviewer, request,
confirmation, draft version/digest, server-resolved claim ID, exhibit document
and immutable version/digest, PDF page, text digest and range, and a lifetime
of at most 120 seconds. It contains no claim text, excerpt, rationale or
disposition. Its canonical bytes have a separate purpose from dossier and
export receipts. The disposable adapter uses Ed25519 so a public verifier
does not receive an issuing key. Its test key does not configure any API,
runtime, database role or shared secret.

This is not approval of a database verification mechanism. An issuer must
derive the signed actor from Auth, independently reopen the frozen report
and exact originals, re-derive the claim ID and passage, and recheck
authorization. A verifier must use a pinned issuer key (never a key supplied
by the browser), a trusted clock, and fresh matter/rights/confirmation
inputs inside the transaction. The database must independently bind the
active source set and append the decision and audit atomically. Until
reviewers approve how that is enforced, no new route may issue or accept
this statement. There is no contract for persisting an attestation from a
browser or signing caller-supplied snapshot metadata.

Tests use ephemeral keys and check separation of issuer keys, lifetime,
and mismatch or tampering of each scope/evidence field. They do not prove
key custody, database verification, actual source replacement, genuine
signed reviewer acceptance or immutable export.

### Decision and trace rehearsal (unmounted)

The candidate composition reads current authorization and evidence while
holding a transaction, before looking up an existing request. The same
request and intent can recover the original record with a fresh proof;
changing the intent is a conflict. An inconsistent current source or
confirmation prevents replay. The adapter is responsible for committing
both the decision and audit before acknowledging success.

A cold SQLite test reconnects to an append-only-by-contract fixture and
demonstrates rollback on audit failure, unchanged retry after proof
renewal, denial after loss of access, and isolation of a modeled replacement
from older decisions. The selected-snapshot trace includes the human's
passage disposition and exact exhibit locator; it excludes rationale and
actor identity. Neither a missing read nor an old-snapshot record can
become an empty or current review. It does not report legal sufficiency,
whole-document coverage, release checks, or an immutable export.

The SQLite fixture supplies modeled grants and current evidence, not actual
signed Auth, Storage, PostgreSQL locking or a real exhibit replacement.
The installed dossier export and persistence are unchanged.

### Database review packet: single active exhibit set (not installed)

The current manifest at migration 20261031234906 calls the original
manifest RPC and overlays active **draft** versions. The current-signature
function independently scans document versions and excludes reserved drafts
and their superseded parents. Appending a new exhibit version before both
consumers share one checked selection could change one side without the
other. No exhibit insert is proposed as an independent first deployment.

Candidate relationships and key review:

    cases (org_id, case_id)
      -> documents (org_id, case_id, document_id)
        -> document_versions (org_id, document_id, version_id)
        -> exhibit_head (org_id, case_id, document_id, active_version_id)
        -> exhibit_reservation (org_id, case_id, request_id, actor_id)
      -> dossier_confirmation (org_id, case_id, request_id)
      -> dossier_snapshot (org_id, case_id, snapshot_hash)
        -> claim_review (org_id, case_id, request_id)
      -> existing audit_events (same transaction)

- Add composite uniqueness only where required for a foreign key proving
  the correct document and matter. The existing tenant/version key alone
  does not prevent an active pointer from moving to another document in the
  same tenant. Confirm any additional unique index and prefix coverage on
  a disposable database before it is proposed for deployment.
- Cut over the manifest and signature together within one reviewed change.
  Both must consume one internal active-source projection with unchanged
  metadata and ordering for existing matters. No fallback to "latest
  version" if pointer data is missing or ambiguous. Historical exact
  version reads remain separately authorized and never use this projection.
- Reservation, activation, confirmation and review use the existing case
  row lock. After the lock, re-read grants, current or historical processing
  rights as appropriate, the current bundle and latest confirmation; only
  activate a previously reserved/read-back original with its distinct
  server-only purpose. Recheck the same state before returning an
  idempotent write result. Audit failure aborts all state changes.
- No direct table mutation or general bypass role for the API, verifier or
  browser. Retention and legal holds follow the existing matter lifecycle.
  Start with bounded reads by the primary keys and measure before adding
  a history index. Role/extension choice for verifying attestations inside
  the transaction remains an independent review decision.
- Preflight every existing exhibit for unambiguous active selection. Verify
  signatures and manifest parity before enabling reservations. Rollback
  disables new writes while keeping exact-version reads and old audit;
  dropping pointers while replacement versions exist is not a safe fallback.

The repository's isolated Supabase CLI profile now has an option to
exercise its existing GoTrue/Storage fixture over loopback. This is a
precursor only. It has not been run with the actual container stack on
this branch, and it does not install or exercise this database proposal.
