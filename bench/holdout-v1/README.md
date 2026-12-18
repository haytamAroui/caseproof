# Held-out FR/NL case set (v3) and the three-arm runner

The cases and the answer key are **not** in this repository. They are fictional,
authored for one comparison, and kept outside git so a model runner cannot read the
answers and a future run cannot be tuned to them.

| file | sha256 |
| --- | --- |
| `cases.json` (inputs only) | `3182d37c4f52827988343148cb71dab1b2ec5bba6ca630bf90e2ff2a31ccaf63` |
| `key.json` (sealed answers, v3) | `a2fadf78c11bf9e96da11c55214eee34941055ef89a323289701719f48a25c89` |

## Revision record, stated plainly

A first pass (key v2, `5d7b2f45…c680`) produced 12/16. Two expectations were wrong:
article 8.5 is a single sentence under a heading without a full stop, so quoting it
alone is a partial excerpt and the engine correctly abstains rather than passing. Two
drafts (fr-04, nl-04) were also changed to quote article 8.4 so the supported control
would sit on a verified quotation. **Both edits happened after seeing the first
baseline output.**

Those four cases are marked `held_out: false` in the key. They stay in the set as
regression cases and are scored in a separate bucket. The runner reports the two subsets
apart and refuses to merge them (`grade(..., subset="held_out"|"regression"|"all")`).

Recorded results, kept as they were observed:

| run | set | result |
| --- | --- | --- |
| v2 key `5d7b2f45…c680`, first baseline | all 16, before any edit | 12/16 (four misses: the two 8.5 partial excerpts and the two 8.4-draft cases) |
| v3 key, after the documented revision | held-out subset, 12 cases | 12/12 |
| v3 key, after the documented revision | revised cases, 4 | 4/4 |

The held-out figure is the only one that means anything, and it is still weak: labels are
author-seeded, not independently adjudicated, and the same author wrote the cases, the key
and the rules under test. It is a harness check, not an accuracy claim.

## The eight case kinds, per language

| kind | what it tests | quote-level expectation |
| --- | --- | --- |
| true quotation, conclusion it does not support | semantic support | PASS |
| exception ignored ("Hormis les cas où la loi en dispose autrement") | semantic support | UNDETERMINED (partial excerpt) |
| real article quoted, conclusion off-topic | relevance | PASS |
| correct supported conclusion | control: must not be flagged | PASS |
| fabricated quotation | quote fidelity | FAIL |
| exhibit cited on PDF page 1, text on page 2 | page location | UNDETERMINED |
| exhibit that is a scan with no text layer | unreadable evidence | UNDETERMINED |
| faithful paraphrase (FR) / dated-edition request (NL) | control / unresolved version | NO_REFERENCE / UNDETERMINED |

## Runner

Engine baseline, no provider calls, never reads the key:

```sh
uv run --locked python -m scripts.run_holdout_baseline \
  --cases cases.json --corpus corpus-pack --out baseline.json
```

One arm of the comparison (`bench/holdout_arms.py`, `scripts/run_holdout_arms.py`):

```sh
# arm 1: engine only, zero calls
uv run --locked python -m scripts.run_holdout_arms --cases cases.json --arm engine --out arm1.json
# arm 2: extractor, one call per case, records its extractions
uv run --locked python -m scripts.run_holdout_arms --cases cases.json --arm extractor \
  --authorize-billable-calls 16 --replay-out extractions.json --out arm2.json
# arm 3: verifier on the frozen extractions, so only Decision-1 is called
uv run --locked python -m scripts.run_holdout_arms --cases cases.json --arm verifier \
  --replay-in extractions.json --authorize-billable-calls 16 --out arm3.json
```

Guarantees: a hard call ceiling that stops before the extra call; frozen extraction
replay, so any difference between arm 2 and arm 3 is the verifier's; grading counts
caught errors, false alarms, abstentions and wrong anchors, and never promotes a
verdict. Simulated providers are the default and the live path refuses to start
without the harness key and an explicit authorisation; the live ports are not wired
into this script yet.

## Cost: exact deployment rates and a computed maximum

Rates read on 2026-12-18 from Requesty's own model pages, per endpoint (not family
averages), plus the 5% Requesty fee those pages state:

| deployment | input | output | notes |
| --- | --- | --- | --- |
| `azure/gpt-6-luna@francecentral` | $0.12 / 1M | $0.60 / 1M | EU francecentral; cache read $0.012, cache write $0.15; above 272K prompt $0.24 / $0.90 |
| `azure/decision-1@francecentral` | $0.042 / 1M | free | EU francecentral; max output 1K; zero retention |

Verified caps on the calling side, read from the code rather than assumed:

| limit | value | where |
| --- | --- | --- |
| extractor output | `max_tokens: 256` per call | `apps/api/requesty_legal_review.py` |
| verifier output | model max output 1K, billed free | Requesty endpoint page |
| extractor input | 1,000 chars per case | `MAX_DRAFT_CONTEXT` |
| transport retries | none: single attempt, no redirects, no proxy, 12 s timeout | `requesty_legal_review.py` |
| harness retries | none | `scripts/run_legal_review_benchmark.py` |
| call ceiling | refuses before the call that would exceed the authorisation | `bench/holdout_arms.py` |

Worst case for the whole comparison, counting one token per character (deliberately
pessimistic) and 4,000 chars of input per verifier call:

| stage | tokens | cost |
| --- | --- | --- |
| extractor input, 16 calls | 16,000 | $0.00192 |
| extractor output, 16 x 256 | 4,096 | $0.00246 |
| verifier input, 16 calls | 64,000 | $0.00269 |
| verifier output | free | $0.00 |
| two reachability probes on Luna | 2,512 | $0.00055 |
| **subtotal** | | **$0.0076** |
| with Requesty's 5% | | **$0.008** |

So the matrix costs under one cent at published list rates, and **$0.05** authorises it
with roughly six times the headroom. No retry multiplier is applied because the transport
does not retry; if an authorising host adds retries, multiply accordingly.

Still not established: whether this account has negotiated rates or an account-level spend
cap. Only the account's dashboard shows that, and the dashboard needs a sign-in this
environment does not have.
