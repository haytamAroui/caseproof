# Luna deep review: signed local host

The stock signed workbench **does not enable** external review. A Requesty key
is not consent. The repository has an adapter for checking a host's decision,
but no signed grant issuance/revocation service for this Web workflow.
Do not connect deployment variables to an “allow” callback to make a smoke test pass.

A trusted **single-host** signed integration can compose
`signed_dev_app_ports(environ, content_release_lookup=read_active_release)`.
The lookup must re-read a recorded, revocable grant for the authenticated caller,
case, brief revision, snapshot, exact destination and selected reference (where
applicable). No grant, expired grant or lookup failure means no transmission.
The lookup is not permission to create or renew a grant on read.

In addition to signed-workbench configuration, use:

- `CASEPROOF_LUNA_DEEP_REVIEW=signed-local-v1`
- `CASEPROOF_REQUESTY_EU_KEY`: secret for the existing Requesty EU transport.
- `CASEPROOF_LUNA_LEDGER_PATH`: absolute private SQLite path in an owned 0700
  directory on a **local** persistent volume, shared by every worker. On Windows,
  provision equivalent account-only ACLs before use. Do not use shared network
  filesystems, per-container ephemeral copies or multiple independent hosts.
- `CASEPROOF_LUNA_LEDGER_FERNET_KEY`: separate managed Fernet key; all workers
  need the same one. Never commit either key. An unexpected key change fails closed.

Luna requests target the configured EU chat route and Decision-1 the EU decision
route. This describes the requested routes, not an independent provider residency audit.

A single transaction owns the run before the first billable attempt, and each
call consumes a nonrefundable reservation before dispatch. The same bearer and
same settings can replay a finished run after worker restart; changing the
requested cap or pass settings does not start a second run. Another bearer,
including a refreshed token, does **not** silently inherit an existing run. This
conservative rule needs a host-verified stable principal model before supporting
cross-session queue recovery. No fallback to a local process counter is permitted.

An unfinished run returns `run_in_progress`; after five minutes without a
recorded result it can report `outcome_unknown` and is never automatically
redispatched. Check provider receipts rather than deleting the journal. Results
are encrypted; access after 24 hours returns `result_expired`, purging expired
payloads on journal access while preserving spend and replay tombstones. Operations
must define volume/backup retention and recovery before any real dossier pilot.
Read-only review and deterministic findings remain independent of model availability.
