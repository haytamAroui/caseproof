# FR/NL pleading triage benchmark (v1)

This is a fixed synthetic benchmark for the local pleading coverage panel, not
a legal dataset or independently adjudicated reference standard. It uses eight
Word dossiers (four FR, four NL) and 56 labelled paragraphs, including 16 gaps
intentionally planted in the author's scenario. Several include deliberately
misleading wording in controls. Inline-cited fidelity problems are labelled
"other_layer" and are outside the target of this benchmark, not hits or false
negatives of the citation-gap panel. Their separate count keeps that limitation
visible. These paired languages are not independent replications.

The register is frozen before the measured run. Labels are not passed into the
DOCX parser. Whole-paragraph labels become **unlocated** if an exact candidate
cannot be located inside the expected Word paragraph; missing or split text
cannot silently disappear from the denominators. The scored queue contains only detected passage-level
gaps. Compare the first three passages **per dossier** in document order versus
the same budget in product order (wording cue, then lack of nearby reference,
then document order). Count target hits, target misses, and review slots spent
on non-targets. A control on the full queue is review workload, not a product
finding or a legal error. Tool runtime is not lawyer review time.

Run locally: `python -m scripts.run_pleading_triage_benchmark`. No provider,
network, confidential files, or configuration from an environment file.

## First measured comparison

[Full measurement receipt](PLEADING_TRIAGE_V1_2026-12-04.json).

The complete queue contained all 16 planted gaps. At three passages per
dossier it surfaced 12/16 in priority order versus 8/16 in document order.
That is an improvement at a fixed review budget, not evidence that lawyers go
faster. Each language improved from 4/8 to 6/8. Twelve of 24 priority review
slots still went to controls; wording cues themselves appeared on 10 target
and six control passages. The four targets left outside the budget were
procedural timing or early enforceability claims. Do not tune the score on
this register and present the rerun as an independent evaluation.

All eight synthetic Word packages displayed partial scan status even though
all 56 authored body paragraphs were located and none were omitted by the
candidate budget. The omitted parts reported by the scanner were standard
Word formatting/settings parts. This is a separate coverage-reporting issue;
the benchmark does not relax the parser's conservative policy.

## Practitioner validation still open

Before claiming effectiveness or time saved, obtain fixed, rights-cleared real
FR/NL dossiers and two independent lawyer labels (adjudicate disagreements).
Prespecify materiality and freeze labels before opening product output. Use a
counterbalanced same-reviewer comparison: manual review versus CaseProof on
matched unseen dossiers, not two passes over the same file. Capture per-case
review minutes, material errors missed, unsupported warnings, and reviewer
disagreements separately. Do not mix lexical ranking, substantive citation
fidelity and client acceptance metrics.

## Mixed-paragraph diagnostic

The frozen v1 register and its original totals are unchanged. The separate
mixed-passage register defines an exact target span for each material gap.
A neighboring sentence in the same paragraph uses a review slot but cannot
earn credit. A longer candidate that includes the target without isolating
it also cannot earn credit. This is a conservative claim-boundary diagnostic,
not a measure of whether a lawyer would notice the issue in context.

Run: `python -m scripts.run_pleading_triage_benchmark --register tests/fixtures/pleading_triage_mixed_passages_v1.json`.

In these two synthetic dossiers, both isolated claims entered the queue, but
neither legal conclusion embedded inside a cited span did. Both orderings
therefore found 2 of 4 exact targets, with four slots spent on other
sentences in the same paragraphs. Do not treat those misses as supported,
or use this diagnostic as evidence of general recall or practitioner speed.
