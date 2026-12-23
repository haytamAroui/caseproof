# Reviewed EUR-Lex: operator-only DEV setup

The signed dossier EU panel is optional and is **off by default**. It checks exact explicit FR/NL citations of one reviewed regulation per configured matter. It does not show the source text, search EUR-Lex, decide applicability, amend an existing signed export or enable a provider. The signed response records the Word digest, exact source release and the time of this supplementary check.

Set the following only on the signed standalone DEV host:

- `CASEPROOF_SUPABASE_PROFILE=development` and the existing signed DEV configuration, including receipt key and document rights enforcement.
- `CASEPROOF_REVIEWED_EU_ENABLED=YES`.
- `CASEPROOF_REVIEWED_EU_ROOT`: canonical absolute path to the dedicated protected read-only operator package directory.
- `CASEPROOF_REVIEWED_EU_POLICY_PIN_FILE`: canonical absolute path, **outside that directory**, containing the currently approved lowercase policy SHA-256 followed by an optional newline.
- `CASEPROOF_REVIEWED_EU_POLICY_PUBLIC_KEY`: 64 lowercase hex characters for the reviewed operator Ed25519 public key. Keep the signing private key outside both the web host and evidence package. Pilot, staging, disposable and packaged startup cannot opt in with these flags.

Use the schemas in `infrastructure/legal_sources/eu_reviewed_access.py`. A reproducible **synthetic test-only** package is constructed in `tests/test_eu_reviewed_access.py`; never install that package as reviewed law. No live EUR-Lex capture or reviewed legal approval is shipped by this feature.

1. For the approved matter and regulation, preserve approved FR/NL source objects and human-verified quote layers. Use distinct official OJ and explicitly dated consolidation identities. The signed endpoint does not substitute corrigenda for the enactment. Attach actual independent review, exact CELEX/ELI language/source identity, quote/page layer, and written reuse basis. Official-looking URL, proof of byte integrity and procedural review alone do not establish applicability.
2. Build the shared bounded corpus transport (`encode_corpus_pack`), reviewed edition history catalogue, and canonical `PublicationBinding.receipt_bytes()` objects. The release manifest binds exact SHA-256s of the serialized pack and catalogue, logical pack identity, resource/CELEX/ELI editions and per-provision independent receipt. Store each exact object at `objects/<sha256>`. No URLs are fetched by the runtime. Only a selected matter can use the release.
3. Independently validate the immutable release. The policy links a matter to the exact release manifest SHA-256, records approved named reviewers, approves the exact proof receipts, includes versioned time-bounded per-matter/artifact STORE, EXTRACT and DISPLAY grants, and has its own expiration. Seal the exact policy bytes with the approved key. Place them in `objects/<sha256>` with the raw 64-byte signature at `signatures/<sha256>`. Publish the pin in the separately protected active file only after review. Use atomic local replacements of that pin; do not activate a stale file, reuse receipt metadata as legal approval, or place the signing key in the evidence directory.
4. Only then boot `apps.api.dev_live_entry:app` under the signed DEV profile. Startup validates the whole configured package, bytes and current rights or fails closed. Request evaluation is against that request's active reviewed edition, not the historical frozen report’s old source selection. A specific signed Word revision and current PROCESS rights are verified before any dossier byte is read; only the actual Word is fetched. Current approval and rights are checked again before returning the attested result.
5. To suspend this data, remove the independent active policy pin (all configured EU checks fail closed), or activate a newly signed policy no longer allowing the matter, reviewer or operation. This does not rewrite existing signed dossiers. Frozen receipt metadata remains historical, not renewed permission.

Local verification:

```powershell
python -m pytest -q tests/test_eu_reviewed_access.py tests/test_eu_dossier_routes.py tests/test_eu_reviewed_handoff.py --basetemp "$home/eu-qa-new"
```

The test route uses local synthetic signed fixtures and no network, cloud CI or live writes. A real package still requires actual independent source and rights review. Neither this runbook nor a green fixture run enables production.
