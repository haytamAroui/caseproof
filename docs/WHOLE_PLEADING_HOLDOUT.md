# Whole-pleading holdout: review and scoring

Status: the synthetic FR/NL packet and reporting tool are ready; no reviewers
have supplied results. Do not use the packet as legal authority or advertise
its cases as independent pilot evidence.

1. Give the same unchanged packet privately to approved FR/NL practitioners.
   Collect blind observations and manual timings **before** showing software
   output. Confirm qualifications and independence separately. Seal the
   privately retained baseline artifact (the approved collection of blind
   submissions) before the assisted run.
2. Run an exact commit on the same packet with the intended configuration.
   Preserve full reports privately. Export a normalized visible-output roster
   from those reports (no papering over omissions). The JSON roster uses
   schema `caseproof-holdout-run-v1`, the SHA-256 of the original
   `manifest.json` bytes as `packet_sha256`, the full `commit_sha`,
   and `cases` with `id` and an `outputs` object mapping unique visible
   output IDs to `alert`, `abstain` or `cleared`. Include each case once,
   even when no output was visible. Preserve this roster beside the originals.
   There is no automatic conversion from a product report in this tool.
3. Adjudicate discrepancies independently, using exact Word anchors and
   the actual source edition or exhibit page. Mark `exact_evidence` true
   only if the shown evidence or explicit reason for abstention matches the
   adjudicated target. Unexplained silence does not count as abstention.
   Count wrong-evidence alerts separately from entirely missed issues.
4. Save an adjudication JSON using schema `caseproof-holdout-adjudication-v1`
   with `packet_sha256`, `baseline_sha256`, `run_sha256` and `cases`.
   Every case must have its `id`, `complete: true`, positive
   `manual_seconds` and `assisted_seconds`, `targets`, and
   `unmatched_output_ids`. A target has `id`, `expected` (`issue` or
   `abstain`), `observed` (an output status above or `no_output`),
   `output_id` (null only for no output), and `exact_evidence`.
   Match each frozen output no more than once. Include all unmatched output
   IDs; unmatched alerts are counted separately from other unmatched output.
5. Produce aggregate results in a new file:

   ```sh
   python -m scripts.score_pleading_holdout --packet packet.zip --baseline baseline.json --run frozen-run.json --adjudication adjudicated.json --out summary.json
   ```

The scorer validates declared artifact digests, packet contents, case IDs and
a complete one-to-one output reconciliation. It emits aggregate per-language
counts, times and hashes, not personal names, rationales or case identifiers.
It does not enforce human independence, establish that a roster is the full
raw UI output, verify adjudication quality or infer that assisted timing
benefits will generalize. A separate counterbalanced pilot is still required.
