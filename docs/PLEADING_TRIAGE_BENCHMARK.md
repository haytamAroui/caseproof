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
cannot be matched; a missing or split paragraph cannot silently disappear
from the denominators. The scored queue contains only detected passage-level
gaps. Compare the first three passages **per dossier** in document order versus
the same budget in product order (wording cue, then lack of nearby reference,
then document order). Count target hits, target misses, and review slots spent
on non-targets. A control on the full queue is review workload, not a product
finding or a legal error. Tool runtime is not lawyer review time.

Run locally: `python -m scripts.run_pleading_triage_benchmark`. No provider,
network, confidential files, or configuration from an environment file.

## Practitioner validation still open

Before claiming effectiveness or time saved, obtain fixed, rights-cleared real
FR/NL dossiers and two independent lawyer labels (adjudicate disagreements).
Prespecify materiality and freeze labels before opening product output. Use a
counterbalanced same-reviewer comparison: manual review versus CaseProof on
matched unseen dossiers, not two passes over the same file. Capture per-case
review minutes, material errors missed, unsupported warnings, and reviewer
disagreements separately. Do not mix lexical ranking, substantive citation
fidelity and client acceptance metrics.
