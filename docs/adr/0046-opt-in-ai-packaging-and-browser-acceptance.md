# ADR 0046 — Opt-In AI Packaging, Confidentiality Gate, and Browser-Only Acceptance

- **Status:** Proposed (PR #285)
- **Date:** 2026-12-22
- **Extends:** [ADR 0045](0045-pilot-write-authorization-and-credential-isolation.md), [ADR 0038](0038-pre-filing-truth-layer-and-competitive-strategy.md)

## Context

PR #284 isolated privileged writes inside `write-authorizer` and kept AI completely disabled in packaged mode. However, CaseProof's core product value includes all three complementary verification layers:

1. **Deterministic engine** — citations, pages, quotations, legal corpus, dates, amounts, and source identity.
2. **Luna (multi-pass extraction)** — assertion inventory and targeted omission recovery.
3. **Decision-1 (selective semantic advisory)** — evidence-grounded support assessment against pinned sources.

Disabling AI across every packaged environment prevents practitioners from evaluating the complete workflow during synthetic demonstrations and approved anonymized pilots.

## Decision

Keep **`CASEPROOF_LUNA_DEEP_REVIEW=off`** and **`CASEPROOF_AI_DATA_CLASSIFICATION=confidential_client`** as the fail-closed defaults in packaged mode, and introduce an explicitly gated opt-in mode (`CASEPROOF_LUNA_DEEP_REVIEW=opt-in-pilot-v1`) governed by:

| Environment / Dossier Class | Deterministic | Luna | Decision-1 |
|---|---|---|---|
| Development | Enabled | Enabled | Enabled |
| Synthetic demonstrations (`synthetic_demo`) | Enabled | Opt-in per revision | Opt-in per selection |
| Approved anonymized pilot (`approved_anonymized_pilot`) | Enabled | Opt-in per revision | Opt-in per selection |
| Confidential client dossiers (`confidential_client`, default) | Enabled | **Blocked (fails closed)** | **Blocked (fails closed)** |

### Mandatory Safeguards

- **Fail-closed confidentiality gate (deployment ceiling + per-dossier classification):** starting `packaged_entry` with `CASEPROOF_LUNA_DEEP_REVIEW=opt-in-pilot-v1` and unset/default `CASEPROOF_AI_DATA_CLASSIFICATION=confidential_client` raises `ValueError` at startup. Even when a deployment ceiling (`synthetic_demo` or `approved_anonymized_pilot`) is set, startup also requires **exact per-dossier server-controlled classification** via `CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE` or `CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE` (mutually exclusive, canonical non-nil UUIDs, non-symlink file capped at 1 MiB). Unlisted, invalid, or reclassified dossiers default to `confidential_client` and are blocked across `consent-policy`, `capability`, `consent`, `luna-queue`, and `model-advisory` while `revoke` remains permitted.
- **Explicit rights and consent:** `ENFORCE_DOCUMENT_RIGHTS=true` is mandatory; `consent-policy`, `consent`, `luna-queue`, and `model-advisory` all recheck live `Action.PROCESS` document rights on the active bundle before issuing policy or transmitting content. `ReviewContentGrantStore(ledger, fixture_scope=None, case_eligible=...)` enforces per-dossier eligibility, explicit per-revision consent for Luna, and separate per-selection consent for Decision-1. Word correction invalidates previous snapshot consent automatically.
- **Single encrypted call budget:** exactly one of `CASEPROOF_LUNA_POSTGRES_DSN` or `CASEPROOF_LUNA_LEDGER_PATH` plus `CASEPROOF_LUNA_LEDGER_FERNET_KEY` is required, enforcing `CASEPROOF_AI_MAX_CALLS_TOTAL` (`1..200`, default `12`) and `CASEPROOF_LUNA_SNAPSHOT_CALL_CAP` with **zero automatic retries**.
- **No AI override of deterministic findings:** `tier1_override_permitted` stays `false`; disagreements between Decision-1 and deterministic rejections remain visibly flagged for lawyer review.
- **No silent AI failures:** provider errors surface explicitly in the lawyer UI and leave deterministic findings usable.
- **Strict container isolation:** `write-authorizer` rejects all AI keys, ledger paths/DSNs, and `CASEPROOF_AI_DATA_CLASSIFICATION`. Log redaction scrubs `CASEPROOF_REQUESTY_EU_KEY`, `CASEPROOF_LUNA_LEDGER_FERNET_KEY`, and `CASEPROOF_LUNA_POSTGRES_DSN`.
- **No default legal corpus:** `CASEPROOF_LEGAL_CORPUS_MAP_FILE` preserves explicit per-matter corpus selection; unlisted matters stay `not_configured`.

## Browser-Only Acceptance (Zero Paid External AI Calls in CI)

`scripts/packaged_disposable.py` runs an isolated TLS stub for `router.eu.requesty.ai` (`scripts/disposable_requesty_stub.py`) on the internal `supabase-egress` network without adding any SSRF override to production code. `scripts/packaged_dossier_probe.py` drives the full lawyer journey through Chromium UI interactions: login, matter creation, rights-enforced upload (including the `IntakeScreen` reservation reveal fix), inventory confirmation, explicit Luna consent, Pass 1 + Pass 2 extraction, Decision-1 disagreement banner, human review, Word correction via `write-authorizer`, AI invalidation with zero automatic calls, non-silent provider error with zero retries, signed release export download with SHA-256 verification and OOXML reopen, historical read-only reopen, and negative authorization/revocation checks.

## Schema Defect Uncovered by Browser Acceptance

During `packaged-disposable` browser acceptance against real PostgreSQL 17, saving a human decision on a legal-corpus finding (`law-<64-hex>`, emitted by `application/litigation/dossier_legal_findings.py`) returned HTTP `404` and ended the session. The root cause was a legacy `CHECK (reference_id ~ '^ref-[0-9]{4}$')` constraint on `caseproof._phase4_reference_decisions` (`20261030150030_caseproof_phase4_signed_reference_review.sql`), even though `public.caseproof_dossier` already validates `reference_id` against the frozen snapshot findings.

Forward-only migration `supabase/migrations/20261222120000_caseproof_legal_reference_decisions.sql` relaxes that constraint to `^(ref-[0-9]{4,5}|law-[0-9a-f]{64})$` using `NOT VALID` followed by `VALIDATE CONSTRAINT`, without weakening RLS, grants, triggers, or RPC checks. It has **not** been applied to `caseproof-dev` or production yet and awaits PR #285 review/merge before `caseproof-dev` MCP application per `AGENTS.md`.

## Consequences and Remaining Gates

- This ADR does **not** authorize confidential client dossier uploads to external AI providers. `SEC-01..16`, GDPR/DPA review, branch protection, and independent security approval remain mandatory gates before live confidential processing.
