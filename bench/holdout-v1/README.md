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

## Cost: no maximum is stated yet

A maximum needs the exact per-deployment rate for `azure/gpt-6-luna@francecentral` and
`azure/decision-1@francecentral` as billed on this account. The Requesty catalogue pages
publish family rates (`gpt-6-luna` $0.05 per 1M in, $0.25 per 1M out; `microsoft/decision-1`
$0.042 per 1M), but they do not price the Azure `@francecentral` deployments the harness
calls, and a catalogue rate is not a bill.

Blocked here: this environment has no Requesty credential, so even a free model listing or
billing read cannot be made from it, and the key is not mine to handle. The account holder
has to read the rate from the Requesty dashboard (or the Azure invoice) and confirm it.

What the bound will be built from once that rate exists, all of it already measurable:

| quantity | value | where it comes from |
| --- | --- | --- |
| extractor calls | 16 | one per case |
| verifier calls | 16 | one per case, replayed extraction |
| probe calls | ≤ 2 | one per deployment, reachability |
| extractor input | ≤ 16,000 chars | `MAX_DRAFT_CONTEXT` = 1,000 per case |
| verifier input | ≤ 35,200 chars | draft + bounded article + source options |
| retry limit | to be set by the authorising host | the runner stops on `CallCeilingExceeded` |
