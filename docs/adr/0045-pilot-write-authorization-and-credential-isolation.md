# ADR 0045: Pilot write authorization and credential isolation

**Status:** Implemented in PR #284 (`feat/pilot-write-authorization`). Does **not** authorize confidential client data, enable AI deep review, or close `SEC-01..16`.

## Context

In Step 7 (PR #283), the packaged Compose stack isolated OCR binaries into `ocr-worker`, enforced TLS 1.2/1.3, hid legacy `/dev/*` routes, and proved an end-to-end disposable dossier lifecycle. However, the two privileged RPCs required for draft correction activation (`caseproof_dossier_draft_activate`) and immutable export release (`caseproof_dossier_export_release` with `p_action='release'`) were still blocked under the `pilot` profile because the API container must never hold a raw Supabase service-role credential, and the disposable-only `CASEPROOF_WRITE_CAPABILITY` Nginx key-swapping relay was explicitly forbidden outside `disposable-test`.

## Decision

Introduce a dedicated, isolated internal microservice **`apps/write_authorizer/`** running in its own hardened container (`write-authorizer`, UID `10003`, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, isolated `write-internal` `172.29.30.0/24` + `supabase-egress` networks) as the sole holder of `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY`:

1. **Zero service-role credentials in `api` or `proxy`:** `apps/api/packaged_entry.py` rejects `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_SECRET_KEY`, and legacy `CASEPROOF_WRITE_CAPABILITY` fail-closed. Key custody is separated: `api` holds `CASEPROOF_RECEIPT_HMAC_SECRET`; `write-authorizer` holds `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY`.
2. **Strict two-RPC allowlist:** Only `POST /v1/writes/draft-activate` → `caseproof_dossier_draft_activate` and `POST /v1/writes/export-release` → `caseproof_dossier_export_release` (`p_action='release'` only) are reachable. All other `/v1/writes/*` paths return `404` and are audited. `SupabaseWriteGateway` independently enforces the allowlist and exact parameter shapes; extra fields such as client-supplied `p_actor` or `p_action` are rejected `422`.
3. **Authenticated, replay-protected internal channel:** Every request from `api` (`RemoteWriteAuthorizerClient`, zero auto-retries on unknown network outcome) carries `x-caseproof-user-bearer`, UTC timestamp (`±30s` skew), fresh hex nonce (bounded thread-safe `NonceReplayCache` that fails closed when full), body SHA-256, and HMAC-SHA256 using `CASEPROOF_WRITE_AUTH_HMAC_SECRET` (with optional rotation list `CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS`). Client source IP must belong to `CASEPROOF_WRITE_ALLOWED_CLIENT_CIDRS`.
4. **Fresh identity, permission, rights, and integrity verification before privileged dispatch:**
   - Uncached Supabase Auth `/auth/v1/user` verification derives `actor_id` (revoked/expired/banned/wrong-issuer tokens fail `401`).
   - `draft-activate`: fresh signed `caseproof_dossier_draft_reserve('status')` check verifying matter reviewer grant and exact reservation/actor binding, fresh `Action.PROCESS` document rights check via `SignedRightsGate`, and independent Storage readback verification (`cacheNonce`, exact SHA-256 and byte length).
   - `export-release`: manifest SHA-256, `release_acknowledgement.actor_id == verified_actor_id`, artifact size/SHA-256 validation, fresh signed `authorize` matter export-grant check, fresh `Action.EXPORT` rights check confirming zero `policy_version` drift, and fresh `status` idempotency check (identical already-released manifests replay `200` without calling `service_role`; conflicts return `409`).
5. **Tamper-evident, secret-free audit log:** Every allow, deny, conflict, and error decision emits a hash-chained `caseproof-write-auth-audit-v1` JSON record (`prev_hash` → `entry_hash`) to stderr (and optionally `CASEPROOF_WRITE_AUDIT_LOG_PATH`) with `RedactingLogFilter` active. No bearer tokens, service keys, HMAC secrets, emails, rationales, or document quotes are emitted.
6. **AI remains strictly disabled:** `write-authorizer` fails closed if `REQUESTY_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or non-`off` `CASEPROOF_LUNA_DEEP_REVIEW` is configured.
7. **Zero SQL migration changes:** Reuses existing PostgreSQL `SECURITY DEFINER` RPCs, case locks, rights triggers, and retention guards untouched.

## Residual risks and follow-on gates

- In-process `NonceReplayCache` and `OperationIdempotencyTracker` assume a single `write-authorizer` replica per deployment; horizontal scaling requires a shared durable replay store (while PostgreSQL remains authoritative for durable idempotency and permissions).
- `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY` remains a broad Supabase service-role credential inside the `write-authorizer` container until a dedicated least-privilege PostgreSQL role / vault custody architecture is approved under `SEC-05`/`SEC-11`.
- Complete browser-UI-only acceptance beyond login (PR #285), credential rotation & branch protection (`Issue #214`, `Issue #5`), 5 Belgian lawyer interviews (`M5-01`), and `SEC-01..16` sign-off remain open before any real client document is processed.
