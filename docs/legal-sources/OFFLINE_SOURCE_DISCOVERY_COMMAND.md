# Inspect one public-source metadata capture

Run `python -m scripts.inspect_source_discovery --help` from the CaseProof repository. This is an offline **operator** command, not the signed Word/dossier command or an acquisition client. Choose the source family explicitly. It does not infer a statute from an unqualified article number and never falls back to another publisher or language.

## What the status means

* Exit **0** means the metadata inspector found one result to investigate, not that an article or edition passed verification. The enclosing status is `RESEARCH_ONLY`, `verified=false`, `edition=NOT_ESTABLISHED`, `origin_authenticated=false`. A returned DOI-like identifier, ECLI, CELEX or application of interval logic does not confer authority.
* Exit **2** covers a scoped miss (`NOT_FOUND`), conflicting identities (`AMBIGUOUS`), unsupported input or unavailable capture (`NOT_EXAMINED`). Inspect the result's source-specific reason. A miss in a bounded list is not proof of legal nonexistence.
* The command accepts a regular local file, not a URL download, and checks its byte length, digest and that the file stayed the same during reading. Leaf symlinks, pipes, oversized files and unsafe captures are refused. A trusted out-of-band digest and capture provenance are separate operational requirements. Even a matching digest does **not** prove where the bytes came from, what permissions you have, or whether the document is genuine/current. Supplying an expected endpoint constrains the lookup; it does not attest to an actual network response.
* Do not use documents from a real dossier, publish a judgment's party names, or supply client/matter names. Do not copy entire archives to run this command. Rights must separately cover the operation concerned. There is no network, automatic acquisition, AI, database, default catalog grant, engine verdict, rights mutation or release installation here.

## Four bounded examples

Commands are shown on one line for PowerShell or POSIX. Replace angle-bracket arguments with a permitted, separately pinned local source when an actual file is needed.

1. **Belgian Constitutional Court.** Exact judgment, year and language in one annual list. Court decision date is not a historical legislation date. The result is a stable card, not a PDF, holding, or verified citation. Whole official annual FR 2026 and NL 2024 lists were separately exercised by the source adapter team; no live feed download is part of this CLI or CI.

   `python -m scripts.inspect_source_discovery be-constitutional-court --capture <annual-json> --sha256 <pinned-sha256> --language fr --year 2026 --number 14 --source-url "https://fr.const-court.be/api/v2/juris/judgments?lang=fr&flat=1&year=2026"`

2. **EU CELLAR.** Exact CELEX and language pair in a previously obtained SPARQL JSON notice. For CELLAR, the `--source-url` is the canonical SPARQL service endpoint, not an arbitrary query, a matter citation or an act URL. Preserve the exact request separately when capturing data. Sector 3 original instrument and sector 0 dated consolidation are different; neither proves applicability or quotation correctness.

   `python -m scripts.inspect_source_discovery eu-cellar --capture tests/fixtures/cellar/brussels_ia_fr.live.json --sha256 7f19d96d164611ad92880a588197a05b145de1a80a3f429564c99bde035c5fc5 --language fr --celex 32012R1215 --source-url https://publications.europa.eu/webapi/rdf/sparql`

3. **Vlaamse Codex.** Only the witnessed article-version inventory for the registered Bestuursdecreet article I.2, not an arbitrary mutable API URL. The date must be explicit, within an interval and no later than the observed snapshot. There is no current-text substitution when the requested date is missing. Both the independently observed snapshot and the detached input pin must match.

   `python -m scripts.inspect_source_discovery be-vlaamse-codex --capture <versions-json> --sha256 ea86fd90733f735945150b797bcef1caf6b36e3029e25e065f8bbde0bee5b549 --date 2021-07-17 --source-url https://codex.opendata.api.vlaanderen.be/api/WetgevingArtikel/1249132/Versies`

4. **CIR 92/WIB 92.** The input is explicitly a curated observation manifest, **not an export of the tax code**. Only Articles 49 and 344 have record bindings in these FR/NL collections. The law and language must agree (`CIR92/fr`, `WIB92/nl`); the article is the whole article, not a specific § or version. The Fisconet link opens a historical collection for research and cannot establish a tax-year or subsection-specific rule.

   `python -m scripts.inspect_source_discovery be-fisconet --capture docs/legal-sources/fisconet-history-observations.proposed.v1.json --sha256 62236da9f8e79ae9ad74ec681bf56e302ae0b390f65a39e95def806e12032d75 --act WIB92 --language nl --article 344`

## Where this fits in the existing application

The standalone command is intentionally upstream of eligibility. None of its JSON outputs is a rights policy, source-registry row, research-locator grant, reviewed edition catalog or release receipt. For the only path that can authorize a legal quotation use the existing protected source onboarding, capture, rights, edition and independent release workflow. The signed dossier, existing public federal/Justel lookup, model chain and canonical export are unchanged.

For federal bibliographic proposals and Fedict's limited title CSV inspector see [the federal memo](source-expansion/FEDERAL_SOURCE_RESEARCH.md); there is no corresponding verified-title dataset shipped in this release. For details see [tax](CASEPROOF_TAX_SOCIAL_SOURCE_RESEARCH.md), [judgments](BELGIAN_COURT_SOURCES_RESEARCH.md), [regional](REGIONAL_SOURCE_PLATFORM_AUDIT.md), [EU/treaty](EU_TREATY_SOURCE_DISCOVERY.md), [frozen publication reader](FROZEN_PUBLICATION_READER.md), and [stage 13 locator handoff](LEGAL_DISCOVERY_RESEARCH_HANDOFF.md).

## Local checks

`python -m unittest tests.test_official_source_discovery_cli tests.test_constitutional_court_metadata tests.test_cellar_discovery tests.test_codex_version_diagnostic tests.test_fisconet_discovery tests.test_federal_source_research`

The CLI tests use subprocesses at the operator entry point. The evidence includes two captured CELLAR expressions, observed tax history pointers, a digest-exact reconstruction of narrowly scoped version metadata, and synthetic Court shapes. The tests do not activate a signed corpus, rate Belgian legal quality, prove full coverage, exercise production, or replace a new lawyer-reviewed blind sample. Do not label correct abstention as a matched article.
