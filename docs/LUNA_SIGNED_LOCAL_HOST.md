# Luna deep review: signed local host

The signed workbench **does not enable** external review by default. A Requesty
key is not consent. Do not connect deployment variables to an “allow” callback
to make a smoke test pass. There are two mutually exclusive integrations:
an approved embedding callback, or native Web consent on one synthetic test
matter with a pinned imported draft version. Neither is production approval.

A trusted signed integration can compose
`signed_dev_app_ports(environ, content_release_lookup=read_active_release)`.
The lookup must re-read a recorded, revocable grant for the authenticated caller,
case, brief revision, snapshot, exact destination and selected reference (where
applicable). No grant, expired grant or lookup failure means no transmission.
The lookup is not permission to create or renew a grant on read.

For native consent, additionally set `CASEPROOF_LUNA_NATIVE_CONSENT_DEV=YES`
and enforce signed document rights with `CASEPROOF_RIGHTS_ENFORCE_DEV=YES`
(or the existing enforce switch). Import a reviewed synthetic fixture first, then
set `CASEPROOF_LUNA_DEV_TEST_CASE_ID` and `CASEPROOF_LUNA_DEV_TEST_BRIEF_ID`
to its signed matter and imported draft version. Never pin a real client matter.
The ordinary Verify action then freezes the exact snapshot; only an explicit
acknowledgement plus current signed reviewer rights can issue a grant for it.
No grants transfer to another snapshot, browser bearer, or selected claim.

The local issuer stores only hashed scope, terms version, grant/revoke event time,
and expiry. Grants expire within five minutes; repeated requests never extend
an active grant. A selected claim requires separate approval and cannot outlive
the draft approval. Revoking the draft approval also revokes all its claim
approvals and discards their cached outputs in the same transaction without
clearing the spent-call ledger. The platform rechecks the grant immediately
before dispatch and after it returns; it cannot retract text already sent.
Native consent does not enable legacy whole-paragraph legal-reference advice.

For either integration, in addition to signed-workbench configuration, use:

- `CASEPROOF_LUNA_DEEP_REVIEW=signed-local-v1`
- `CASEPROOF_REQUESTY_EU_KEY`: secret for the existing Requesty EU transport.
- Choose **exactly one** ledger backend (setting both fails closed with `choose a single Luna ledger backend` in `apps/api/signed_live_composition.py`):
  - **PostgreSQL (recommended for multi-worker / restart durability):** `CASEPROOF_LUNA_POSTGRES_DSN` targeting the least-privilege `caseproof_luna` schema installed by `supabase/migrations/20261220161500_caseproof_luna_private_ledger.sql`.
  - **Local SQLite (single-host development only):** `CASEPROOF_LUNA_LEDGER_PATH` — absolute private SQLite path in an owned `0700` directory on a **local** persistent volume, shared by every worker on that host. On Windows, provision equivalent account-only ACLs before use. Do not use shared network filesystems, per-container ephemeral copies, or multiple independent hosts with SQLite.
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

## Reference workflow for a pinned Word revision

```mermaid
flowchart TD
    subgraph Engine
        A[Authorized frozen dossier] --> B[Deterministic findings]
    end
    subgraph OptionalAI[Optional AI]
        C[Revision consent and budget] --> D[Luna inventory]
        D --> E[Targeted omissions if eligible]
        D --> F[Anchored claims]
        E --> F
        F -->|Selected claim and grant| G[Decision-1 advice]
    end
    subgraph Reviewer
        H[Review evidence] --> I[Correct Word and reimport]
        H --> J[Check scope, snapshot and export rights]
        J --> K[Signed release]
    end
    B --> H
    A -->|Opt in| C
    F --> H
    G --> H
    I --> A
```

The reviewer can inspect findings while Luna is running or unavailable.
The browser requests omission recovery with the initial inventory. The server
selects paragraphs within the existing call limits. An empty second pass
does not establish exhaustive coverage. A selected opinion cannot overturn a
deterministic rejection. Withdrawal hides the queue while its outcome is
uncertain. Reimport requires fresh authorization for the new revision.

A complete release requires completed review. A separately acknowledged partial
release remains partial. The four-compartment review summary is distinct from
the canonical signed release. AI output cannot authorize either release scope.

## Model routing audit (PR 267, base ee3b2eca)

| Stage | Actual behavior and controls |
| --- | --- |
| Verify | InventoryScreen binds consent to the displayed Word version and digest after the deterministic check. A queue POST on opening the report is a request to the server. Missing authority stops provider dispatch. |
| Luna inventory | Extract material assertions, including uncited claims. Exclude numbered structural headings from transmission but retain them as not examined. Keep substantive uppercase statements. |
| Luna recovery | Request targeted recovery within the existing budget for overlooked cues or uncovered paragraphs. This is a heuristic and can miss uncued assertions. A second pass is not a completeness certificate. |
| Queue | Recheck verbatim spans and unique reference coordinates against frozen sources. Keep bare locators and literal-only legal comparisons visible without a Decision-1 request. Missing or ambiguous bindings stay with the reviewer. |
| Selected advice | Rebind the server queue item to the original Word bytes. Require current grant, selected source and budget. A separate inference may be examined beside a failed quotation. No opinion clears that failure. |
| Optional batch evaluator | Disabled by default. Reuse the anchored claim for verification. A fragment missing a condition must be reviewed or recovered as a complete assertion. |
| Correction and release | A new revision invalidates previous advice. Rights, snapshot identity and review scope govern signed release. Acknowledged partial review remains distinct from complete review. |

### Boundaries

The selected route examines one source per claim. It cannot establish that all
exhibits jointly support a conclusion or that a historical law applies. Do not
infer entailment from literal fidelity. The separate legacy legal-model route
is outside this queue policy. A signed-in synthetic FR/NL provider run on the
same revision, independent labels for missed claims and actual provider costs
are still needed to measure accuracy and the incremental value of pass two.

## Shared-host journal and validation

For a fresh synthetic environment, install the locked psycopg dependency and
provide CASEPROOF_LUNA_POSTGRES_DSN instead of CASEPROOF_LUNA_LEDGER_PATH.
An operator applies migration 20261220161500 once to a fresh journal.
Provision a dedicated unprivileged INHERIT login with only caseproof_luna_runtime
membership. Keep ownership and DDL with the operator. Remote connections require TLS
with hostname verification. All hosts need the same encryption key, DSN and
CASEPROOF_LUNA_SNAPSHOT_CALL_CAP (0–16). This cap covers Luna and selected
advice per snapshot. It is not a monetary limit or a cross-dossier allowance.
Each journal transaction takes the same database advisory lock. No provider
call runs inside that lock. This favors consistency over write throughput.

Never switch an active dossier to an empty ledger. No SQLite balances, grants
or run history are transferred automatically. Retain the prior store until
a separately verified cutover. CI uses only disposable PostgreSQL.

### Independent accuracy measurement

Prepare exhaustive annotations before seeing predictions. For each frozen
revision use a JSON object with language (fr or nl), snapshot_hash, draft_sha256,
complete set to true and a claims array. Each entry contains part,
paragraph_ordinal (one-based), start and end (zero-based character offsets,
end exclusive). Keep labels and queue responses private. Run
`uv run python -m scripts.score_luna_queue queue.json labels.json`.
This measures exact spans, including missed claims and duplicate predictions.
It cannot verify that labels are complete or legally correct.

The paired benchmark reports per-language results in each AI arm. Provider
samples include attempt latency, total tokens and USD cost only when reported
in matching units. Missing usage stays null. Synthetic results do not estimate
real client accuracy. Independently selected exhibits with identical assertions
and differing opinions appear together. This does not infer a contradiction
between unrelated facts or send combined document contents to a provider.

## PR 267 synthetic FR/NL validation

Verify authorizes only the disclosed synthetic Word revision. Obtain separate
approval for each Decision-1 selection. Use the same native consent journal
and encryption key for both language runs and every worker. The signed native
transport reserves one of 12 combined attempts before each provider dispatch,
including failures. Snapshot limits still apply. Do not run standalone live
benchmarks, rotate journals, or reset counters under this approval.

The singleton ledger_identity pins the encryption key. Each content_grant
links by run_key to a potential review_run and by k to its audit events.
These logical links tolerate independent expiry. Scope and time indexes
support revocation and cleanup. The spend primary key groups counters by
budget and stage. PostgreSQL transactions serialize journal changes with an
advisory lock and commit reservations before network I/O. After loss or
restore, stop dispatch until counters and revocations are reconciled.
