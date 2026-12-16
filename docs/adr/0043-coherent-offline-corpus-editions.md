# ADR 0043: Keep a dossier's offline corpus edition coherent

Status: proposed, independent review required before merge.

## Problem

The offline corpus stores versions by article and language. Two individually
unambiguous matches may still represent different editions of the same act.
A dossier with one FR article captured in v1 and its NL counterpart captured
in v2 must not silently use both as if they were one edition.

## Decision

New signed dossier checks use the existing corpus owner's per-act selection.
If the pack declares multiple versions for an act and no version is selected,
an existing reference is unresolved even if there is exactly one match for
that article and language. An explicit selection never falls back to another
edition, article or language. An article absent in every edition remains
distinct from an existing article missing in the selected edition. If only
one edition is present, the existing capture check remains available.

The edition selection, artifact provenance and hashes already contribute to
the pack identity and dossier snapshot. This does not resolve applicability
on the date of the facts, infer effective intervals, authenticate captures,
or evaluate claim support. It does not fetch Justel or expose more data.
No API shape or access policy changes. Old frozen dossiers retain their
original results. Standalone offline pack replay keeps its original resolver
behavior and engine identity; only a newly computed dossier uses this guard.

## Verification and rollout

Synthetic FR/NL tests exercise mixed editions, single-article matches,
missing selected-language text, distinct absent articles, new snapshot
identity and legacy replay behavior. Browser tests check localized abstention
and no substitute source. Source identity semantics require independent
review under C09-A/C16. The integration branch is local; cloud verification
still applies before merge. Revert the new opt-in and its presentation
changes to roll back new computations without rewriting old snapshots.
