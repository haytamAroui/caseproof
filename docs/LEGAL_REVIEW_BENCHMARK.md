# Independent legal review benchmark

The default smoke run uses six fixed French and Dutch fixtures: paired draft claims
reconstructed from the public Binche case, plus synthetic allegation controls.
The supplied legal text is an educational paraphrase, not the official
historical wording. No upload, stored matter, or production API is accepted.

The extraction model receives only the complete bounded draft passage and must
quote it in full or abstain. Clipped passages and old snapshots without a
completeness marker require recheck before model advice. Passages that remain
over the bound stay unavailable to the model. Decision-1 receives the exact
draft passage and the entire bounded source. The v2 rubric distinguishes
misstated rules from unsupported facts. It asks for the directly relevant
paragraph in two ways within the same request. If the answers disagree,
CaseProof withholds the advisory. Agreement is not independent confirmation.
Both the labels and the two anchors are graded. The JSON also includes the
deterministic warning baseline. Model output never becomes a durable finding,
review decision, or export authorization.

## Run on a benchmark host

Configure `CASEPROOF_BENCH_REQUESTY_KEY` and an approved regional EU
`CASEPROOF_BENCH_EXTRACTOR_MODEL` in the execution environment. Do not paste the
key into the command, logs, or repository. The Decision endpoint uses the
approved EU routing pattern already used in AZComply; actual model access
depends on the account.

```sh
CASEPROOF_LIVE_LEGAL_BENCHMARK=YES uv run --locked python -m scripts.run_legal_review_benchmark --authorize-billable-calls 12
```

This authorizes **at most twelve** requests without retries. A provider failure
stops the run (exit `3`) and reports the stage and any HTTP status without a
response body. The report distinguishes unevaluated cases from incorrect
results and has no match count when none were evaluated. Exit `1` means a label
or gold anchor was not recovered without a provider failure; exit `2` means
invalid setup or arguments. Even a perfect run on six fixtures does not validate
private-matter use, law firm deployment or legal applicability.

## Dossier review integration

The benchmark and dossier advisor now share the pinned EU Requesty adapter.
A trusted host can explicitly inject a `make_requesty_dossier_advisor(...)`
result into `create_litigation_development_app` as `legal_model_advisor`.
The default app does not set it and the factory never reads environment files.
The host must supply a server-side key, a fresh reference-bound release issuer,
and an atomic, durable call reservation policy. The issuer validates consent
and processor scope; the reservation must charge the applicable matter/run
budget across workers. Capability checks do not reserve calls, and denied or
uncertain outcomes do not justify automatic retries. These host policies are
not provided or activated by this adapter.

The reviewer opens a legal finding and sees the destination only when the
host confirms access and an untruncated pinned source. The availability
check is read-only and does not invoke a model. An explicit request then
runs the two steps. The server checks authorization before each provider
call and again before returning; the browser checks scope, exact anchors,
and that neither approval nor release was asserted. Advice is not saved
as a receipt or used to make a release decision. A new draft requires a
new review of its own snapshot.

The next gates are a real public-provider benchmark followed by a signed
staging review/correction/recheck acceptance. Passing local tests with
provider doubles is not evidence that the actual provider performs well
or that confidential-matter processing has been approved.


## 4 December 2026: selected-reference live rerun

The current application code at `da0cb1d7` matched 9/12 labels **and** required
anchors on the fixed `challenge-v1` fixtures, versus 7/12 on the earlier
pre-hardening run. The same fixtures were reused, but the rubric and local
coverage checks had changed; this is a regression comparison, not a held-out
accuracy result. All fixtures ran, with 18 provider requests, no retries and
no private inputs, using the existing France Central Luna and Decision-1
models. The per-case [sanitized receipt](LEGAL_REVIEW_CHALLENGE_V1_2026-12-04.json)
records no credentials, requests or private text.

- Four of six planted adverse claims received a warning with the golden
  passage; three also matched the exact warning category. The remaining
  warning confused an unsupported extrapolation with a rule overstatement.
- Two adverse claims produced `uncertain_source_relevance`. No source was
  chosen and neither claim was cleared. They still require manual review.
- No warnings on the three faithful controls. All three explicitly incomplete
  sources correctly abstained locally without model calls.

This does not establish accuracy on confidential cases, legal applicability,
or practitioner productivity. Independent labeling and signed staging
acceptance remain open.

## 4 December 2026: v3 follow-up on the same fixtures

At `bc373ae7`, v3 explicitly distinguishes normative scope from the scope of
factual evidence and asks for the paragraph containing the decisive limitation.
The two-paragraph agreement requirement remains unchanged. One limited rerun
used 18 EU Requesty calls, no retries or client files. [Sanitized v3 receipt](LEGAL_REVIEW_CHALLENGE_V1_V3_2026-12-04.json).

- **10/12 exact** versus the preceding v2 run's 9/12. All three original misses
  matched: omitted exception, distinction between two procedural acts, and
  extrapolation from one item to a whole shipment.
- **Two new abstentions**: an unsigned-draft claim received two different
  paragraph choices; a faithful conditional claim received a paragraph from
  one question and no paragraph from the other. Neither was cleared.
- All three explicit missing-source fixtures still abstained without sending
  text. The 12 cases are unchanged; this is a targeted rerun, not independent
  validation or a guarantee of better real-world accuracy.

## 4 December 2026: v4 source selection, 12/12 on the fixed challenge

At `ce0268e2` the second evidence question explicitly treats a faithful
paraphrase as something a paragraph can confirm and rules out distractors
about different transactions. The finding categories and exact paragraph
agreement requirement are unchanged. The mode still withholds advice on
disagreement. [Sanitized v4 receipt](LEGAL_REVIEW_CHALLENGE_V1_V4_2026-12-04.json).

- **12/12 exact** on this run, versus 10/12 on v3. Both previously withheld
  cases recovered, with no regressions in the ten other cases on this run.
- Six expected warnings and three faithful controls matched both label and
  required anchors. The three explicitly missing sources still abstained
  locally. The run used 18 EU Requesty calls, no retries and no client files.
- This is calibration on the same fixtures, not a held-out score, a
  repeatability guarantee, or practitioner accuracy evidence.

## 4 December 2026: fresh-v1, first run without prompt changes

`fresh-v1` is a separate, fixed synthetic set (six FR and six NL excerpts),
committed at `cc3fc5f8` before the run. The v4 application verifier, decisions,
and scoring were unchanged. The excerpts and labels were authored for this
evaluation and are not independently adjudicated or full client pleadings.
[Sanitized measurement receipt](LEGAL_REVIEW_FRESH_V1_2026-12-04.json).

- **9/12 exact**: 6/6 planted adverse cases and 3/3 faithful controls matched
  their required labels and anchors. FR 5/6; NL 4/6.
- **0/3 precise missing-context diagnoses**: all three were safely withheld
  as uncertain source relevance instead. The Dutch tariff example declares
  an annex missing using subordinate-clause word order; the local scanner
  did not stop the model calls. The other two lacked any relevant source
  excerpt: both evidence questions returned no paragraph, while the finding
  field proposed no issue. The server withheld both. No missing-source case
  was cleared or given an adverse label in the final response.
- 24 provider calls, no retries, no private text or workspace data. Focused
  tests: 60 passed and Ruff clean. No push or deployment.

These three misses are gaps in recognizing and explaining unavailable evidence,
not wrong accepted advisories. Improve missing-source handling without
presenting a new run on these now-seen cases as unseen validation.

Run the frozen suite with `--suite fresh-v1 --authorize-billable-calls 24` and
the usual live benchmark environment. Do not mix this score with the original
challenge or the whole-document prioritization benchmark.

## 4 December 2026: fresh-v1 replay with missing-evidence policy

At `1ac36942`, the unchanged v4 model rubric plus `legal-evidence-v2`
matched **12/12** on the now-seen fresh suite (initial untouched result 9/12).
The Dutch missing annex now abstains locally, before either model request.
Where both evidence selections say no usable paragraph, the server reports
insufficient context instead of accepting any nominal warning or "no issue."
Disagreement between a paragraph and "none," or between different paragraphs,
still requires manual review. 22 EU requests, no retries, no private text.
[Sanitized measurement receipt](LEGAL_REVIEW_FRESH_V1_REPLAY_2026-12-04.json).

The follow-up boundary audit also rejects malformed frozen source tables,
blank source or draft text, and responses that mix insufficient context with
a substantive anchored advisory. The browser refuses unmarked source
completeness and distinguishes insufficient context from selection
disagreement, explicit omission and unavailable advice. A provider timeout
returns a fixed reason and no advisory, with no error body forwarded and no
retry or decision write. The release and immutable snapshot checks were not
relaxed. 368 Windows-compatible Python tests, 145 Vitest tests, 12 loopback
Edge tests, affected lint and compiled build passed. These later hardening
checks were local; the live receipt refers to `1ac36942` only.

Agreement by the same model on the same text is not independent confirmation.
The replay score is not a new held-out measurement or practitioner acceptance.

## Separate FR/NL challenge suite

The original six-case run remains the default smoke check. The fixed, synthetic
`challenge-v1` suite adds twelve cases, split evenly between French and Dutch.
It covers overstatement, unsupported inference, faithful phrasing, and
abstention when key context is missing. The examples assert no real law and
contain no client material. The expected label and source paragraph are kept
out of model requests.

If the pinned source explicitly declares a required reference missing from the
extract, CaseProof abstains locally before sending any text to either model.
It highlights the exact omission notice, not evidence against the claim. If it
finds no such marker, Decision-1 can still abstain after exact draft extraction. The receipt
records the origin of each abstention. Extraction and provider failures are
not correct abstentions. Results on this authored test set still
need independent reviewer validation and do not measure production accuracy.

Run it separately with explicit approval for up to 24 calls:

```sh
CASEPROOF_LIVE_LEGAL_BENCHMARK=YES uv run --locked python -m scripts.run_legal_review_benchmark --suite challenge-v1 --authorize-billable-calls 24
```
