# CaseProof Staging Backup, Restore & Erasure-Replay Runbook (PR #293)

**Status:** Disposable PostgreSQL 17 and offline cryptographic drills automated. **Live provider Supabase staging PITR/backup restore remains OPEN** (`SEC-14`).

---

## 1. Non-Negotiable Invariants

1. **Quarantine before serving:** A restored database must **never** serve user traffic until the independent erasure journal has been replayed (`erasure_replay_verified = true`). Backups captured before a GDPR/matter purge can resurrect deleted rows until replayed.
2. **AI spend preservation:** `caseproof_luna.spend` must survive restore with identical `(k, stage, n)` counters. Never reset, truncate, or initialize a fresh spending ledger on restore to recover budget.
3. **Forced RLS & schema isolation:** Verify after restore that:
   - `anon`, `authenticated`, and `service_role` have zero `USAGE` on `caseproof_luna`.
   - `anon` and `authenticated` have zero direct `SELECT` on `caseproof.dossier_releases`.
   - `relrowsecurity = true` and `relforcerowsecurity = true` hold on `caseproof.dossier_releases`, `caseproof.source_rights_policies`, `caseproof.ocr_page_cache`, and `caseproof_luna.spend`.
4. **Cryptographic receipt continuity:** Previously issued release manifests and HMAC receipts must verify using `CASEPROOF_RECEIPT_HMAC_SECRET` / `CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS` and reject modified bytes.
5. **Honest reporting:** Only a genuine staging/provider restore referencing a real `provider_backup_id` may set `real_provider_backup_tested = true`.

## 2. Required Relations Verified

- `caseproof.document_versions`
- `caseproof.dossier_snapshots`
- `caseproof.dossier_releases`
- `caseproof.erasure_receipts`
- `caseproof.source_rights_policies`
- `caseproof.ocr_page_cache`
- `caseproof_luna.spend`
- `caseproof_luna.review_run`
- `caseproof_luna.ledger_identity`

## 3. Reproducible Verification Commands

```bash
# Offline zero-DB drill (backup -> post-backup erasure -> restore -> replay -> Fernet & HMAC rotation)
uv run --locked python -m scripts.verify_staging_backup_restore --verify-offline-drill

# Disposable CI PostgreSQL 17 dump/restore drill (CI only; never against live DBs)
CASEPROOF_DISPOSABLE_DB=YES CASEPROOF_P6_RESTORE_DISPOSABLE=YES CI=true \
  uv run --locked python -m scripts.verify_staging_backup_restore --disposable-postgres
```

## 4. Target Live Staging Provider Drill (Owner Action)

Before closing `SEC-14`:
1. Trigger a point-in-time or scheduled backup in the **isolated staging** Supabase project (never `caseproof-dev` or production).
2. Restore into a separate temporary staging project with external access blocked.
3. Record pre/post row counts for all 9 required relations, verify `caseproof_luna.spend` equality, verify forced RLS and `caseproof_luna` isolation, replay post-backup erasures, and verify manifest receipt signatures.
4. Measure actual **RTO** and **RPO** and attach the sanitized report to `scripts/staging_readiness_preflight.py --backup-restore-report <path>`.
5. Tear down the temporary restored project once verified.
