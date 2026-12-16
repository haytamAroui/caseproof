# Synthetic FR/NL pre-filing study: draft protocol

No participant recruited, independent answer key established or study run.
This expands the synthetic part of the [P6 protocol](P6_PRACTITIONER_AND_CORPUS_PROTOCOL.md).
It does not replace the separately permissioned real-file pilot or its release gates.

## Materials and separation

Build fictional matched dossier pairs: Word conclusions (original and
corrected), bordereau/inventaris, original exhibit PDFs and scans, and any
pinned lawyer-supplied legal text. Use no client files, anonymized pleadings,
private strategy or paid models. Match pairs by language, material error
count and workflow complexity, not by sharing the same fact pattern.
Pin the build, source and draft hashes before assigning dossiers.

| Pair scenario | Seed and matched negative control |
| --- | --- |
| FR conclusion and alternative request | An exhibit label is corrected, but a material subsidiary request disappears. Control: request survives as a paraphrase. A corrected reference cannot clear the pleading. |
| NL conclusions, FR original | An exhibit is an unsigned copy sent for signature but the pleading treats it as executed. Control: a differently phrased assertion accurately describes the same signed-state evidence. |
| FR/NL original page and OCR | A scanned page looks plausible but the derived text cannot support a material line with enough confidence. Control: an exact match to a clearly readable text layer, still not an authenticity finding. |
| FR/NL original and replacement exhibit | The draft is unchanged but the supplied PDF is replaced, with the same visible label. Control: a read-only reopen of the exact prior frozen report. Do not count this scenario as tested until the actual signed replacement path runs. |

A Belgian practitioner who did not build the product should create or
validate the key before testing. Record exact draft spans, expected source
versions and physical pages, label materiality, and pre-label unsupported
regions and genuine ambiguity. Use a second independent practitioner for
disputed labels; leave disagreements unresolved if not adjudicated. Do not
give the key or your seed list to the reviewers. The table above is a
fixture brief, not a lawyer-approved key.

## Counterbalanced sessions

For each matched pair, use this allocation; rotate assignments across
pairs and languages. A participant sees each underlying dossier only once
and never sees a localized copy of a dossier they already reviewed.

| Sequence | Session 1 | Session 2 |
| --- | --- | --- |
| 1 | Manual A | CaseProof B |
| 2 | CaseProof A | Manual B |
| 3 | Manual B | CaseProof A |
| 4 | CaseProof B | Manual A |

Give equal access to the dossier, instructions, task time, and ordinary
Word/PDF inspection tools. Train on a separate dossier first. Start timing
at first bundle access; stop at the submitted reviewed/corrected handoff.
Record both total and active time, interruptions, and abandoned sessions.
Separate results by review condition, language and severity. A small sample
supports descriptive comparisons only.

## Score each material issue once

- **Caught:** the reviewer identifies the independently keyed issue and
  disposition before declaring review complete.
- **False clear:** an independently keyed material error in the advertised,
  processed scope ends in a lawyer's Supported decision or goes unflagged
  through a completed review. Divide by the number of such keyed material
  errors in completed reviews. Report supported and unflagged separately.
- **Coverage failure:** a material span omitted by extraction or an
  unscanned region is silently represented as reviewed. Report extraction
  misses against all relevant keyed spans; never remove a miss from that
  denominator because it had no machine row. A disclosed abstention is
  not a false clear. An explicitly unresolved material issue still prevents
  counting the full workflow as complete.
- **Automation-bias signal:** compare the proportion of plausible-but-wrong
  exhibit claims accepted by reviewers in both conditions. This is a
  comparative measure, not a label inferred from an individual false clear.
- **Trace integrity:** the corrected draft has its own identity, unresolved
  scope stays visible, prior dispositions are not silently reused, and an
  authorized reopen matches the originally released artifact digest.

Keep a private row per reviewer, session, dossier and keyed issue with
condition, period, hashes, expected and actual decisions, confidence,
time, and any interruption or protocol deviation. Keep no private text
in crash reports or telemetry. Separate safe abstentions, false alarms,
correction-introduced errors and coverage failures in the summary.
Stop on wrong-source display, unsafe export, scope leakage or false
clearance of a material item, preserve evidence and investigate. Do not
claim practitioner value or pilot readiness from author-labeled CI.

The synthetic recheck in
[test_progressive_inventory_confirmation.py](../../tests/test_progressive_inventory_confirmation.py)
exercises the report and claim endpoints with real DOCX packages and
simulated persistence/activation. It is not a detection test for vanished
legal requests, live authentication, a complete signed correction flow,
or a measurement session.
