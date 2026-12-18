//! Deterministic finding-to-span locator.
//!
//! What this module is allowed to do: given a frozen finding and the preserved
//! page text it points at, report the exact character span of the quoted passage,
//! or say precisely why it will not.
//!
//! What it must never do: change a verdict. `identity`, `page_mapping`,
//! `fidelity` and `support` belong to the engine's deterministic rules
//! (ADR 0038, ADR 0025). This module reports its own state beside them and
//! raises a note when the two disagree, so a human sees the disagreement
//! instead of a quietly corrected answer.
//!
//! Rules, in order, each failing closed with a stable reason code:
//!
//! 1. The finding's source version must be in the bundle.
//! 2. The pinned source digest must equal the bundle source digest.
//! 3. The mapped physical page must exist in the representation.
//! 4. The quote and its page-text context must both be present and non-empty.
//! 5. A partial context (`source_text_context_partial`) is not searchable: the
//!    engine's own binding rule withholds a digest in that case, so this locator
//!    abstains rather than guess where the passage sat on the page.
//! 6. The context must occur exactly once on the page, and the quote exactly
//!    once inside that context. Anything else is `Ambiguous` or `NotLocated`.
//!
//! Offsets are Unicode code-point offsets, half-open, over the page text the
//! bundle carries: `unicode_codepoint_zero_based_half_open`, the basis
//! `packages/evidence_kernel/domain/anchors.py` already uses for text spans.

use sha2::{Digest, Sha256};

use crate::model::{Bundle, EngineBinding, FrozenFinding, Source};

/// Offset basis of every start/end this module returns.
pub const TEXT_BASIS: &str = "unicode_codepoint_zero_based_half_open";

/// Characters of page text kept on each side of the located span for display.
const CONTEXT_WINDOW: usize = 160;

/// What the locator itself concluded about one finding.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LocationState {
    /// The quote was found exactly once at a known span.
    Located,
    /// The quote was searched for and is not on the page.
    NotLocated,
    /// The quote occurs more than once, so no single span can be asserted.
    Ambiguous { occurrences: usize },
    /// The locator declines to search: the finding does not carry what a search needs.
    NotApplicable { reason: &'static str },
    /// The source or page the finding names is not in this bundle, or is not the
    /// version the finding pinned.
    SourceUnavailable { reason: &'static str },
}

impl LocationState {
    /// Short French label for the review pane. Never used as the only signal:
    /// every place that draws it also draws a text label and a shape.
    pub fn label_fr(&self) -> &'static str {
        match self {
            LocationState::Located => "Passage situé",
            LocationState::NotLocated => "Passage absent de la page",
            LocationState::Ambiguous { .. } => "Passage ambigu",
            LocationState::NotApplicable { .. } => "Non évalué",
            LocationState::SourceUnavailable { .. } => "Source indisponible",
        }
    }

    /// Stable machine code, for tests, logs and later receipts.
    pub fn code(&self) -> String {
        match self {
            LocationState::Located => "located".to_string(),
            LocationState::NotLocated => "not_located".to_string(),
            LocationState::Ambiguous { occurrences } => format!("ambiguous:{occurrences}"),
            LocationState::NotApplicable { reason } => format!("not_applicable:{reason}"),
            LocationState::SourceUnavailable { reason } => format!("source_unavailable:{reason}"),
        }
    }

    /// Whether the locator is asserting a span.
    pub fn is_located(&self) -> bool {
        matches!(self, LocationState::Located)
    }
}

/// A cross-check between this locator and the engine's own binding projection.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Note {
    /// The engine withheld a quote digest and the locator also cannot assert one span.
    EngineWithheldAndLocatorAbstained,
    /// The engine asserted a quote digest and the locator computed the same one.
    EngineDigestMatches,
    /// The engine asserted a digest and the locator computed a different one, or none.
    EngineDigestDiffers,
    /// The engine recorded `exact_match` and the locator could not assert one span.
    EngineClaimsExactMatchButSpanNotUnique,
    /// The engine recorded something other than `exact_match` and the locator did find one span.
    EngineNotExactMatchButSpanFound,
    /// The finding's page-text context is not on the mapped page.
    ContextNotOnPage,
    /// The finding's page-text context occurs more than once on the mapped page.
    ContextRepeatedOnPage,
    /// The finding is flagged as carrying a partial context.
    PartialContext,
    /// The bundle source digest differs from the digest the finding pinned.
    SourceDigestMismatch,
    /// The mapped page is outside the representation's page count.
    PageOutOfRange,
}

impl Note {
    /// One line a reviewer can act on.
    pub fn text_fr(&self) -> String {
        match self {
            Note::EngineWithheldAndLocatorAbstained => {
                "Le moteur n'a pas produit d'empreinte de citation ; le localisateur ne situe pas de passage unique.".to_string()
            }
            Note::EngineDigestMatches => {
                "Empreinte de citation identique à celle du moteur (contrôle indépendant).".to_string()
            }
            Note::EngineDigestDiffers => {
                "L'empreinte du localisateur diffère de celle du moteur : à examiner avant tout usage.".to_string()
            }
            Note::EngineClaimsExactMatchButSpanNotUnique => {
                "Le moteur indique une correspondance exacte, mais le localisateur ne trouve pas un passage unique.".to_string()
            }
            Note::EngineNotExactMatchButSpanFound => {
                "Le moteur ne conclut pas à une correspondance exacte, alors que le passage est retrouvé une seule fois.".to_string()
            }
            Note::ContextNotOnPage => {
                "Le contexte de texte du constat ne figure pas sur la page retenue.".to_string()
            }
            Note::ContextRepeatedOnPage => {
                "Le contexte de texte du constat apparaît plusieurs fois sur la page.".to_string()
            }
            Note::PartialContext => {
                "Contexte partiel : le moteur lui-même refuse d'en tirer une empreinte.".to_string()
            }
            Note::SourceDigestMismatch => {
                "L'empreinte de la source dans le paquet ne correspond pas à celle du constat.".to_string()
            }
            Note::PageOutOfRange => {
                "La page retenue sort du nombre de pages de la représentation.".to_string()
            }
        }
    }
}

/// The locator's answer for one finding.
#[derive(Debug, Clone)]
pub struct Location {
    pub reference_id: String,
    pub state: LocationState,
    pub page: Option<u32>,
    pub page_label: Option<String>,
    pub start: Option<u64>,
    pub end: Option<u64>,
    pub quote: Option<String>,
    pub digest: Option<String>,
    pub context_before: Option<String>,
    pub context_after: Option<String>,
    /// The engine's own literal assessment state, copied for display.
    pub engine_state: Option<String>,
    /// The engine's own binding state, copied for display.
    pub engine_binding_state: Option<String>,
    pub notes: Vec<Note>,
}

impl Location {
    fn new(reference_id: &str) -> Self {
        Location {
            reference_id: reference_id.to_string(),
            state: LocationState::NotApplicable {
                reason: "not_evaluated",
            },
            page: None,
            page_label: None,
            start: None,
            end: None,
            quote: None,
            digest: None,
            context_before: None,
            context_after: None,
            engine_state: None,
            engine_binding_state: None,
            notes: Vec::new(),
        }
    }

    /// `"start..end"` in the declared basis, or a dash.
    pub fn span_fr(&self) -> String {
        match (self.start, self.end) {
            (Some(start), Some(end)) => format!("{start}..{end}"),
            _ => "—".to_string(),
        }
    }
}

/// Locate every finding in a bundle, in dossier order.
pub fn locate_all(bundle: &Bundle) -> Vec<Location> {
    let mut out = Vec::with_capacity(bundle.findings.len());
    for finding in &bundle.findings {
        let binding = bundle
            .engine_bindings
            .iter()
            .find(|b| b.reference_id == finding.reference_id);
        out.push(locate_finding(finding, &bundle.sources, binding));
    }
    out
}

/// Locate one finding against the bundle's sources.
pub fn locate_finding(
    finding: &FrozenFinding,
    sources: &[Source],
    engine_binding: Option<&EngineBinding>,
) -> Location {
    let mut location = Location::new(&finding.reference_id);
    location.engine_state = finding
        .literal_assessment
        .as_ref()
        .map(|assessment| assessment.state.clone());
    location.engine_binding_state = engine_binding.map(|b| b.binding_state.clone());

    let version_id = match finding.version_id.as_deref() {
        Some(version) if !version.is_empty() => version,
        _ => {
            location.state = LocationState::SourceUnavailable {
                reason: "no_source_version",
            };
            return finish(location, finding, engine_binding);
        }
    };

    let source = match sources.iter().find(|s| s.version_id == version_id) {
        Some(source) => source,
        None => {
            location.state = LocationState::SourceUnavailable {
                reason: "source_version_not_in_bundle",
            };
            return finish(location, finding, engine_binding);
        }
    };

    if let Some(pinned) = finding.source_sha256.as_deref() {
        if pinned != source.sha256 {
            location.notes.push(Note::SourceDigestMismatch);
            location.state = LocationState::SourceUnavailable {
                reason: "source_digest_mismatch",
            };
            return finish(location, finding, engine_binding);
        }
    }

    let page = match finding.pdf_page {
        Some(page) if page >= 1 && page <= source.page_count => {
            match source.pages.iter().find(|p| p.pdf_page == page) {
                Some(page) => page,
                None => {
                    location.state = LocationState::SourceUnavailable {
                        reason: "page_text_not_in_bundle",
                    };
                    return finish(location, finding, engine_binding);
                }
            }
        }
        _ => {
            location.notes.push(Note::PageOutOfRange);
            location.state = LocationState::SourceUnavailable {
                reason: "page_out_of_range",
            };
            return finish(location, finding, engine_binding);
        }
    };

    location.page = Some(page.pdf_page);
    location.page_label = Some(page.label.clone());

    if finding.source_text_context_partial == Some(true) {
        location.notes.push(Note::PartialContext);
        location.state = LocationState::NotApplicable {
            reason: "context_partial",
        };
        return finish(location, finding, engine_binding);
    }

    let quote = match finding.quoted_text.as_deref() {
        Some(quote) if !quote.trim().is_empty() => quote,
        _ => {
            location.state = LocationState::NotApplicable {
                reason: "no_quoted_text",
            };
            return finish(location, finding, engine_binding);
        }
    };

    let context = match finding.source_text_context.as_deref() {
        Some(context) if !context.trim().is_empty() => context,
        _ => {
            location.state = LocationState::NotApplicable {
                reason: "no_source_text_context",
            };
            return finish(location, finding, engine_binding);
        }
    };

    let page_text = page.text.as_str();
    let context_hits = count_occurrences(page_text, context);
    if context_hits == 0 {
        location.notes.push(Note::ContextNotOnPage);
        location.state = LocationState::SourceUnavailable {
            reason: "context_not_on_page",
        };
        return finish(location, finding, engine_binding);
    }
    if context_hits > 1 {
        location.notes.push(Note::ContextRepeatedOnPage);
        location.state = LocationState::Ambiguous {
            occurrences: context_hits,
        };
        return finish(location, finding, engine_binding);
    }

    let context_byte = page_text.find(context).expect("context occurrence checked");
    let context_char = page_text[..context_byte].chars().count();
    let quote_hits = count_occurrences(context, quote);
    match quote_hits {
        0 => {
            location.state = LocationState::NotLocated;
        }
        1 => {
            let quote_byte = context.find(quote).expect("quote occurrence checked");
            let quote_char = context[..quote_byte].chars().count();
            let start = context_char + quote_char;
            let end = start + quote.chars().count();
            location.state = LocationState::Located;
            location.start = Some(start as u64);
            location.end = Some(end as u64);
            location.quote = Some(quote.to_string());
            location.digest = Some(sha256_hex(quote));
            location.context_before = Some(window_before(page_text, start));
            location.context_after = Some(window_after(page_text, end));
        }
        occurrences => {
            location.state = LocationState::Ambiguous { occurrences };
        }
    }

    finish(location, finding, engine_binding)
}

/// Add the engine cross-checks, which never change `state`.
fn finish(
    mut location: Location,
    finding: &FrozenFinding,
    engine_binding: Option<&EngineBinding>,
) -> Location {
    let engine_digest = engine_binding.and_then(|b| b.derived_quote_sha256.as_deref());
    match (engine_digest, location.digest.as_deref()) {
        (Some(engine), Some(mine)) if engine == mine => {
            location.notes.push(Note::EngineDigestMatches)
        }
        (Some(_), _) => location.notes.push(Note::EngineDigestDiffers),
        (None, None) => location
            .notes
            .push(Note::EngineWithheldAndLocatorAbstained),
        (None, Some(_)) => {}
    }

    let engine_exact = finding
        .literal_assessment
        .as_ref()
        .map(|assessment| assessment.state == "exact_match")
        .unwrap_or(false);
    if engine_exact && !location.state.is_located() {
        location
            .notes
            .push(Note::EngineClaimsExactMatchButSpanNotUnique);
    }
    if !engine_exact && location.state.is_located() && finding.literal_assessment.is_some() {
        location.notes.push(Note::EngineNotExactMatchButSpanFound);
    }
    location
}

/// Count non-overlapping occurrences of `needle` in `haystack`.
fn count_occurrences(haystack: &str, needle: &str) -> usize {
    if needle.is_empty() {
        return 0;
    }
    haystack.matches(needle).count()
}

/// Up to [`CONTEXT_WINDOW`] characters before `start`, cut at a char boundary.
fn window_before(text: &str, start: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    let end = start.min(chars.len());
    let begin = end.saturating_sub(CONTEXT_WINDOW);
    chars[begin..end].iter().collect()
}

/// Up to [`CONTEXT_WINDOW`] characters after `end`.
fn window_after(text: &str, end: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    let begin = end.min(chars.len());
    let stop = (begin + CONTEXT_WINDOW).min(chars.len());
    chars[begin..stop].iter().collect()
}

/// Lowercase SHA-256 hex of the UTF-8 bytes, the digest form the engine uses.
pub fn sha256_hex(value: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(value.as_bytes());
    format!("{:x}", hasher.finalize())
}
