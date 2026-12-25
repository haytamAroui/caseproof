# DOCX discovery coverage: bounded text inventory

Stage 5 of the legal-discovery remediation. This change addresses false incomplete coverage on ordinary Word packages without equating extraction with legal verification.

## Contract

- Recognize the seven reviewed non-story administrative parts by verified package role, content type and relationship; accept exact reviewed template bytes or a bounded structural configuration-only signature derived from those reviewed parts. A filename or root element alone is insufficient.
- For real OPC documents, require the main relationship and MIME to bind the actual supported main document. Refuse ambiguous path aliases, decoy main parts and unresolved bindings. Keep explicitly minimal legacy fixture handling separate.
- Only inspect supported auxiliary stories when the package relationships, MIME and active main-story references establish a binding. Missing references and orphan parts remain incomplete.
- Preserve physical paragraph ordinals and exact supported text separators (including tabs and line breaks). Do not combine mutually exclusive alternate renderings, unknown namespace content, unsupported glyphs, uncertain visibility, generated labels, or conditional/bound cached controls into apparently certain legal citations.
- Excluding ordinary metadata from the unscanned inventory does not make an arbitrary Word rendering complete. Unknown/unprocessed story markup remains visible as a coverage limitation.
- Do not change the legal engine verdict, candidate-only source identity, edition status, rights, human-review or export policies. This is a text-inventory gate, not a document-rendering fidelity certificate.

## Regression gate

The targeted parser, route and discovery regression sweep passed 120 tests locally, including correct DOCX metadata bindings, non-stock formatting, orphan/missing ancillary stories, wrong main relationship/MIME, hidden/numbered styles, alternate content, foreign text, conditional SDT, inline separators/glyphs, physical paragraph ordinals and ambiguous package paths. Ruff and strict mypy passed on the changed backend sources. The unchanged 120 standard synthetic Word texts all extract exactly with complete supported-text coverage. These are local results; they do not establish GUI/Word-renderer fidelity, production readiness or approved legal-source coverage.

No cloud CI, merge, migration, external official-source request or paid AI call is part of this staged change.
