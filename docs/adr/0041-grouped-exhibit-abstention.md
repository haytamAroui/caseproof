# ADR 0041 - Abstain on grouped exhibit references

**Status:** Proposed. Independent human review required before merge. Extends
[ADR 0022](0022-verification-contract-report.md); no schema, approval or legal rule.

Existing reference findings keep their exact identities. A plural label followed
by number-group syntax (for example FR “Pièces 1 à 3, 8 et 9” or NL “Stukken 1 tot
en met 3, 8 en 9”) can be only partly detected. Do not expand ranges, bind later
numbers, or treat those uploads as uncited. While at least one group candidate is
present in scanned Word text, the reconciliation report withholds only the
upload-not-detected observation. Explicit labels, missing uploads and confirmed
bindings are otherwise unchanged. A group warning is not evidence that every
possible grouping was found.

The optional signed coverage field holds up to 20 verbatim prefixes of 240
characters with the Word part and derived representation offset, plus the total
candidate count and a clipped indicator. Reuse the same preserved draft text and
processing boundary as the existing reconciliation. Never use PDF text, inventory
text or filenames to invent pleading groups. Render as plain text in the existing
authorized panel; treat the field as confidential when included in reviewed
export coverage. Do not add analytics, logging, caching or independent retrieval.
Existing frozen reports omit the field and still render. Existing artifact bytes
are not regenerated.

**Review scope:** inspect source identity, limits, authorization, compatibility and
wording in the frozen report, browser panel and scoped exports. Rollback removes
the optional observation on new snapshots; historical receipts remain unchanged.
Regression artifacts are synthetic and do not establish group recall or pilot
readiness.
