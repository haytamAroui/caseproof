# CaseProof Staging Credential Rotation Runbook (PR #293)

**Status:** Automated overlap-rotation code implemented and tested offline/CI. **Live staging and `caseproof-dev` credential rotation remains an OPEN owner/operator gate** ([Issue #214](https://github.com/haytamAroui/caseproof/issues/214)).

Never paste credentials, tokens, DSNs, private keys, or customer documents into Git, CI logs, or chat.

---

## 1. Rotation Matrix

| Credential | Service(s) | Zero-Downtime Overlap Mechanism | Distinctness / Validation Rule |
|---|---|---|---|
| `CASEPROOF_RECEIPT_HMAC_SECRET` | `api` | `CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS` (comma-separated) | `>=32` chars, no whitespace, not `sb_*`/`eyJ*`; signs strictly with active key, verifies with active or previous |
| `CASEPROOF_PROXY_SHARED_SECRET` | `proxy`, `api` | `CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS` (comma-separated) | `>=32` chars, no whitespace, not `sb_*`/`eyJ*`; validated on boot, constant-time compare |
| `CASEPROOF_OCR_WORKER_TOKEN` | `api`, `ocr-worker` | `CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS` (comma-separated) | `>=32` chars, no whitespace, not `sb_*`/`eyJ*`; validated on boot, constant-time compare |
| `CASEPROOF_WRITE_AUTH_HMAC_SECRET` | `api`, `write-authorizer` | `CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS` (comma-separated) | `>=32` chars, distinct from all other API/worker/proxy/AI secrets |
| `CASEPROOF_PAGE_WORKER_SECRET` | `api` | Coordinated worker redeploy window | `>=32` chars, distinct from all other secrets |
| `CASEPROOF_LUNA_LEDGER_FERNET_KEY` | `api` (maintenance rotation) | `ReviewRunLedger.rotate_encryption_key(old_key, new_key, postgres_maintenance_dsn=...)` | Runtime role `caseproof_luna_runtime` **cannot** update `ledger_identity`; maintenance role re-encrypts `review_run.body`, verifies bindings, updates `ledger_identity`, and asserts `caseproof_luna.spend` is unchanged |
| `CASEPROOF_WRITE_SUPABASE_SERVICE_KEY` | `write-authorizer` **ONLY** | Supabase dashboard key rotation + restart `write-authorizer` | Forbidden in `api` and `ocr-worker` containers |
| `CASEPROOF_SUPABASE_PUBLISHABLE_KEY` | `api`, `write-authorizer` | Supabase dashboard rotation + coordinated restart | Never accepted as HMAC/token secret |
| `CASEPROOF_REQUESTY_EU_KEY` | `api` (opt-in synthetic staging) | Provider dashboard rotate + restart `api` | Distinct from internal secrets; forbidden in `write-authorizer` and `ocr-worker` |
| `CASEPROOF_LUNA_POSTGRES_DSN` | `api` | Provision new `caseproof_luna_runtime` login, swap DSN, drop old login | Must keep `sslmode=verify-full`; least-privilege role only |
| TLS cert/key (`tls.crt`, `tls.key`) | `proxy` | Replace read-only mounted files and reload `proxy` | Mounted `:ro` only; TLS 1.2/1.3 only |

---

## 2. Standard Overlap Rotation Sequence (Planned Rotation)

1. Generate the new secret (`>=32` random URL-safe bytes or `Fernet.generate_key()`) inside the approved secret manager outside this repository.
2. Move the current secret into the corresponding `*_PREVIOUS_*` variable and set the active variable to the new secret.
3. Restart the verifying service first (`api`, `ocr-worker`, or `write-authorizer`). Verify health checks pass.
4. Update the sending service (`proxy` or `api`) to present the new secret and verify traffic succeeds with zero 401/403 spikes.
5. After active sessions/in-flight receipts drain, remove the old secret from `*_PREVIOUS_*` and restart the verifying service.
6. Confirm the retired secret is now rejected (403/401 or HMAC verification `False`).

## 3. Emergency Rotation (Active Compromise / SEV-1 or SEV-2)

- **Skip the overlap window:** do **not** retain a compromised secret in `*_PREVIOUS_*`.
- Immediately replace the active secret, clear `*_PREVIOUS_*`, restart affected services, revoke active Supabase sessions, and record sanitized timestamps/entry hashes in the incident log ([INCIDENT_RESPONSE_RUNBOOK_2026-11-25.md](INCIDENT_RESPONSE_RUNBOOK_2026-11-25.md)).

## 4. Fernet Ledger Key Rotation (`caseproof_luna`)

1. Quiesce `api` (or verify no in-flight AI dispatch); PostgreSQL advisory lock `(164792035, 267)` serializes concurrent journal access.
2. Run `ReviewRunLedger.rotate_encryption_key(old_key, new_key, postgres_maintenance_dsn=MAINT_DSN)` using a privileged maintenance session (never expose `MAINT_DSN` to the `api` container).
3. Confirm returned JSON shows expected `reencrypted_runs` and identical `preserved_spend_rows` / `preserved_spend_total`.
4. Confirm `old_key` is rejected on a fresh `ReviewRunLedger` connection, then update `CASEPROOF_LUNA_LEDGER_FERNET_KEY` to `new_key` and start `api`.
5. Destroy `old_key` per key-custody policy; **never** reset or truncate `caseproof_luna.spend`.
