# Independent legal review benchmark

The runner uses six fixed French and Dutch fixtures only: paired draft claims
reconstructed from the public Binche case, plus synthetic allegation controls.
The supplied legal text is an educational paraphrase, not the official
historical wording. No upload, stored matter, or production API is accepted.

The extraction model receives only the draft context and must return an exact,
unique quotation. Decision-1 receives the anchored assertion, the context and
the entire bounded source, then selects the exact source paragraph itself.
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

This authorizes **at most twelve** requests. Calls are not retried. Missing
credentials, invalid anchors and provider failures cannot be counted as
successful results. A nonzero exit means at least one test label or gold
anchor was not recovered. A good score on six fixtures is not validation
for private matters, law firm deployment or legal applicability.
