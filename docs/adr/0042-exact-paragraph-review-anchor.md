# ADR 0042 - Exact paragraph locators before any durable paragraph review

**Status:** Bounded inspection route implemented as a local candidate. No review write, approval authority or deployment.
Companion to [ADR 0040](0040-version-bound-claim-review.md).

The roster is independent of candidate detection. A preview is not an anchor:
blank rows can precede a target, repeated text is common and the preview truncates
long paragraphs. A future scoped attestation needs the exact draft version,
original-byte digest, snapshot, Word part, roster ordinal, complete derived text
digest and extraction profile. The offline resolver reopens the same bounded
DOCX and independently verifies its simple body structure and roster parity.
It returns metadata only. Clipping is not ignored or taken as human inspection.

This first candidate resolver excludes tables, fields, hidden text, unresolved
revisions, structured objects and other Word stories. Leaving unsupported parts
unassessed is intentional. A successful locator says nothing about a document's
completeness, visibility in Word (including inherited styles), or legal substance. It cannot itself be submitted as a receipt.

Future product work must pin a trusted server-verified snapshot and the authenticated
matter, distinguish a lawyer-confirmed no-assertion paragraph from machine silence,
and derive incomplete paragraph state from unresolved material claims. A write must
share the matter lock, grant/currentness checks and auditable attestation boundary
in ADR 0040. Snapshot or draft change invalidates prior eligibility even if the
visible text survives. No change to release or export completeness before a
separate reviewed design and signed acceptance.

### Unmounted triage policy

A proposed human paragraph disposition is either `no_material_assertion`
or `claim_review_required`. The latter cannot complete the underlying
assertion review. No row, a machine miss, a blank paragraph and an unknown
locator are not affirmative decisions. The policy records no prose and does
not add semantic support, release approval or paragraph-coverage counts.

The draft planner accepts only exact matter, organization, snapshot, Word
version, source digest, paragraph and extraction profile matches. The frozen
snapshot identity includes the source universe. A same-matter snapshot
change requires fresh review, even when the Word bytes did not change.
Another tenant, matter, or paragraph is not a comparable read. In a future
transaction the app must prove grants and currentness before returning an
idempotent retry; same-request conflicting input must never append a record.

This is a deterministic application policy evaluated with synthetic Word
anchors, not a transaction implementation or signed evidence. A review of
the trusted authority, locking, restricted persistence and real disposable
concurrency is still required. Do not mount this policy as a grant or expose
its records in an immutable export until those dependencies are proven.

### Disposable transaction rehearsal

The test-only SQLite fixture uses real DOCX originals and two independent
connections to serialize a decision and a simulated exhibit replacement.
It reopens the database cold to verify that an old decision remains
historical without being accepted against the new snapshot, even when Word
bytes are unchanged. It also checks denial before a retry after grant
revocation, conflicting reuse of the request ID, and atomic rollback when
audit insertion fails. This fixture uses modeled grants and a synthetic
snapshot hash. It does not validate Postgres/Supabase permissions, actual
replacement, signed grant handling, or a deployable write boundary.

### Candidate frozen trace and remaining acceptance

The unmounted trace projection emits only a snapshot identity and counts
for an explicitly selected set of verified anchors. It rejects mixed
scope, duplicate or stale records, and unavailable reads. A row absent
from a complete, authorized selection read is not a paragraph reviewed
without an assertion. The trace never emits actor IDs, paragraph text,
paragraph hashes or per-paragraph locators and does not qualify as claim
support, document-wide coverage or release clearance. The SQLite
rehearsal checks the same trace after a cold read and refuses to transfer
an old decision to the replacement snapshot. No existing export reads it.

For signed acceptance, first agree on who may attest an exact anchor
and how the transaction verifies that authority. Extend the disposable
dossier checks in `scripts/verify_dossier_disposable.py` for actual
PostgreSQL locking and rollback, but keep its injected JWT claims
classified as policy tests. Separately run an authenticated end-to-end
test with ephemeral identities against isolated auth and storage. It
must exercise revocation, unauthorized scope, both commit orders and
immutable historical readback, proving writer/reader permissions
separately. The lightweight signed composition rig substitutes its
transport and is a regression aid, not that acceptance result.


### Read-only inspection in the signed workspace

The current dossier can reopen one simple main-body paragraph from the
exact preserved Word bytes on demand. The endpoint trusts neither a client
preview nor a client locator hash as approval. It checks the signed snapshot,
manifest and processing grant before reading only the draft, matches byte
length and digest, reconstructs the ordinal, and rechecks scope and
confirmation before returning bounded complete derived text. Blank, truncated
or unsupported passages return unavailable rather than a partial “full”
paragraph. The UI distinguishes the extract from a Word rendering and never
records a decision. A scope mismatch in the browser discards the response.

The local HTTP regression uses real Word bytes and verifies the server
receipt; its Auth/Storage are synthetic transports. The protected signed
acceptance harness now includes real-account checks for cold reopen, stale
confirmation, denied users and revocation when run in authorized development.
It has not been run as part of this local change. The write and export
requirements above remain open.

### Read-only wording comparison on recheck

On explicit request, compare full, bounded simple main-body text from the
authorized historic and current drafts. Reopen exact draft bytes only; refuse
incomplete/unsupported bodies, excessive paragraphs and changed current
scope. Display at most twelve unmatched excerpts per side and the complete
counts within that supported scope. Match literal text across reordered
positions with occurrence counts; a sample ordinal does not identify which
copy of repeated wording changed. A reformulation can appear on both sides.
This is not a finding of withdrawal, materiality, claim equivalence or
approval. Historical processing rights are checked independently of the
current bundle and no prior decision transfers.
