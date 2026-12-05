# ADR 0042 - Exact paragraph locators before any durable paragraph review

**Status:** Proposed, no route, database write, authority or deployment.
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
