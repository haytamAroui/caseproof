# Measuring Belgian statutory verification

This is an offline *development* benchmark, not an opinion on Belgian law. The checked-in inputs and labels use the project's synthetic Belgian reference pack; the native run neither acquires legislation nor calls Luna or Decision‑1. There is no professionally adjudicated holdout in this repository. A successful command is not permission to file a submission.

## Reproduce the baseline (repository root)

```console
python -m scripts.run_statutory_benchmark --verify
python -m scripts.run_statutory_benchmark --engine --output dev-engine-report.json
python -m scripts.run_statutory_benchmark --blind-packet --output dev-model-inputs.json
python -m scripts.run_statutory_benchmark --score captured-observations.json --output score-report.json
```

The scorer refuses to overwrite a result. The input and label files are separately pinned by SHA-256. Regeneration is a deliberate version change: inspect the diff, update the pins and changelog, and invalidate comparisons to the old run; do not rewrite fixtures to turn a failing metric green. Reproduce the two development manifests with `python -m scripts.prepare_statutory_dev_fixtures`.

**Source-identity re-pin:** the post-A/B integration changed the synthetic pack digest from `a0e84209…` to `50e8502c…` after the public registry identities and synthetic provenance labels were corrected. The 100 fixture input records change only in that digest; no submitted wording, source paragraph, expected outcome or freeze rule changed. The separately frozen label SHA-256 stayed `9916e10156f669e11532ce4d9d2a745fb06778fde327d1378a295ce68d88bc31`. Replay outputs tied to the previous input fingerprint are not compatible.

There are **50 paired scenarios / 100 language cases**, not 100 independent legal questions: per language 10 faithful quotes, 10 altered quotes, 8 unavailable historical editions, 8 correct quotations followed by unsupported conclusions, 7 contractual/non-statutory distractors, 7 unsupported or unavailable controls. One pair repeats a citation at a different span; the two occurrences must not collapse. A missing edition is not evidence that an article never existed. No whole Judicial Code coverage or Belgian-law proficiency is implied. The seven distractors have no semantic ground-truth advice, but still measure spurious engine detections.

## What is actually measured

| Lane | Evidence | Measures |
|---|---|---|
| Engine | Frozen legal-check result with rows for each location and any scope limitations | Recall against *all* labeled targets; observed precision; exact article, verdict and edition; substitutions, false clears, unavailable or partial scope. A missing pack is visible, not a successful quote check. |
| Raw Decision‑1 | Captured v6 provider answer, prior to safeguards; source paragraph options from the #292 benchmark | Semantic warning recall, unjustified warnings, false clears, abstention and matched-language differences. No positive “legal support verified” is inferred from “no issue suggested.” |
| Combined | Actual advisory disposition after safeguards | Same semantic metrics, separately from raw AI. Do not copy the engine result to fill this lane. |
| Human | Recorded reviewer decision for the same input/revision, mapped to the three rubric dispositions | Same metrics; don't use the person who wrote the reference label to stand in as an independent product reviewer. |

Each observation is unique on `(id, lane)` and carries the input fingerprint, which includes case ID, locale, pack, exact wording/paragraphs and rubric. The `evidence_ref` references the capture for that lane; retain its original securely. The offline scorer validates syntax and binding, **not the identity of a reviewer or the authenticity of a receipt**. When scoring signed-workflow captures, independently verify the signed manifest and its case, brief, snapshot, decisions and corpus-pack bindings first. Use the actual observed `edition_source` (original bytes *and* derived text), not an edition inferred from the current corpus. Legacy observations without it can exercise dev fixtures but must not score a fully grounded private target as correct. Don't send legal texts to an AI without affirmative source rights and revision-specific authorization.

Minimum record shape:

```json
{"id":"B029-fr","lane":"combined","input_sha256":"<input hash from blind packet>","state":"evaluated","evidence_ref":"<SHA-256 of archived capture>","result":{"disposition":"warning"}}
```

The file passed to `--score` is a JSON **array** of such records. Engine `result` is the native legal-check object; raw `result` is the original v6 `{"answers": {...}}` or a captured `{"state":"not_evaluated","reason":"insufficient_context"}`. For human/combined specify `warning`, `abstain` or `no_issue_suggested`. Mark a transport failure as `state:"failed"`, a policy refusal as `"refused"`, and an intentional bypass as `"skipped"`; an absent record is `"missing"`. Never label a failed transport as a justified abstention.

Reports include counts, numerator/denominator and Wilson intervals; a zero denominator yields `null`, never perfect accuracy. Recall over **all** labeled cases is separate from results among completed cases. Compare FR/NL on matched pairs only; zero parity gap can mask wrong answers on both sides. Inspect critical false-clear and substitution IDs individually. Wilson intervals are descriptive at the observed denominator: do not treat multiple occurrences, shared provisions or translations as independent trials.

### Draft locations are not source verifications

The no-pack, empty-pack and quarantined-pack controls (B048–B050 in each language) contain real citations in the **draft**. The first implementation returned before parsing and missed all six, even though its refusal to attest the law was correct. No input, frozen answer or acceptance threshold changed. New native runs preserve an explicit syntax-only inventory with exact Word region and character offsets; positions, including repeated mentions, are never inferred from the answer key. Over-limit regions and omitted locations are declared. Neither a source lookup, a positive/negative legal finding, nor an AI opinion follows from this inventory.

Read these separate denominators when comparing runs:

- **Citation recall:** exact region/start/end and article, divided by *all* labeled draft occurrences, including unavailable sources and missing or failed runs. A missing, shifted or spurious location is not credited. `missed_occurrence_case_ids` identifies the affected cases.
- **Decisive source outcome:** correctly bound edition/text plus exact PASS/FAIL, divided by *all targets expected to support a decisive textual check*. A correctly recognized article with unavailable text is not a successful source verification. A missing response to a decisive target remains in the denominator.
- **Correct no-source abstention:** explicit location under an unavailable scope, with no checked row or source, divided by *all expected UNASSESSED locations*. An old empty report or case-wide error alone earns no credit. `exact_engine_outcome_all_targets` combines exact expected row outcomes and these explicit abstentions; it does not count them as certifications.

The development fixture has **44 locations per language**, including **30** expected decisive results and **3** explicit no-source abstentions. The other **11** expect unresolved or absent-in-this-pack outcomes; they are not affirmative attestations. A successful synthetic replay still cannot qualify a legal source, approve an AI lane, or establish commercial readiness.

**Precision and routing on this frozen development cohort:** case-level diagnostics keep all extra statutory candidates in the precision denominator. After source-independent location recovery alone it was 44/47 in each language. The additional structural rules route *explicit* contractual/internal-rule references to a visible named-document queue (not an identified or verified exhibit) and avoid double-counting an identical article-number header at the start of a uniquely bound quote. They do not suppress a different article, a second binding, a later cross-reference or an independently parsed statutory citation. Result: **44/44 FR; 44/45 NL** precision, **44/44 FR and NL** recall, unchanged inputs/labels. NL B037 deliberately remains unresolved: ‘the contract refers to Article 7.1’ does not say the article belongs to that contract. Its extra warning is counted. Old frozen reports are not rewritten; without an available source, the syntax-only inventory reports supported explicit forms, not complete detection of all possible legal allusions.

## Private lawyer-reviewed acceptance (outside Git)

1. Two Belgian practitioners capable of reviewing the relevant language(s) independently label unseen scenarios blind to engine, AI and each other's output. Freeze input/label hashes and the adjudication rubric before collecting predictions. Adjudicate disagreements separately; keep pending/disputed cases in the manifest and report excluded counts. Secure independent attestations and links to the original official publication.
2. Keep the private inputs and labels disjoint from tuning data. The scorer rejects exact normalized duplicates of development claims or evidence paragraphs (changing only the proposition cannot make a reused source paragraph blind); a human must also check paraphrases, translations, legal proposition overlap and campaign reuse. Do not obtain “blind” data merely by translating the public dev examples.
3. For each grounded target pin act, article, language, date-relevant edition, acquisition/source class, original bytes and derived-text digest to the consented corpus snapshot. Include amended/repealed text, transition boundaries, wrong act, paragraphs, exceptions, irrelevant statutes, no-source controls and text-correct but legally unsupported conclusions. Test Judicial Code plus Books 5/8 explicitly against actual rights-cleared coverage; a fixture title or an unverified acquisition is not source authority.
4. Provide separate input/label JSON manifests in the same schema with `origin:"private_for_review"`; each private label has `review_status:"adjudicated"|"pending"|"disputed"` and adjudicated rows have an `adjudication_receipt` reference. Grounded targets additionally require a full `edition_source` projection equal to the one exported by that frozen revision. Replay four independently captured lanes with `--cases ... --labels ... --case-pin ... --label-pin ... --score ...`. Do not dispatch public or paid calls from this scorer.
5. Predeclare acceptable thresholds, minimum sample sizes, review time and abstention burden. Investigate every critical false clear or wrong edition, then re-evaluate on a *fresh* holdout. The report never sets release approval. Independent reviewer identity, permission, actual legal validity and commercial readiness require separate verification.

**Browser evidence:** the Chromium probe now observes the actual `POST /dossier/checks` response before navigation and independently reads `GET /dossier?snapshot_hash=…`. It matches case, brief, snapshot, findings and every legal occurrence/span, including the edition projection if supported. No second POST, body logging or inferred parity. Regression: `pytest -q tests/test_statutory_benchmark.py tests/test_statutory_browser_parity.py`. For the isolated browser capture (not DEV), set `CASEPROOF_TEST_CHROMIUM_PATH` to an installed Chrome/Chromium executable and run `pytest -q tests/test_statutory_chromium_capture.py`.
