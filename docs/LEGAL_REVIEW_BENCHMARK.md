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

## Dossier review integration

The development app can accept a trusted `DossierModelAdvisor` composition.
The default app does not set it; there is no unrestricted environment flag or
browser-supplied provider credential. A production-like host must provide
an authorized destination, real QAE/Decision providers, and a fresh,
reference- and snapshot-scoped content-release issuer. That issuer must
enforce the matter's consent, allowed processors and request budget.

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
