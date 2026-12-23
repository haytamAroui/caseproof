# Regional coverage: one unactivated Vlaamse Codex collection

**Status: offline operator adapter. No regional wording or Gazette PDFs ship in this repository; no live regional collection, pilot demand or access licence has been established.** It is a testable handoff to the existing publication evidence, current rights and dated-edition mechanisms, not a second legal-verification engine.

## These identifiers are different

| Field | Registered value |
|---|---|
| Collection | `be.vlaamse-codex.bestuursdecreet.v1` |
| Legislature / instrument type | Vlaams Parlement / decreet |
| Jurisdictions | Vlaamse Gemeenschap **and** Vlaams Gewest (the decree identifies both); no inference about the geographical applicability to a claimant |
| Subject | Bestuursdecreet, 7 December 2018; Codex document **1030009**, Gazette NUMAC **2018032457** |
| Bounded target | Dutch **I.2**, not every provision in the decree |
| Amending instrument | Decree of 2 July 2021; Codex document **1035779**, Gazette NUMAC **2021021275**; amending article **2**, not target provision I.2 |
| Wording / authenticity | The Codex supplies consolidated wording. Reviewed original issue pages of the **Belgisch Staatsblad/Moniteur belge** are separate from that wording. A successful link does not establish legal applicability. |

An instrument ID is not a jurisdiction, a Codex ID is not a NUMAC, a publication date is not a commencement date, and a language is not an issuer. Neither a French user interface nor a Belgian postcode selects a law or translation. Brussels-Capital acts, COCOM/GGC, COCOF and VGC remain separate unsupported collections; both FR and NL Brussels queries refuse here. Wallex, French-Community and German-speaking Community sources are not integrated. This implementation registers only an NL consolidated representation; it does **not** assert there is no French text at other sources.

## Publisher and reuse checks

- The [Vlaamse Codex overview](https://codex.vlaanderen.be/Algemeen.aspx) describes its consolidations, explains that inclusion can extend beyond acts issued by Flemish authorities, distinguishes the **Gazette** as the official publication and links its [open-data API](https://codex.opendata.api.vlaanderen.be/docs/). The [publisher FAQ](https://codex.vlaanderen.be/FAQ.aspx) describes version management and coverage limits. A public API is not automatically permission for storage, quotation, redistribution or AI transfer. No HTTP acquisition is enabled.
- [Codex base record](https://codex.vlaanderen.be/PrintDocument.ashx?geannoteerd=true&id=1030009) and [Codex amendment](https://codex.vlaanderen.be/PrintDocument.ashx?geannoteerd=false&id=1035779) identify the source pair. The [Justel amendment record](https://www.ejustice.just.fgov.be/eli/decreet/2021/07/02/2021021275/justel) identifies the changed act, publication on 8 July 2021 and a general commencement date of **18 July**; the Codex shows amending **Art. 2** starting **17 July**. They are different levels of metadata. The dated text **must** be checked against reviewed provision-specific evidence, not the general date. The [Justel base record](https://www.ejustice.just.fgov.be/cgi_loi/article.pl?language=nl&numac_search=2018032457) identifies the **19 December 2018** publication and **11 January 2019 erratum 2019040049**. The two-document adapter refuses an unreviewed correction or one requiring changes to this selected provision: extend the reviewed chain first. The Codex reports a later intervention in I.2 taking effect **11 December 2022**. The outer pilot boundary excludes it; this boundary does not assert that every intervening date is reviewed.
- [Flanders' reuse guidance](https://www.vlaanderen.be/digitaal-vlaanderen/onze-diensten-en-platformen/open-data/voorwaarden-voor-het-hergebruik-van-overheidsinformatie) describes several possible licence conditions. We have **not** established a dataset- and operation-specific licence for this representation. Both registry entries grant no operations by default. A future operator must archive concrete scope, time-limited permission and obligations, including any attribution requirements, before using source bytes; general open-data guidance is not substituted for permission. No statutory passages have been bundled to implement the adapter.

## Offline operator flow

1. Read the metadata with `python -m scripts.describe_regional_coverage`. No source URLs are derived from matter text. A finance, address, language, bare article or ambiguous title never resolves the act.
2. Keep federal and regional registries separate; the Codex reuses `SourceRegistry`/`RegisteredSource` but never expands the federal HTTP allowlist. Approve only registered identities through the operator's separately reviewed rights configuration. Preserve a rights-cleared original issue for each NUMAC, physical and printed page, language, dates, distinct rights decisions, independent approvals, and the base-to-amendment link. If either issue, linked correction or authority is unresolved, do not install a dated selection.
3. Build the ordinary corpus pack and the independently approved edition catalogue for the provision. `chain_pin` binds both issue receipts, locators, the exact amendment and the erratum review. Pass the independently pinned pack **and** catalogue digest to `reviewed_handoff` alongside the trusted read-only archive. It demands an exact issuer, selected act, language and date and delegates temporal/transition checks to `resolve_edition`. The output is **only a candidate**: it cannot publish or change the current pack. Keep any later promotion subject to the common reviewed publication process. The primitive does not register routes, change Supabase or dispatch to models. The signed integration below binds the release identity to newly created eligible snapshots.
4. The viewer/export can filter metadata by legislature and jurisdiction. Re-authorise every opening of a previously pinned result with `regional_reference`. A withdrawn copy yields restricted historical metadata; no excerpt, original or confidential matter text is returned. Disable new selection independently of the pre-existing frozen receipt. Neither AI transfer nor statutory interpretation is supplied by this bridge.

The synthetic test suite represents operator inputs with invented text, bytes, reviewers and grants. An authentic source pair, correction review, applicable access rights, and an offline law-firm pilot are still required before activation.

```console
python -m scripts.describe_regional_coverage
python -m pytest -q tests/test_regional_source_scope.py tests/test_edition_resolution.py
```

## Signed dossier, one clause per check

Packaged and development hosts provide an optional, read-only regional panel. A public URL is not permission. These routes never fetch a website, contact an AI service, promote an edition, or send out a Word paragraph. Existing dossier snapshots acquire no new evidence: the regional identity must have been frozen before the report was signed. A withdrawn or unavailable regional collection is recorded as unavailable on new runs without blocking unrelated dossier controls.

1. Give the operator a separate protected regional root, trusted verification key, current policy digest outside that root and case-to-candidate assignments. The settings are `CASEPROOF_VLAAMSE_CODEX_ROOT`, `CASEPROOF_VLAAMSE_CODEX_POLICY_PUBLIC_KEY`, `CASEPROOF_VLAAMSE_CODEX_POLICY_PIN_FILE`, `CASEPROOF_VLAAMSE_CODEX_MATTER_PINS`. All absent disables the surface. The root contains digest-addressed source objects, the independently signed `caseproof-reviewed-vlaamse-codex` policy and read-only access to the release lifecycle ledger `releases.sqlite3`. Both publication receipts, the erratum review, the dated edition catalogue and current collection and matter permissions are required. The synthetic node also requires `CASEPROOF_VLAAMSE_CODEX_SYNTHETIC_ACCEPTANCE=YES` in a development or disposable profile. Synthetic receipts do not approve real source use.
2. On the current signed dossier select **Vlaamse Codex**. The first view inventories only explicit references in the main Word body, e.g. `Artikel I.2 van het Bestuursdecreet van 7 december 2018 [NL], versie op 2021-09-01`. Listing a reference is not checking its wording. Without a stated date, language, eligible edition, unambiguous authority and exact article, the check returns no positive match.
3. The list, check and passage routes under `/v2/matters/{case}/briefs/{brief}/dossier/snapshots/{snapshot}/regional-law` authorize the current actor, processing scope, revision and frozen release before reading only the named, length- and digest-checked Word. A check compares a literal quotation to separately reviewed, dated Dutch consolidated wording. Opening the wording requires current collection and matter rights. The signed response binds source identity, revision and deterministic result, not legal applicability. No Gazette PDF, translation, AI decision or export is provided. Withdrawal disables reading without rewriting historical receipts or replacing the edition.

The held text supports a whole-article locator only. A numbered paragraph, point or
other qualifier on the reference must not inherit the whole article's match, even
if the quoted words occur there. Unsupported or ambiguous reference syntax
produces no edition, no quotation comparison and no passage. Subdivision words
inside the quotation itself are treated as source wording, not as locator syntax.

Synthetic verification:

```console
python -m pytest -q tests/test_regional_source_scope.py tests/test_signed_regional_dossier.py
cd frontend && npx playwright test tests/regionale-codex.spec.ts
```
