# Packaged Deployment Runbook (Step 7)

> **Status:** Engineering packaging verified in isolated Docker Compose CI only.
> **NOT approved for confidential client documents:** `SEC-01..16` remain open (`0/16` approved), and Step 4 (`M5-01` practitioner interviews) remains authoritative for choosing the final hosting topology (`hosted`, `hybrid`, `firm_controlled`, or `offline`).

## Architecture

Four hardened containers connected by isolated Docker bridge networks:

1. **`proxy`** (`docker/proxy.Dockerfile`, `nginxinc/nginx-unprivileged:1.27-alpine`)
   - Terminates **TLS 1.2 / TLS 1.3** on `:8443` with HSTS (`max-age=63072000; includeSubDomains`), `nosniff`, and `no-referrer`.
   - Rejects plaintext HTTP calls to `/v2/*` and `/healthz` with `403 {"error":"https_required"}`; redirects other HTTP paths `301` to HTTPS.
   - Injects `X-Forwarded-Proto: https` and `X-CaseProof-Proxy-Secret`, strips `X-Forwarded-For`, and emits redacted access logs omitting query strings, `Authorization`, `Cookie`, bodies, and client IP addresses.
   - Networks: `edge`, `app-internal` (`internal: true`, `172.29.10.0/24`).
2. **`api`** (`docker/api.Dockerfile`, multi-stage Node 24 → Python 3.11 non-root UID `10001`)
   - Serves the built React `frontend/dist` cockpit at `/workspace` and the signed API via `uvicorn --factory apps.api.packaged_entry:create_app --no-access-log --no-server-header`.
   - Contains **zero** `tesseract-ocr`, **zero** `poppler-utils`, **zero** Docker CLI/socket, **zero** Supabase service-role credentials, and **zero** legacy dev routes (`/dev/clearbrief`, `/caseproof-public-config.json`, Word dev sideload).
   - Fails closed if `CASEPROOF_SUPABASE_PROFILE=development`, any dev-only or service-role key/flag is set (including legacy `CASEPROOF_WRITE_CAPABILITY`), `ENFORCE_DOCUMENT_RIGHTS != "true"`, `CASEPROOF_LUNA_DEEP_REVIEW=opt-in-pilot-v1` is set with default `CASEPROOF_AI_DATA_CLASSIFICATION=confidential_client` or without per-dossier server classification (`CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE` / `CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE`), or a request arrives outside `CASEPROOF_TRUSTED_PROXY_CIDRS`, without `X-CaseProof-Proxy-Secret`, or without `X-Forwarded-Proto: https`.
   - Runs `install_log_redaction()` to scrub JWTs, `sb_*`/`rq-*` keys, passwords, query strings, proxy/OCR/write-auth/Requesty/Fernet secrets, Postgres DSNs, and emails.
   - Networks: `app-internal`, `ocr-internal`, `write-internal`, `supabase-egress`.
3. **`ocr-worker`** (`docker/ocr-worker-service.Dockerfile`, Python 3.11 non-root UID `10002`)
   - Houses `poppler-utils` and `tesseract-ocr` (`nld`, `fra`, `eng`) only.
   - Connected **exclusively** to `ocr-internal` (`internal: true`, `172.29.20.0/24`) — zero default route, kernel-enforced outbound denial.
   - Fails closed at startup, `/healthz`, and before every OCR/rasterize job via `assert_no_default_route()` parsing `/proc/net/route` and `/proc/net/ipv6_route`.
   - Authenticates requests with `X-CaseProof-OCR-Token`, verifies exact SHA-256 of decoded PDFs, caps payloads at `8.5 MB`, and runs binaries under Linux `RLIMIT_AS` (`768 MiB`), `RLIMIT_CPU` (`30s`), and `RLIMIT_FSIZE` (`16 MiB`).
4. **`write-authorizer`** (`docker/write-authorizer.Dockerfile`, Python 3.11 non-root UID `10003`, ADR 0045)
   - Sole container holding `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY` (never mounted in `api` or `proxy`).
   - Connected only to `write-internal` (`internal: true`, `172.29.30.0/24`) and `supabase-egress`; unreachable from `proxy` and `ocr-worker`.
   - Strictly allowlists `POST /v1/writes/draft-activate` (`caseproof_dossier_draft_activate`) and `POST /v1/writes/export-release` (`caseproof_dossier_export_release`, `p_action='release'` only).
   - Verifies client CIDR, HMAC-SHA256 signature (`±30s` timestamp skew), bounded nonce replay cache, fresh Auth `/auth/v1/user` identity, fresh matter permissions, fresh document rights (including `policy_version` match), Storage readback / manifest integrity, and emits hash-chained `caseproof-write-auth-audit-v1` JSON records with zero secret leakage.
   - Fails closed if AI keys/flags or dev settings are present.

## Required Environment

Copy [docker/.env.example](../../docker/.env.example) outside version control and populate from a secret manager:

- `CASEPROOF_SUPABASE_PROFILE` (`pilot` or `disposable-test`)
- `CASEPROOF_SUPABASE_PROJECT_REF` (20 lowercase alphanumerics; dev ref forbidden)
- `CASEPROOF_ORIGINALS_BUCKET` (private bucket name; dev bucket forbidden)
- `CASEPROOF_SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_*`)
- `CASEPROOF_RECEIPT_HMAC_SECRET`, `CASEPROOF_PAGE_WORKER_SECRET`, `CASEPROOF_PROXY_SHARED_SECRET`, `CASEPROOF_OCR_WORKER_TOKEN`, `CASEPROOF_WRITE_AUTH_HMAC_SECRET` (distinct random secrets, >= 32 chars each)
- `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY` (injected ONLY into `write-authorizer`, never `api` or `proxy`)
- `CASEPROOF_TLS_CERT_PATH`, `CASEPROOF_TLS_KEY_PATH` (mounted read-only)

## Launch & Automated Verification

**Schema compatibility prerequisite:** the signed API and isolated write
authorizer require `20261223160000_caseproof_signed_rights_bundle_snapshot.sql`
for multi-source rights gates. Before deploying a runtime revision that uses
it, independently verify this additive migration on the explicitly authorized
target project: the function is `STABLE SECURITY INVOKER`, with an empty
`search_path` and execution granted only to `authenticated` (besides the
owner), and the previous migration receipts remain intact. Each gate requests
one fresh signed policy snapshot and never falls back to individual calls if
the batch is unavailable. Existing mutation and signed-release fences remain
mandatory. Deployment to development does not authorize applying this
migration or processing confidential dossiers in production.

```bash
# Manual start (outside CI, requires valid TLS cert/key and secret-managed env)
docker compose -f docker/docker-compose.prod.yml --env-file /path/to/caseproof.env up --build -d --wait

# Automated synthetic verification (self-signed cert, disposable-test config)
uv run --locked python -m scripts.verify_packaged_stack --output /tmp/caseproof-packaged-stack.json
```

## Rollback

Stop the packaged stack (`docker compose -f docker/docker-compose.prod.yml down`) and revert to the previous pinned image tag. No database schema or historical migration is mutated by starting or stopping these containers. Local loopback development (`apps/api/dev_live_entry.py`) remains unchanged as the local default.

## Public origin and acceptance scope

Set CASEPROOF_HTTPS_ORIGIN to the browser-facing HTTPS origin including any nonstandard port, without a trailing slash. The default is https://127.0.0.1:8443. Change it alongside the bind address or external port mapping. The HTTP redirect preserves the path and query and ignores the request Host.

Packaged mode omits the legacy live and signed development routers. The product uses the /v2 workspace and dossier APIs. The disposable Compose receipt covers transport, selected legacy route denials, OCR and log checks. Its synthetic Supabase key cannot establish an authenticated dossier session. Require separate disposable authenticated evidence before pilot authorization.

The packaged dossier visual inspector sends the digest-bound PDF and physical page to the isolated worker. The API checks the source, page, representation and crop digests before using the report. Disabled or unavailable visual processing must remain unassessed. The packaged browser probe opens the sign-in page and submits an invalid session request without sending credentials to a provider.

## Separate authenticated integration gate

The packaged-disposable job runs `uv run --locked python -m scripts.packaged_disposable` on a disposable GitHub runner. It requires the pinned Supabase CLI, Docker Compose, OpenSSL and Playwright Chromium. Never supply hosted keys, a project link, a database URL or client documents.

The job creates a fresh unlinked CLI project, applies the canonical SQL and starts a second copy of its Auth image on the same local database. Only the test provider uses the synthetic project issuer. A runner-private TLS bridge resolves the synthetic project hostname inside an internal Docker network. It maps the test bucket alias to the existing local migration fixture bucket while preserving signed Storage requests. This does not demonstrate hosted bucket provisioning. The application image and issuer checks remain unchanged. The ordinary local issuer must be rejected before lookup.

The generated owner signs in through Chromium. The remaining operations use its authenticated HTTPS request context. The fixture reserves and records rights for one DOCX, an inventory and two PDF exhibits. It checks readback, confirms the mapping, reviews a finding, persists a correction, repeats verification and reopens the signed release. Scope is reported as partial or complete according to release policy. This is scripted workflow coverage, not an unassisted lawyer study. It does not authorize client data. Only a successful job with the final marker `PACKAGED_DISPOSABLE_DOSSIER_PASSED` counts. Cleanup runs even on failure and discards all disposable services and volumes.

The disposable bridge is a pure TLS forwarder for the synthetic project hostname inside an internal Docker network (zero key swapping and zero admin secret in the bridge or API container). The real `write-authorizer` container holds the ephemeral local API secret for the duration of the run, stays 100% AI-free, serves both `draft_activate` and `export_release` identically in `disposable-test` and `pilot` profiles, and emits a verified hash-chained audit trail covering positive and negative (foreign, guest, revoked-grant, idempotent replay, conflict) checks.

Under ADR 0046 (PR #285), `packaged-disposable` also starts an isolated zero-paid-call TLS stub for `router.eu.requesty.ai` (`scripts/disposable_requesty_stub.py`) and drives the full lawyer journey through Chromium UI interactions: login, matter creation, rights-enforced upload (`IntakeScreen` reservation reveal), inventory confirmation, explicit per-revision Luna consent, Pass 1 + Pass 2 extraction, separate per-selection Decision-1 consent with the red AI-vs-engine disagreement banner, human review, Word correction via `write-authorizer`, AI invalidation with zero automatic calls, non-silent provider error with zero automatic retries, browser-downloaded DOCX SHA-256 verification and OOXML reopen, historical read-only reopen, and negative authorization/revocation checks. External `SEC-01..16`, GDPR/DPA approval for confidential client dossiers, branch protection, and real Belgian lawyer validation remain separate open gates.
