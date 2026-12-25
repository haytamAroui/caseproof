# Stage 3 — Explicit draft dates (research-only)

The deterministic discovery-specific date module runs after exact citation anchoring and identity arbitration. It preserves citation and date offsets in the original Word region. A bounded French/Dutch calendar grammar recognizes explicit applicable-version cues before or after a citation. It never uses an act-signature date, nearby factual date, generic nearest date, publication date, range, conflicting date, quoted date, or another citation's date as an automatic historical selector.

The v2 lookup response exposes `date_capture` for examined locations: attached normalized date with original offsets, no date explicitly supplied, or unresolved reason. Coverage-only locations remain NOT_EXAMINED and do not claim a date assessment. The legacy engine's corpus date helper and verification results are unchanged. No edition or legal applicability is established.

Acceptance: after Stage 2's 100/100 positive identities, the unchanged 120-case draft replay produces 32/32 exact historical requested dates, 68 undated positive results remain NO_DATE, 20 negative cases stay safe. Zero wrong candidates, false verification or HTTP failures. All accumulated 28 local unittest methods pass, with 81 independently frozen date cases and signed-route scope/forgery checks. Scoped frontend checks 61 contract +17 component harness tests passed; the full-app browser CI remains deferred.

New date grammar deliberately abstains on ambiguous dates, competing scopes, unsupported formats and unexamined text. A recognized matter date is not a law's publication date, entry into force or article applicability.

### Explicit version requests in a draft

A single, sentence-initial **request for the wording of a particular provision** may put the date first: « Pour la rédaction en vigueur le 25 mai 1991, voir art. … » or « Welke tekst gold op 31 mei 2017 voor de volgende bepaling: art. … ? ». A clause after a citation can also say « dans sa rédaction applicable le … » or « zoals die luidde op … ». Only the written date's offsets are returned, never a date inferred from a nearby invoice, deadline, amendment, publication, or a different citation. Shared or competing scopes and missing calendar days do not select an edition. A requested date asks the historical lead service a question; it does not establish an amendment's effective date or legal applicability.

Repeated or elided date qualifiers linked to a previous version request (for example, « ou celle du … » / « of die van … » or repeated full version cues) preserve both explicit dates as conflicting evidence and never select the first or the last alternative. An unrelated date in another fact, or a date explicitly excluded by « et non … » / « en niet … », does not introduce another requested version.
