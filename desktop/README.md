# CaseProof desktop client (Rust + Rune)

A separate native review client for CaseProof. It shows the deterministic engine's
frozen findings beside the exact passage of the source they refer to.

This directory is its own Cargo workspace. Nothing here changes the Python engine,
`frontend/` or the Word add-in, and the web app stays the official product UI. See
[ADR 0045](../docs/adr/0045-rust-rune-desktop-review-client.md) for the decision and
its limits.

## What is here

| Path | What it is |
| --- | --- |
| `crates/evidence_locator` | Deterministic locator: frozen finding + page text → exact span, digest, or a fail-closed refusal. No verdicts. |
| `apps/caseproof-desktop` | Rune app: findings list, engine verdict chips, evidence pane. |
| `fixtures/build_fixture.py` | Builds the synthetic bundle and calls the real engine module for the binding projection. |
| `fixtures/bundle.json` | Generated fixture. Synthetic content; do not treat as client material. |

## Run it

```bash
# Locator tests, including parity with the engine's own binding projection.
cargo test -p caseproof-evidence-locator

# The client, headless, to a PNG (no display server needed).
cargo run -p caseproof-desktop -- --snap target/caseproof-desktop.png

# Other states.
cargo run -p caseproof-desktop -- --snap target/ambiguous.png --scene ambiguous
```

The first build compiles Rune from the pinned `dev` revision and takes several
minutes. Toolchain: `1.99.1`, as in `rust-toolchain.toml`.

## What the locator does, and what it refuses to do

It searches the page text for the quote the engine compared, inside the context the
engine compared it in, and reports:

* `located` — the quote occurs exactly once; start/end offsets in code points.
* `not_located` — the quote is not on the page.
* `ambiguous:n` — the quote occurs n times; no single span is asserted.
* `not_applicable:<reason>` — the finding does not carry what a search needs
  (no quote, no context, a partial context, no source version).
* `source_unavailable:<reason>` — the source version, digest or page the finding
  pinned is not in the bundle, or does not match it.

The engine's `identity`, `page_mapping`, `fidelity` and `support` are displayed as
they are and are never recomputed. When the two disagree — for instance the engine
recorded `exact_match` and the locator cannot find one span — the screen shows a
note saying so. That is the point of the second implementation: it is a check, not
a replacement.

## Offsets

`unicode_codepoint_zero_based_half_open`, the basis
`packages/evidence_kernel/domain/anchors.py` uses for text spans. Offsets are counted
over the page text carried in the bundle, not over PDF bytes and not over the
original DOCX.

## Page pane

The right side shows the authentic page raster with the anchored rectangle on it. The
raster is not committed; regenerate it from the committed synthetic PDF:

```bash
python3 desktop/fixtures/page/build_page.py   # needs poppler and ffmpeg
```

`geometry.rs` maps PDF points (bottom-left origin, the engine's basis) to pixels on that
raster, validates the raster's aspect against the page box, and refuses a rotated page
instead of guessing. Rune's own PDF rasterizer is macOS-only, which is why the page is
produced outside the UI.

## What this slice does not do yet

* No file open, no matter, no auth, no database, no network. The bundle is embedded
  at build time.
* The page pane shows a raster, so text selection, search and copy on the page are
  not available there; the quote beside it is selectable text from the locator.
  Rotated pages are refused. Long-brief performance is untested.
* No reviewer write, no export, no receipt.
* The fixture is synthetic. Locator parity is proven against the engine's binding
  projection on that fixture, not yet against a real frozen report at scale.
