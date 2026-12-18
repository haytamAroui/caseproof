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

Those four cases are therefore marked `held_out: false` in the key and excluded from
the held-out score. They remain in the set as regression cases. The honest numbers are:

- held-out subset (12 cases): 12/12 quote-level expectations matched;
- whole set including the four revised cases: 16/16.

Labels are author-seeded and not independently adjudicated, the same convention the
repository already uses for its seeded review benchmark. Neither number is an accuracy
claim: the same author wrote the cases, the key and the rules under test.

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

## Cost bound for the paid run

Sixteen cases cost 16 extractor calls and 16 verifier calls, plus at most 2 probe calls.

| stage | worst-case input | worst-case output |
| --- | --- | --- |
| extractor (16 calls) | 16,000 chars (draft bound 1,000) | 6,400 chars |
| verifier (16 calls) | 35,200 chars (draft + article + options) | 1,000 chars |

Counting one token per character as a deliberately pessimistic bound, and using the
public Requesty list rates for `gpt-6-luna` ($0.05 per 1M in, $0.25 per 1M out) and
`microsoft/decision-1` ($0.042 per 1M), the whole matrix is about **$0.004**: under half
a cent. Authorising **$0.05** leaves more than ten times the headroom for retries and a
probe; even if the account's Azure deployment rate were a hundred times the list rate,
the run stays under **$1**.

Blocker on exact pricing: the Requesty catalogue pages publish rates for `gpt-6-luna`
and `microsoft/decision-1`, but not the Azure `@francecentral` deployment rates the
harness actually calls. The account's billing page has to confirm those before a
budget is fixed; everything above is an upper bound built from public list prices.
