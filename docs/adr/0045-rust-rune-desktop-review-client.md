# ADR 0045 - Rust + Rune desktop review client beside the deterministic engine

**Status:** Proposed. First end-to-end slice implemented on a working branch
(`instinct/rust-rune-evidence-slice`), not merged, not deployed.
**Date:** 18 December 2026.
**Owner instruction:** Telegram 168227260, "New brach and make your deeplyresearch and
start rebuild caseproof rust rune", confirmed with "Go" (168228906).

## Context

The owner asked for a CaseProof rebuild in Rust with
[anomalyco/rune](https://github.com/anomalyco/rune). Three existing decisions bound what
that can mean:

* [ADR 0038](0038-pre-filing-truth-layer-and-competitive-strategy.md) locks `frontend/`
  as the Single Official UI and forbids a second verification implementation.
* [ADR 0025](0025-deployment-data-retention-and-model-authority.md) and
  [ADR 0039](0039-optional-tier2-qae-semantic-reader-boundary.md): deterministic rules
  decide; a model proposes candidates and never a verdict.
* [ADR 0042](0042-exact-paragraph-review-anchor.md): a preview is not an anchor, and a
  locator asserts a position only when it can prove which position.

What was verified before choosing an architecture (read from source, not from marketing):

* Rune at `dev` `b9afa8288e1022f05a21f2be505e6e653ce74f8c` is a pre-release,
  MIT-licensed, GPU-rendered Rust UI framework. Its apps run headless: `--snap` renders a
  PNG, `--tree` dumps the element tree, and a `Runtime` test harness drives pointer input
  without a display. It ships no PDF, DOCX or web-page viewer.
* [Bark Browser](https://github.com/Makisuo/bark) (MIT) is a shipped Rune application that
  solves the document-pane problem the opposite way: Rune draws its shell, and Chromium or
  WebKit renders pages in a native child surface composited into the window. That is
  pattern evidence for a future CaseProof document pane. It is not code to copy, and its
  agent control is out of scope here.
* Mike OSS remains AGPL-3.0: its design patterns may inform the UI, its code may not be
  copied.

## Decision

1. **A separate client, not a second product.** The desktop client lives in `desktop/` as
   its own Cargo workspace. The Python engine, `frontend/` and the Word add-in are
   untouched. The web app stays the official UI: the desktop client consumes the same
   frozen engine output, so ADR 0038's single-verification-implementation rule holds.

2. **Rust owns the locator, not the verdict.** `desktop/crates/evidence_locator` takes a
   frozen finding and the preserved page text and reports an exact span in
   `unicode_codepoint_zero_based_half_open` code points, plus a SHA-256 of the located
   quote, or a fail-closed refusal with a stable reason code. `identity`, `page_mapping`,
   `fidelity` and `support` are read from the engine and displayed as they are.

3. **Disagreement is displayed, never resolved.** Where the locator and the engine differ
   (the engine recorded `exact_match` but no unique span exists, or the digests differ),
   the client shows a note. No UI state may turn a verdict green, and no locator result
   overwrites an engine field.

4. **Parity is a test, not a promise.** The fixture builder calls the real engine module
   `application.litigation.review_source_bindings.project_review_source_bindings`, so
   `cargo test -p caseproof-evidence-locator` compares the Rust locator's uniqueness and
   digest rule against the engine's, finding by finding.

5. **Rune owns presentation only.** Findings list, engine verdict chips, evidence pane.
   Pinned to a Rune `dev` revision as Rune's own documentation requires.

6. **Nothing else in this slice.** No auth, no matter, no database, no network, no OCR, no
   model call, no reviewer write, no export, no receipt. The bundle is embedded at build
   time.

## Consequences

* The client can be built and checked headlessly, so a reviewer sees the screen as a PNG
  and the tests as code, without a Mac or a display server.
* Two implementations of the locating rule now exist. That is deliberate: the Rust one is
  a check on the Python one. The risk is drift, and the parity test plus the visible
  disagreement note are the guard.
* Rune is pre-release and pinned to a `dev` revision. Its API can change under us; a bump
  is a reviewed change, not a `cargo update`.
* The desktop client cannot yet show a page as a lawyer sees it. Derived text is not page
  fidelity, and a quote located in derived text does not prove the printed page, the
  original PDF bytes or the DOCX part. That gap is the next decision, not a claim.

## What must be proven next, in this order

1. **Document pane fidelity.** Choose between an embedded engine surface (Bark's pattern)
   and rasterised pages with a text layer, then test a long brief: click a finding, land
   on the exact passage, keep text selectable, keep scrolling responsive.
2. **Locator parity at scale.** Run the locator against a real frozen report from the
   engine, including NFC/NFD, whitespace variance and repeated paragraphs, and record
   every disagreement.
3. **Keyboard and screen-reader review.** Rows are focusable with roles and labels today;
   full keyboard traversal and announcement of the evidence pane are unverified.
4. **Build and CI.** The Rust workspace needs its own CI job. The GitHub token used for
   this branch cannot add workflow files, so the workflow change is the owner's step.
5. **Licence and distribution review** for Rune (MIT) and for anything vendored later.

## Document pane: rasterised page plus a rectangle, not an embedded browser

Decided on the branch, 18 December 2026, against the two routes:

* **Rune's own PDF support is macOS-only.** `crates/rune-image/src/pdf/mod.rs` at the
  pinned revision rasterises pages through CoreGraphics and returns
  `PdfPreviewError::Unsupported` on every other target. It cannot be the cross-platform
  document pane.
* **CaseProof already models a page as a raster plus a box.** `RasterOverlay` in
  `application/litigation/viewer_contract.py` carries the raster size, the PDF `crop_box`,
  the rotation and the `user_unit`, and validates that the raster's aspect matches the
  cropped page. The engine's PDF basis is `pdf_points_unrotated_bottom_left`.
* **An embedded browser engine** (the Bark pattern) would add a Chromium or WebKit runtime,
  a second text layer and a second selection model to show a page CaseProof already
  rasterises, and it would break the offline packaging story.

So the pane is: the authentic page raster produced outside the UI, displayed by Rune, with
a rectangle mapped from PDF points to pixels by `desktop/crates/evidence_locator/src/geometry.rs`.
That module validates the raster against the page box, flips the bottom-left origin, and
refuses a rotated page rather than approximating it. It is proven on a synthetic A4 PDF:
`pdftotext -bbox` reports the anchored line at 122.8..320.8 by 112.3..125.3 points, and the
client draws a 264x17 px rectangle at (164, 150) on a 794x1123 raster, which lands on that
line in the rendered screenshot.

Limits that remain, and are not claimed away: the rectangle is a box, not a text selection;
page authenticity is the raster producer's responsibility, not the client's; rotated pages
are refused; and a second rectangle for a second finding needs that finding's own box,
which the current bundle does not carry.

## Rejected alternatives

* **Port the whole product to Rust now.** The engine's rules, receipts, storage and
  review ledger are Python and working; a port would put every deterministic guarantee
  back through re-acceptance for no user-visible gain yet.
* **Replace `frontend/` with Rune.** Contradicts ADR 0038 and buys nothing until the
  document pane is proven.
* **Make the desktop client talk to the live API first.** Auth, matters and durable review
  are exactly the parts this slice cannot prove, and a client that needs them cannot be
  checked headlessly.
