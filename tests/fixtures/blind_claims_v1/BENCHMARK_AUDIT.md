# Benchmark Audit & Post-Failure Changelog (`tests/fixtures/blind_claims_v1`)

## 1. Honest Scope Classification
- **Benchmark role:** `synthetic_regression_benchmark` (NOT yet an independently reviewed blind holdout).
- **Independent Belgian practitioner review:** `pending`.
- **Corpus provenance:** `corpus.json` carries `provenance_verified: false` (`unverified://synthetic-regression-corpus/...`). Texts are synthetic reference excerpts for citation-matching mechanics only — **never** represent them as official authenticated Justel / *Moniteur belge* consolidations.
- **Paid API calls executed during this revision:** **`0`**.

## 2. Documented Post-Failure Edits to `manifest.json`
| Case IDs | Original | Modified To | Reason | Impact |
|---|---|---|---|---|
| `BL-AD-FR-08`, `BL-AD-FR-09`, `BL-AD-NL-08`, `BL-AD-NL-09` | Ambiguous numeric dates (`03/06/2024`, `03/09/2024`) | Written months (`3 juin 2024` / `3 septembre 2024`; `3 juni 2024` / `3 september 2024`) | First offline run returned `needs_context` because `factual_values._date_value()` intentionally abstains on ambiguous `DD/MM` vs `MM/DD` numeric dates when both values are `<= 12`. | Shifted those 4 cases from format-ambiguity abstention to unambiguous date comparison. Disclosed transparently so future runs never treat them as unmodified holdout cases. |
| All 100 cases | Unprefixed IDs (`AD-FR-01`, etc.) | Prefixed with `BL-` | Disjointness test caught ID collisions with `tests/fixtures/accuracy_benchmark_v1/manifest.json`. | Namespace separation only; zero text or label changes. |

## 3. Content-Overlap Audit (Normalized Exact & Near-Duplicate, Threshold Jaccard >= 0.75)
- **Within `blind_claims_v1/manifest.json`:**
  - Exact duplicate `(claim_quote, source_p2)` pairs: **`0`**.
  - Intentionally paired `claim_quote` reuse (same claim tested against a matching vs mismatching source): `4` pairs (`BL-AD-FR-06/07`, `BL-AD-FR-08/09`, `BL-AD-NL-06/07`, `BL-AD-NL-08/09`).
- **Against `tests/fixtures/accuracy_benchmark_v1/manifest.json`:**
  - Exact claim overlaps: **`0`**.
  - Exact non-corpus case source overlaps: **`0`**.
  - Exact shared statutory corpus source overlaps: **`6`** (`BL-LQ-FR-01/05/08` and `BL-LQ-NL-01/05/08` `p2` match `corpus:8.4` `derived_text`, reported transparently rather than suppressed).
  - Near-duplicate overlaps (Jaccard >= 0.75): **`11`** reported automatically by `audit_duplicate_content()`: includes `BL-AD-FR-01/02` vs `AD-FR-05` (`0.800`), `BL-LQ-NL-02/04` vs `MQ-NL-05` (`0.944`), and Belgian Civil Code art. 8.4/8.5 wording divergence (`"Hormis les cas définis par la loi"` vs `"Hormis les cas où la loi en dispose autrement"`, and NL `"worden geleverd"` vs `"geleverd worden"`). This confirms why statutory texts must be loaded from an explicitly pinned corpus artifact rather than hardcoded inline strings.

## 4. Component-Level vs End-to-End Separation
| Layer | Status | Scope |
|---|---|---|
| `component_level.preextracted_only` | Executed offline (`6` cases) | `conflict_pair` receives pre-extracted `val_a`/`val_b` and tests `conflicting_pairs()` only — **never** claimed as raw-text end-to-end extraction. |
| `component_level.raw_text_modules_only` | Executed offline (`66` cases) | `reservation_cue`, `status_mismatch`, `fact_comparison`, `legal_reference` evaluated directly on raw text passages. |
| `end_to_end` (Luna + Decision-1 + full pipeline) | `not_run_requires_authorized_live_luna_and_decision1` | `28` semantic-only cases + `100` Decision-1 semantic judgments + `2` multi-assertion documents (`22` annotated claims, `2-3` independent assertions per paragraph). |

## 5. Planned Live Evaluation Budget (Requires Explicit Approval)
- **Existing models only:** `azure/gpt-6-luna@francecentral` + `azure/decision-1@francecentral` (zero additional models, zero automatic retries).
- **100-claim evaluation:** `13` Luna Pass-1 blocks + up to `13` Pass-2 blocks + `100` Decision-1 calls = **max `126` Requesty EU calls** (est. `\$0.015 - \$0.035`).
- **Document-level multi-assertion extraction (`extraction_documents.json`):** `2` documents × (1 Pass-1 + up to 1 Pass-2 block) = **max `4` additional Luna calls**.
- **Freeze gate:** SHA-256 digests of `manifest.json`, `corpus.json`, and `extraction_documents.json` are locked in `FROZEN_SHA256.json` and checked before every run.
