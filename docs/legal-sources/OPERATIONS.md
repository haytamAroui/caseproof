# Legal source release operations (offline only)

Observe already acquired, rights-cleared candidates locally, without publisher requests:

    python -m scripts.sync_legal_sources CANDIDATE.json --previous PRIOR.json

The input is the immutable Candidate payload, not a free URL or client matter. Use
bind_reviewed_manifest after independently reopening the #300 manifest and pack.
Its registry predicate must use the approved public resource catalog; a registry
match is not authority, permission, or approval. A failed, missing or denied
acquisition is an observation failure, never an unchanged source or new candidate.
The CLI does not publish or edit the release ledger.

## Operator controls

Keep the SQLite ledger on a private single host; do not share its file across a
network filesystem. Restrict its file to the release service account and separate
operator authentication from candidate inputs. Supply a trusted operator-role
resolver and a verifier that independently loads the reviewed digest, exact
artifact, Moniteur provenance receipt, current permissions and actual selected page
layer. No always-allow production adapter is supplied. Require an authenticated
acquirer, reviewer and publisher as separate operators. Acquisition jobs cannot
write the active pointer; use a read-only observation job identity.

Publish against both current digest and generation. A fresh process must verify
the installed immutable bytes and trusted approval in the callback. Rights
changes and default publication decisions must enter this same ledger, so role,
current rights version, expiry, withdrawal and expected generation are checked
before the pointer moves. Return default values through available_default, not
through the raw pointer. Existing matters keep their pinned manifests. Rollback
uses the same current rights checks and is restricted to previously published
editions. Revocation can make an edition unavailable, without deleting traces.

## Scheduled observations

The shipped interface permits a manually installed *offline* schedule watching
a private directory of fresh completed acquisition receipts. Limit each run to
one resource-scoped observation at a time (single-host scheduler single-flight),
batch at most 128 registered resources, emit only public receipt metadata, and
keep the last successful observation timestamp separate from last attempt.
Absent/bad/expired receipt, rate limit, publisher denial or corrupt candidate:
record a reason and keep the last approved edition. Missing articles, altered
original bytes, rights changes, or failed parser checks require human review.
Rotate observation logs and alert on missed checks without claiming unchanged
law. Automated publisher synchronization and production publication remain off:
they require separate permission, vetted runtime integration and release review.

Use --ledger with the absolute path of the one operator database to compare against the current pointer in read-only mode. This is diagnostic only and never asserts that the observed pointer is eligible.
