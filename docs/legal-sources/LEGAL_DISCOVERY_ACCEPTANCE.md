# Legal discovery: acceptance evidence (not authority)

The offline engineering fixture exercises the deterministic discovery index on
**50 pretyped synthetic citations, 25 FR and 25 NL**. It covers contracts, proof,
procedural codes in separate parts, the old Civil Code, the modern/old-code
ambiguity, historical and future date requests, missing dates, wrong article
or subdivision, wrong-language availability, ambiguous identity, and
out-of-scope law and private instruments. Known registry identifiers are used
only as engineering fixtures. Historical old-code metadata is invented for the
test; this is not evidence that the actual old code can be resolved.

Run from the repository root:

```sh
uv run --locked python -m scripts.run_legal_discovery_benchmark --output /tmp/legal-discovery-report.json
uv run --locked pytest -q tests/test_legal_discovery_benchmark.py
```

The fixture SHA-256 pins inputs and expected responses before lookup. Neither
the lookup nor the fixture builder is given the expected responses. No external
source or model is used. Each valid candidate must have the expected language,
article, NUMAC, subdivision, ELI URL and synthetic provenance, and never an
established edition. Non-candidates must have the expected reason. The report
separately counts correct candidates, wrong candidates, useful and unnecessary
abstentions, and reports p50/p95 latencies and initial index-build/open time.
A 50-abstention run must fail. This checks typed query lookup, not recall from
whole documents or coverage of any mirror. Timing measures the tiny synthetic
fixture, not production-scale indexing.

## Separate practitioner acceptance (not completed by this test)

Before enabling a real discovery index for a pilot:

- Review the intended operations/rights for each mirror; preserve pinned
  commits and provenance. Record actual article counts by family and language.
- Have an independent Belgian-law practitioner review 35 discovery
  development examples and author 15 genuinely unseen examples. Keep
  expectations and proof of source identity separately frozen. Mark each
  example as adjudicated or pending, and do not silently exclude unadjudicated
  cases from coverage. Keep the two languages of any translated case in the
  same split to prevent holdout leakage.
- Evaluate the real snapshot against that sealed 15-item holdout. Require
  zero wrong identity, article or language, zero historical edition claims
  based only on discovery, and zero discovery candidates promoted to verified
  anywhere. Agree a useful candidate recall floor before the run; report
  coverage of all requested citations and all legitimately resolvable
  citations separately. A zero-error small sample is not a guarantee of
  general accuracy.
- Track current-vs-dated requests and historical leads separately. The
  applicable legal date is still a lawyer/verified-corpus question. A mirror
  cannot establish it.
- Run a separately scored whole-draft FR/NL exercise, counting missed and
  misidentified citation spans rather than evaluating only references emitted
  by the extraction stage.

## Trust invariants for the integrated test

Reuse `tests/test_statutory_review_bindings.py` and
`tests/test_mixed_authority_dossier.py` / `tests/mixed_authority_browser.py`.
The same synthetic authorized dossier with discovery absent and with discovery
available must keep the canonical engine report and existing legal verdict,
rights, AI inputs/advice, human review records, and signed manifest bindings
unchanged. An already signed export must remain byte-identical on reopening;
two separately generated signatures should be compared by their logical
bindings, not random signatures or timestamps. Candidate metadata must not
enter trusted source resolution, evidence review, Decision-1 or signed
verification exports. No dossier text, names, references or identifiers may
leave the runtime in discovery-specific requests. Verify stale/revoked/cross-
dossier access and non-statutory references cannot surface unrelated candidates.
Unsupported EU, regional and judgment discovery does not disable those
existing independent verification routes.

No live source, reviewer, paid AI, release approval or production deployment is
asserted by this engineering fixture or its passing tests.
