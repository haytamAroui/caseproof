# Running the signed paths against an isolated Supabase project

Everything here is opt-in. With no environment set, every signed path uses the shared
CaseProof dev project exactly as before.

## The switch

Two variables, both required:

```
CASEPROOF_ISOLATED_TESTS=YES
CASEPROOF_ISOLATED_PROJECT_REF=<20 lowercase alphanumerics>
```

`apps/api/supabase_project.py` resolves them once per process. It refuses:

- an isolated ref without the acknowledgement flag;
- the shared dev ref in isolated mode;
- any ref that is not 20 lowercase alphanumerics;
- a process where two signed paths disagree on the ref (`require_ref`).

The host is always derived from the ref (`<ref>.supabase.co`) and the Auth issuer from the
host. There is no arbitrary host, no proxy, no relaxed TLS, and the publishable key stays
the only key the browser receives.

## Prerequisites for a genuinely isolated release

1. A Supabase project, separate from the shared dev project, with its own ref.
2. The migrations in `supabase/migrations` applied to it, in filename order.
3. A publishable key for the browser (`sb_publishable_…`) and the server-side keys the
   signed paths expect; the trusted key is what the release route refuses to run without.
4. Two seeded Auth users, one per lawyer, so the matter-isolation denial can be exercised.
5. `CASEPROOF_ISOLATED_TESTS=YES` and `CASEPROOF_ISOLATED_PROJECT_REF` set on the API
   process only.

## Which migrations are reusable, measured

On a clean PostgreSQL 16 cluster with Supabase platform stubs (`auth.users`, `auth.uid()`,
`auth.jwt()`, `storage.buckets`, `storage.objects`, `supabase_migrations.schema_migrations`),
**69 of the 76 migrations applied cleanly**. The seven that refused:

| migration | why it refused | reusable on a real project |
| --- | --- | --- |
| `20261027202734_caseproof_m1_private_originals_storage` | needs row-level security on `storage.objects` | yes, a real project has it |
| `20261027204343_caseproof_m1_storage_upload_action_correction` | needs the policy from the migration above | yes |
| `20261027214851_caseproof_m1_dev_live_positive_fixture_rpc` | requires an empty isolated dev project with reviewed private RLS | only on an empty project |
| `20261028070156_caseproof_dev_signed_review_roundtrip` | requires the pinned dev fixture | no: dev-fixture only |
| `20261028070231_caseproof_dev_scoped_review_cleanup` | requires `caseproof._dev_ci_fixture` | no |
| `20261028071554_caseproof_dev_signed_review_security_hardening` | requires the roundtrip prerequisite | no |
| `20261030114000_m05_ocr_sidecar_cleanup_fk` | requires `caseproof.ocr_geometry_sidecars` | yes, created by an earlier migration that a real project applies in order |

The four dev-fixture migrations are the ones that cannot be reused off the shared dev
project; they exist to build its pinned fixture, not to run the product.

## What stays guarded after the switch

- The Auth verifier still calls the project-pinned Auth endpoint over HTTPS and still
  refuses a bearer it cannot verify. The ref changes; the check does not.
- The release route still requires the trusted key and a fresh verifier check before any
  release write.
- The release-acknowledgement fence, the rights fences and the matter-membership joins are
  unchanged.
