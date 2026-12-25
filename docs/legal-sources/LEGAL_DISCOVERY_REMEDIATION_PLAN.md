# Legal discovery: sequential remediation (research-only)

Base: `9a009ed1aa16f5dd007bd01d02359ce141bcc350`.
Approved implementation order: coverage → exact bilingual aliases → explicit dates → reviewed source-native history → DOCX coverage. Each stage has its own focused regression + local replay before advancing. No deployment, corpus approval, or live provider traffic is part of this batch.

Frozen independent inputs:
- seed 20261225 manifest SHA-256 `07b494c39b825397b70d7d0e5380ccf5aeb6415a28339377c17db718d5f2fa1e`;
- seed 20261226 natural-citation manifest SHA-256 `22a93e7946bf7628b42cb9d85496c8716d132292ffedb0ed247c2c1ac52f1d63`;
- LawCodex index SHA-256 `62f1b5b39694497f2d3bc0662d2ec532f7beccac3b129cf033193654fa7d862b`;
- Lexifina history SHA-256 `19a162afc15391c785aa13b9e03cc63b57944b3131bb6eb6ef6b6d3667a675ba`.
- independent 60-case holdout seed 20261227, frozen before remediation: `3d0f144420e742e313366ec45eab2cdc99df3290c854ecc407aa4d0781a3a776`.

## Stage 1: non-silent citation coverage

Discovery remains a research-only signed Word snapshot read. A bounded lexical coverage pass adds an explicit `NOT_EXAMINED` location for recognizable but unresolved citations. It must not supply a query or imply a lookup; unsupported/ambiguous ranges, malformed identifiers and mixed/unknown language never become source claims. Previously derived legitimate lookup queries remain stable. Exact offsets identify the original Word region; raw draft text is not returned. Unknown coverage/row limits stay explicit. The v2 API and FR/NL/EN client distinguish unresolved coverage from index results.

Preliminary local route replay before remediation: 55/100 correct positive identities, 45 missing, 16/20 explicit negative results, 4 silent negative occurrences. After coverage: 120/120 frozen occurrences visible, same 55 correct identity candidates, 45 explicit unresolved positives, 20/20 explicit negative results, zero wrong candidates or authority upgrades. This is an in-process actual FastAPI binding with synthetic in-process signed-read fixture and the real pinned index, not deployed signed Supabase acceptance.

Subsequent stages must preserve the frozen manifests, the existing reviewed legal verification engine, and the zero false verification invariant. A discovery candidate or native history lead never establishes authoritative text, applicable edition, reuse rights or legal support. UI must preserve that distinction. Future and historic dates are not automatically legal commencement.
