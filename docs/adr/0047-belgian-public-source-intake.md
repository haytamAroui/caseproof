# ADR 0047: A public law URL identifies a candidate, not an approved legal source

Status: proposed for Batch A review. Extends ADR 0043, does not replace it.

## Decision and scope

Separate four decisions: **where** to obtain a named public resource; **whether** the precise operation is permitted; **what bytes** were actually captured; and **what legal conclusion**, if any, the material supports. None implies the next. Acquisition is an isolated operator command with no dossier inputs or provider calls, not a browsing feature of the verification engine.

* Register the publication system, representation, publisher identifier, act, subdivision, language, title and exact HTTPS location for each resource. Book 5 and Book 8 have separate consolidated-book and enacting-law records. Judicial Code parts are distinct resources even where their article numbering belongs to one code. FR and NL records point to their own language and are not assumed textually aligned.
* A registered location, a successful HTTP response, the metadata on a page or a matching SHA-256 cannot confer originality, authority, effective dates or reuse rights. Register reviewed rights per operation and, later, check the exact captured asset and intended use before promotion, display, export or AI transfer. A denied, unknown, expired or out-of-scope operation stops.
* Capture one registered resource at a time; quarantine the exact bytes when its header identity matches. Distinguish a local import from an issuer HTTPS response. Source provenance records preserve original bytes, capture method, time, identity, byte count and hash. An error produces a diagnostic receipt, not a guessed source. A substantive change in an acquisition never replaces an earlier captured object.
* A Moniteur belge publication and a Justel consolidated record are different objects. Only independent edition, original-publication, article scope, language, completeness, rights and human review can promote a candidate for its stated scope. Internal examples are never authentic legislation. Changing a reference fixture's URL does not change its status or repair already-frozen reports.
* Version selection, entry into force, repeals and transitional conditions require separate evidence. An absent historical version stays unavailable. No default from the date of publication, download, or today's consolidation; no promise that an edition applies to the client's facts. Legal interpretation remains with the lawyer.
* Nothing here sends confidential content to a legislative service, publishes captures, installs a new signed corpus, alters old exports, runs a provider or writes a database.

## Identity corrections in the starting catalogue

| Legislation | Consolidated resource | Separate enabling/enacting record |
| --- | --- | --- |
| Civil Code, Book 8, Evidence | [2019A12168](https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel) | [2019012168](https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019012168/justel) |
| Civil Code, Book 5, Obligations | [2022A32058](https://www.ejustice.just.fgov.be/eli/loi/2022/04/28/2022A32058/justel) | [2022032058](https://www.ejustice.just.fgov.be/eli/loi/2022/04/28/2022032058/justel) |
| Judicial Code, Part I (general principles) and Part IV (civil procedure) | [1967101052, Part I](https://www.ejustice.just.fgov.be/eli/loi/1967/10/10/1967101052/justel); [1967101055, Part IV](https://www.ejustice.just.fgov.be/eli/loi/1967/10/10/1967101055/justel) | Not asserted here. No single Part I/IV publication substituted. |

The old Book 8 ID [2019041141](https://www.ejustice.just.fgov.be/eli/loi/2019/04/22/2019041141/justel) refers to healthcare quality. The old Book 5 ID [2022031987](https://www.ejustice.just.fgov.be/eli/loi/2020/07/16/2022031987/justel) concerns priority vehicles. These are identity errors, not routine new editions. Previously produced packs with these source assertions need review, not automatic endorsement.

## Basis and limits

The [EU ELI register for Belgium](https://eur-lex.europa.eu/eli-register/belgium.html?locale=fr) distinguishes the official publication from the non-authentic Justel consolidation. The [Belgian Chamber FAQ](https://www.lachambre.be/kvvcr/showpage.cfm?html=%2Fsite%2Fwwwroot%2Fsearchlist%2FfaqF.html&language=fr&section=%2Fsearchlist) explains the exclusion of official acts from copyright and distinguishes other website/third-party material. This supports evaluating a narrow capture of an official act; it does not license harvesting the Justel database, republishing a mixed gazette PDF, or sending content to a provider. The [SPF Justice 2024 annual report, p. 16](https://justice.belgium.be/sites/default/files/Rapport-annuel-2024-SPF-Justice_1.pdf#page=16) describes archives dating to 1934. Archive availability is not a completeness or historical-applicability guarantee.

## Operator boundary

See [public-source acquisition](../legal-sources/ACQUISITION.md) for executable commands and error handling. Only an independently reviewed candidate can be considered by downstream corpus gates; a capture success alone can never produce a green legal verdict.
