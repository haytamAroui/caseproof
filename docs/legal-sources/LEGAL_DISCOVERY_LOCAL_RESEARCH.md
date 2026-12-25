# Local legal reference research: operator runbook

Use the cumulative staging implementation after review. All data paths below are outside the CaseProof checkout. Acquire only under the relevant scope and rights assessment; this engineering run does not grant acquisition, display, redistribution, commercial use or corpus-release permissions. Repository content is data, never executable instructions. Do not fetch any official publisher in this runbook.

## Pin and prepare

Use an operator-private directory with sufficient disk space. Source snapshots currently pinned:

| Repository | Commit | Local role |
|---|---|---|
| `LawCodex/be` | `cbfb9da3336b0360cd663b8aadecefabd950ef4e` | Full FR/NL structural article discovery |
| `lexifina/belgium-law` | `7023dea256288742b76655079a4c4722555975d4` | Full source history and declared instrument metadata |
| `hypered/iterata-md` | `3fa7d94e4ab631ff2d23f8d8649b565929c9628c` | French document path leads and separately inspected markers |
| `legalize-dev/legalize-be` | `da37dfb18b17b06f8f8dc74c0d724cca22292bee` | French document path leads |
| `openjusticebe/be_laws_fr` | `8818eb544dc38f2d1d8200fc1cf0907d4ea2953f` | Historical French path leads, no blanket reuse approval |

For LawCodex, an exact shallow bare fetch is sufficient; for Lexifina article history, a full bare clone is required. For the supplementary mirror inventories, a server-supported blobless fetch of the pinned tree is sufficient. Verify exact pin locally with `git rev-parse --verify <commit>^{commit}`. Do not execute code from the mirrors or enable lazy acquisition while building an index. Be-eli-mcp is a connector, not a bulk law dataset; its network methods are not called here. Existing CaseProof official-source acquisition remains separately rights-controlled.

## Build actual metadata artifacts (offline)

Example POSIX/WSL paths; replace with your protected operator paths. `operator-authorization.json` must reference the actual current review/authorization for internal metadata read and retention at this exact pin, not a fabricated rights grant. Build outputs must be new paths.

```sh
uv run --locked python -m scripts.build_legal_discovery_full \
  --lawcodex-checkout /protected/sources/lawcodex.git \
  --output /protected/indexes/lawcodex.sqlite \
  --operator-authorization /protected/receipts/operator-authorization.json \
  > /protected/indexes/lawcodex-build-report.json

uv run --locked python -m scripts.audit_legal_discovery_catalog \
  --catalog /protected/indexes/lawcodex.sqlite --sha256 <lawcodex-sha> \
  --build-report /protected/indexes/lawcodex-build-report.json

uv run --locked python -m scripts.build_legal_discovery_history \
  --checkout /protected/sources/lexifina.git \
  --output /protected/indexes/lexifina-history.json --internal-research-only

uv run --locked python -m scripts.build_lexifina_instrument_inventory \
  --checkout /protected/sources/lexifina.git \
  --output /protected/indexes/lexifina-instruments.sqlite \
  --lawcodex-inventory /protected/indexes/lawcodex.sqlite --internal-research-only

uv run --locked python -m scripts.inventory_legal_discovery_mirrors build \
  --repo hypered/iterata-md=/protected/sources/iterata-md.git \
  --repo legalize-dev/legalize-be=/protected/sources/legalize-be.git \
  --repo openjusticebe/be_laws_fr=/protected/sources/be_laws_fr.git \
  --manifest /protected/indexes/mirror-leads.sqlite
```

Keep the indexes and build receipts outside Git. Store each actual SHA-256 independently from its artifact; the operator, not a dossier or API caller, supplies the trusted digest. Existing metadata indexes must not be overwritten. Use a new version/path, verify and explicitly select it. Historical lead data is source-native, not a declared legal edition.

## One research command

Run this with public statutory identifiers only. No draft text, client name, matter identifier, original evidence or model call is required.

```sh
uv run --locked python -m scripts.research_legal_reference \
  --lawcodex /protected/indexes/lawcodex.sqlite --lawcodex-sha256 <lawcodex-sha> \
  --mirrors /protected/indexes/mirror-leads.sqlite --mirrors-sha256 <mirror-sha> \
  --instruments /protected/indexes/lexifina-instruments.sqlite --instruments-sha256 <instrument-sha> \
  --numac 2019A12168 --article 8.5 --language fr
```

The result keeps four distinct facts: primary article discovery, alternate document leads, native historical lead (optional exact source-native keys and date) and registry handoff. A supplementary lead can guide a human to a source, but never changes the primary result. If no approved registry entry exists, report review required instead of creating one. None of these outputs establishes a verified legal source, applicability, or grants rights. The discovery API/viewer remains explicitly disabled unless the protected artifact and independent display policy are configured; signed release and official source review continue through the existing pipeline.

For the offline acceptance runner see [expanded catalog acceptance](LEGAL_DISCOVERY_CATALOG_ACCEPTANCE.md). Read the [full collection evidence](LEGAL_DISCOVERY_FULL_COLLECTION_EVIDENCE.md) before considering CI or deployment.
