# Held-out FR/NL case set v1

The cases and the answer key are **not** in this repository. They are fictional,
authored for one comparison, and kept outside git so a model runner cannot read the
answers and a future run cannot be tuned to them.

Commitments, so anyone can tell later whether the files they hold are the ones this
run used:

| file | sha256 |
| --- | --- |
| `cases.json` (inputs only) | `9d97b4f8b49dabd7ef57987309c6d2d5629513600e85899c9ee468aa800f0f6d` |
| `key.json` (sealed answers) | `51f83cfa15bed578f824948ac3d2d9c4e5b4694790c467b1f8247f2adc1625f9` |

Ten cases, five French and five Dutch, one per language of each kind:

1. a true quotation followed by a conclusion it does not support (article 8.4);
2. a fabricated quotation attributed to article 8.5;
3. an exhibit cited on PDF page 1 whose text sits on page 2;
4. an exhibit that is a scan with no text layer;
5. a faithful paraphrase with no quotation at all (French), and a quotation
   requesting a dated edition the chosen corpus does not hold (Dutch).

Labels in the key are author-seeded and not independently adjudicated, the same
convention the repository already uses for its seeded review benchmark.

## Baseline (engine only, no provider calls)

```sh
uv run --locked python -m scripts.run_holdout_baseline \
  --cases /path/to/cases.json --corpus /path/to/corpus-pack --out baseline.json
```

The runner never reads `key.json`; scoring is a separate step against the sealed key.
The baseline on this set matched all ten reference-level expectations. That number is
a harness check, not an accuracy claim: the same author wrote the cases, the key and
the rules under test.

## What the paid arms would cost in calls

Three arms over the same ten cases: engine only (0 calls), engine plus extractor
(1 call per case, 10), engine plus extractor plus Decision-1 (2 calls per case, 20).
Thirty provider calls in total. The existing harness authorises calls per run and
stops on the first provider failure, so this is three authorised runs, not one.

Provider pricing is not recorded anywhere in this repository. Per-call cost has to
come from the Requesty account before any budget is agreed.
