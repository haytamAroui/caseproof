# Dated Belgian statutory text: edition catalogue v1

This offline mechanism narrows the existing dossier check. It does not decide which
date controls the legal issue, confer rights to source bytes, authenticate a
publisher or establish that a conclusion follows from legislation.

**Time has two axes.** A reviewed `[effective_from,effective_to_exclusive)`
describes legal text time, per act/subdivision/provision/language. The catalogue
digest and `reviewed_as_of` UTC identify our knowledge at review time. Never
infer a legal start from publication, download, a legacy date of unknown
semantics, or a code's general commencement. The independently reviewed coverage
cutoff bounds even explicitly open-ended intervals. Unresolved intervals,
multiple subdivisions, overlaps, gaps, prospective dates and exceptional
provisions give reasons, not a current-edition fallback.

1. For already rights-cleared, reviewed sources, assemble a
   `reviewed_publication_history` v1 JSON catalogue matching the base
   `LegalCorpusConfig.pack_sha256`. Keep publication/commencement and temporal
   review evidence separately. `source_evidence_sha256` is the reviewed
   evidence receipt, never an invented reference. `source_sha256` and
   `article_sha256` must match the preserved record selected by the engine.
   Keep the source's `edition_id` distinct from the pack's `pack_version`.
   Earlier fixture data and the presence of effective-date fields do not
   authorize historical verification. The JSON contract and synthetic
   boundary/negative examples are in `edition_resolution.py` and
   `tests/test_edition_resolution.py`.
2. With the exact digest from independent approval, run
   `python -m scripts.install_reviewed_edition_catalog --corpus-directory DIRECTORY --catalog FILE --expected-sha256 APPROVED_DIGEST`.
   It does not publish to any live service. The archive is append-only at
   `DIRECTORY/reviewed-editions/<digest>.json`; retain old packs and catalogues
   together. An existing damaged object is refused, not repaired or replaced.
3. In the **same server process** as the signed matter corpus provider, set
   `CASEPROOF_EDITION_CATALOG_PINS` to an operator-provided JSON object mapping
   the intended matter IDs to their independently approved catalogue digests.
   The preexisting per-case base corpus map remains required and separate.
   Neither a directory nor a catalogue pin approves a live release. A chosen
   directory is refused by the ordinary signed provider without a current,
   matter-scoped release adapter. A bad pin never selects a different catalogue.
   Only a separately configured disposable synthetic profile accepts legacy
   fixture directories. Its dossier is labeled as test material, not authority.
4. An explicitly attached FR/NL dated cue such as “version au 2025-01-01” or
   “versie op 01/01/2025” selects at most the edition **already pinned** for
   this matter. The reviewer can inspect candidate IDs when the pack needs
   repinning. A dated invoice or contract elsewhere in Word cannot choose the
   legal date. An unparsed/ambiguous date stays unresolved. A direct, explicitly
   selected lawyer date is supported by the pure resolver; entering such a
   selection in the signed web UI is a separate workflow, not simulated here.
5. The row preserves its engine result, the requested date and its basis, the
   selected edition, review-evidence digest and the independent “legal
   applicability requires human review” state. The signed dossier snapshot
   and finding basis bind the row. Later corrections produce a different
   catalogue; pin it for a new check and retain the prior frozen snapshot.

No current Belgian text, official approval, lawyer's temporal judgment or
external transmission is supplied by these fixtures or by this change.
