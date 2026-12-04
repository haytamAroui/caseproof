# Independent legal review benchmark

The runner uses six fixed French and Dutch fixtures only: paired draft claims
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


## Separate FR/NL challenge suite

The original six-case run remains the default smoke check. The fixed, synthetic
`challenge-v1` suite adds twelve cases, split evenly between French and Dutch.
It covers overstatement, unsupported inference, faithful phrasing, and
abstention when key context is missing. The examples assert no real law and
contain no client material. The expected label and source paragraph are kept
out of model requests.

For an abstention to count as correct, extraction must recover the full draft
passage. The coverage check may then withhold the verdict if the pinned passage
explicitly says a required reference is missing from the extract. It highlights
that exact text as a coverage notice, not as evidence against the claim. If it
finds no such marker, Decision-1 can still abstain independently. The receipt
records the origin of each abstention. Extraction and provider failures are
not correct abstentions. Results on this authored test set still
need independent reviewer validation and do not measure production accuracy.

Run it separately with explicit approval for up to 24 calls:

```sh
CASEPROOF_LIVE_LEGAL_BENCHMARK=YES uv run --locked python -m scripts.run_legal_review_benchmark --suite challenge-v1 --authorize-billable-calls 24
```
