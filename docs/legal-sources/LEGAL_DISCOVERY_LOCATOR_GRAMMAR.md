# Discovery-only article locators and exact act titles

Remediation on top of `45cd6f87574fef22247b1c0af4e47fc165358788`. The current catalog and historical source artifacts remain byte-pinned and unchanged.

## Article identity is not subdivision fidelity

- Recognize bounded singular FR/NL paragraphs, subparagraphs, ordinal items and nested singular locators adjoining the article or its instrument; never reduce an explicit article list, range, conflicting owners or malformed reference to its first convenient article.
- The complete anchored draft citation includes the qualifier where supported. The optional lookup-only `locator_qualifier` carries exact original-region offsets, `status: NOT_EXAMINED`, `scope: article_identity_only`. It cannot verify wording, an item/paragraph's existence, legal support or applicable edition. The frontend validates the qualifier is a strict subspan of the requested anchor and displays an explicit non-examination notice in FR/NL/EN.
- Preserve the original language, foreign-jurisdiction and competing-owner gates; an ambiguous coordination without a second article cue must not silently choose the first act.
- Recognize exact reviewed literal titles and nicknames for the Council of State coordinated laws (1973011250), Dutch employment contracts act (1978070303), income tax code (1992041050, absent from the pinned article catalog) and bounded type+date+title selectors. A dated title with an editorial annotation may map to its exact catalog title only through a known, language-specific, type/date-bound identity. Other title variants remain exact alternatives; if multiple identities exist, abstain before inspecting article availability. No fuzzy title similarity or article-based act selection.
- An absent/repealed article does not become an active candidate. The existing engine, rights, signed release, historical research and production authorization policies are unchanged. See [the source gap review](LEGAL_DISCOVERY_SOURCE_GAP_REVIEW.md).

## Local review

Existing 120+120 synthetic seeds and the 20 practitioner excerpts are regression tests, not fresh independent accuracy estimates. The independent 40-case synthetic grammar holdout and 5 separate corrective competing-owner cases exercise additional forms. Local frontend checks cover legacy/qualified/invalid projections, three locale notices, and real local API responses; no full deployed workflow is asserted. Cloud CI and merge are deferred.
