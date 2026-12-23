# EUR-Lex: proposed first coverage slice

**Status: disabled.** The adapter exposes no default catalog or runtime route.
After the #305 decision, select one regulation, register its reviewed FR/NL
public resources, import local approved artifacts, confirm exact provision and
date coverage and enable only the named scope. Fixtures are not law or evidence.

* A unique approved CELEX instrument must be chosen first. A domestic instrument
  or a directive is not a regulation handled by this slice. Locator input is a
  strict FR/NL fragment, not a document search or citation interpretation.
* Keep the original Official Journal representation, dated consolidation and
  corrigenda as separate durable records. A reviewed corrigendum links back to a
  reviewer-selected original identity and is never applied as a silent replacement.
  The selected support interval is an operator coverage assertion, not a
  statement about entry into force, applicable law or legal effect.
* Use the Batch A source registry and operation-specific rights. Supply the
  independently verified exact ELI, CELEX, language, offline bytes and artifact
  digest. Reuse the bounded PDF worker and private immutable object store. The
  adapter cannot issue an acquisition/approval receipt on its own. Publication
  receipts and parent links come from a trusted review store; URL, MIME or hash
  claims alone do not authenticate a publisher.
* Cite the chosen representation, page and full nested locator. Do not equate
  readability, familiar wording, or a match in a preamble with a provision match.
  A missing language, historical gap and conflict all abstain, rather than fall
  back to a different edition, language or Belgian instrument.

## Official access and reuse references checked for this operator guide

* [EUR-Lex content reuse](https://eur-lex.europa.eu/content/help/data-reuse/reuse-contents-eurlex-details.html):
  access methods differ; Cellar REST can retrieve content, but this adapter makes no network call.
* [EUR-Lex webservice](https://eur-lex.europa.eu/content/help/data-reuse/webservice.html):
  SOAP search requires registration, does not directly download document files,
  and has service limits. Do not retrofit anonymous scraping or a broad search.
* [EUR-Lex legal notice](https://eur-lex.europa.eu/content/legal-notice/legal-notice.html?locale=en):
  consult document-specific exclusions. EU-owned consolidated text and editorial
  content use CC BY 4.0 with attribution and indication of changes; the general
  notice is not an unlimited downstream license for every asset or operation.
  Record approved attribution, rights scope, review date and any exclusions
  before acquisition or bulk rights. A future acquisition integration needs
  separately verified permission, quotas and a bounded registry-only receiver.
* [Example consolidated representation disclaimer](https://eur-lex.europa.eu/legal-content/FR/TXT/?uri=CELEX%3A02016R0679-20160504):
  the consolidated presentation does not replace authoritative Official Journal
  publication. This example does not select an instrument for production.

Disabling an EU collection must stop new use without deleting pinned Belgian
or EU history, unless rights/retention require restrict­ing access to evidence.

## Reviewed-selection handoff

The additive operator helper `check_reviewed_eu_quote` accepts a single scoped
`EUOperatorScope` (CELEX, logical pack digest, reviewed manifest digest, dated
catalog digest and current release digest). Bind its release resolver to the
same authoritative operator role/source-rights store as the Belgian workflow.
It must provide a fresh independently reviewed `LegalCorpusConfig`, not a raw
candidate, manually declared digests or producer-generated approval. The
adapter additionally checks canonical locator, detached page layer, issue
provenance and current per-operation artifact rights. The common edition
resolver and quote comparison produce only scoped textual findings.

This branch does not extend the Belgian-only acquisition UI, add a production
signed route, migrate existing matter selections or enable ingest of EU law.
An operator still needs a reviewed EU corpus candidate and a signed activation
decision before the helper can be wired. Unit tests use disposable release
callbacks and never prove a production reviewer or network authorization.
