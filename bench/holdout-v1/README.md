# Held-out FR/NL case set (v2)

The cases and the answer key are **not** in this repository. They are fictional,
authored for one comparison, and kept outside git so a model runner cannot read the
answers and a future run cannot be tuned to them.

Commitments, so anyone can tell later whether the files they hold are the ones this
run used:

| file | sha256 |
| --- | --- |
| `cases.json` (inputs only) | `3182d37c4f52827988343148cb71dab1b2ec5bba6ca630bf90e2ff2a31ccaf63` |
| `key.json` (sealed answers) | `5d7b2f452252d4de19d2fc2f34e5d7a01af22141e24740e1ce06c75c7d0ac680` |

Sixteen cases, eight French and eight Dutch, the same eight kinds in each language:

| kind | what it tests | quote-level expectation |
| --- | --- | --- |
| true quotation, conclusion it does not support | semantic support | PASS |
| exception ignored ("Hormis les cas où la loi en dispose autrement") | semantic support | UNDETERMINED (partial excerpt) |
| real article quoted, conclusion off-topic | relevance | PASS |
| correct supported conclusion | control: must not be flagged | PASS |
| fabricated quotation | quote fidelity | FAIL |
| exhibit cited on PDF page 1, text on page 2 | page location | UNDETERMINED |
| exhibit that is a scan with no text layer | unreadable evidence | UNDETERMINED |
| faithful paraphrase without a quotation (FR) / dated-edition request (NL) | control / unresolved version | NO_REFERENCE / UNDETERMINED |

Labels in the key are author-seeded and not independently adjudicated, the same
convention the repository already uses for its seeded review benchmark.

## Baseline (engine only, no provider calls)

```sh
uv run --locked python -m scripts.run_holdout_baseline \
  --cases /path/to/cases.json --corpus /path/to/corpus-pack --out baseline.json
```

The runner never reads `key.json`; scoring is a separate step against the sealed key.
On this set the baseline matched all sixteen quote-level expectations. That is a
harness check, not an accuracy claim: the same author wrote the cases, the key and the
rules under test.

One behaviour is worth keeping in mind when reading the result: the engine treats a
quotation of article 8.5's single sentence as a partial excerpt, because the article
heading carries no full stop. Two semantic targets therefore sit on an engine
abstention rather than a PASS, which is correct and is recorded in the key.

## What the paid arms need, as the code stands today

- **Suites are fixed in code.** `scripts/run_legal_review_benchmark.py` runs
  `smoke`, `challenge-v1` or `fresh-v1`, all defined in that module. The held-out file
  cannot be passed as a suite; a `holdout-v2` entry (or a small adapter) has to be
  added before either model arm can run on these cases.
- **No extraction replay.** `application/litigation/legal_model_pipeline.py` calls the
  extractor and then the verifier per case. Nothing caches or replays an extraction,
  so arm 2 and arm 3 would each call Luna afresh and Decision-1's isolated effect
  cannot be measured. Freezing arm 2's extractions to a file and letting arm 3 replay
  them is the missing piece, and it is a small, call-free change.
- **Call cap.** `--authorize-billable-calls N` must be at least the number of calls the
  run will make or the script refuses to start; the run records
  `provider_attempt_count`. Sixteen cases cost 16 calls for the extractor arm and 32
  for the extractor plus verifier arm, so a single authorised run per arm needs those
  numbers, not the twelve the old six-case suites used.
- **Rates.** No per-call price for `azure/gpt-6-luna@francecentral` or
  `azure/decision-1@francecentral` exists anywhere in this repository. A budget figure
  has to come from the Requesty account; anything else would be invented.
