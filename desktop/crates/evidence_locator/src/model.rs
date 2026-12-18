//! Serde models for the desktop client's frozen bundle.
//!
//! The bundle is the desktop client's own container. It embeds three things that
//! already exist in the CaseProof engine and are not re-derived here:
//!
//! * `dossier`: the canonical read-only projection (`DossierView`, see
//!   `application/litigation/frontend_contract.py` and
//!   `frontend/src/shared/api/dossier.schema.json`).
//! * `findings`: the frozen report findings that carry the quote and the page
//!   text context the engine compared (`application/litigation/review_source_binding.py`
//!   reads `quoted_text`, `source_text_context`, `literal_assessment`).
//! * `engine_bindings`: the engine's own read-only source-binding projection,
//!   copied verbatim so the client can be checked against it instead of trusted.
//!
//! The client adds one thing of its own: the source page text (`sources[].pages`),
//! which the desktop pane needs in order to show the passage. The engine keeps that
//! text behind its own authorised source readers.

use serde::Deserialize;

/// Canonical dossier schema tag produced by the engine.
pub const DOSSIER_SCHEMA: &str = "caseproof-dossier-v1";
/// Bundle schema tag owned by this crate.
pub const BUNDLE_SCHEMA: &str = "caseproof-desktop-bundle-v1";

/// A frozen desktop bundle: one dossier, its source representations and the
/// engine findings that refer to them.
#[derive(Debug, Clone, Deserialize)]
pub struct Bundle {
    pub schema: String,
    pub dossier: Dossier,
    pub sources: Vec<Source>,
    pub findings: Vec<FrozenFinding>,
    #[serde(default)]
    pub engine_bindings: Vec<EngineBinding>,
    #[serde(default)]
    pub legal_source: Option<LegalSource>,
    /// Whether the bundle carries a page facsimile for its exhibits. An imported
    /// bundle usually does not, and drawing the embedded fixture's page in its place
    /// would show a page the dossier never contained.
    #[serde(default)]
    pub facsimile: Option<bool>,
}

/// The engine's legal-reference check over the chosen corpus (`DossierLegalCheckView`).
#[derive(Debug, Clone, Deserialize)]
pub struct LegalCheck {
    pub status: String,
    #[serde(default)]
    pub corpus_pack_sha256: Option<String>,
    #[serde(default)]
    pub rows: Vec<LegalRow>,
    #[serde(default)]
    pub omitted_rows: u32,
}

/// One engine legal row: article, status, reason, and the quote it compared.
#[derive(Debug, Clone, Deserialize)]
pub struct LegalRow {
    pub reference_id: String,
    #[serde(default)]
    pub citation: String,
    pub status: String,
    pub reason: String,
    #[serde(default)]
    pub article: Option<String>,
    #[serde(default)]
    pub quote: Option<String>,
    #[serde(default)]
    pub article_excerpt: Option<String>,
    #[serde(default)]
    pub corpus_version: Option<String>,
    #[serde(default)]
    pub source_uri: Option<String>,
    #[serde(default)]
    pub draft_context: String,
}

/// The law source the desktop pane shows for a legal row: the chosen corpus
/// article, and the page of the source document that carries it.
#[derive(Debug, Clone, Deserialize)]
pub struct LegalSource {
    pub notice: String,
    pub corpus: LegalCorpus,
    pub page: LegalPage,
    #[serde(default)]
    pub draft: String,
}

/// One corpus article as the fixture carries it.
#[derive(Debug, Clone, Deserialize)]
pub struct LegalCorpus {
    #[serde(default)]
    pub pack_sha256: Option<String>,
    pub status: String,
    pub act: String,
    pub article: String,
    pub version: String,
    pub source_uri: String,
    pub text: String,
    #[serde(default)]
    pub captured_at: Option<String>,
    #[serde(default)]
    pub publication: Option<String>,
    #[serde(default)]
    pub entry_into_force: Option<String>,
    #[serde(default)]
    pub justel_updated: Option<String>,
    #[serde(default)]
    pub text_sha256: Option<String>,
}

/// One page of the law document, with the boxes of the quoted passage.
#[derive(Debug, Clone, Deserialize)]
pub struct LegalPage {
    pub page_number: u32,
    pub page_width_pt: f32,
    pub page_height_pt: f32,
    pub image_width: u32,
    pub image_height: u32,
    pub crop_box: [f32; 4],
    pub rotation: u16,
    pub user_unit: f32,
    #[serde(default)]
    pub boxes: Vec<LegalBox>,
    #[serde(default)]
    pub quote: String,
}

/// A word-box rectangle in PDF points, top-left origin (as `pdftotext -bbox` reports).
#[derive(Debug, Clone, Deserialize)]
pub struct LegalBox {
    pub x_min: f32,
    pub y_min: f32,
    pub x_max: f32,
    pub y_max: f32,
}

/// The canonical read-only dossier projection.
#[derive(Debug, Clone, Deserialize)]
pub struct Dossier {
    #[serde(rename = "schema")]
    pub schema_version: String,
    pub case_id: String,
    pub brief_id: String,
    pub snapshot_hash: String,
    pub findings: Vec<FindingView>,
    #[serde(default)]
    pub coverage: serde_json::Value,
    #[serde(default)]
    pub legal_check: Option<LegalCheck>,
}

/// One row of the canonical findings list. Verdict fields are the engine's; the
/// desktop client never writes them.
#[derive(Debug, Clone, Deserialize)]
pub struct FindingView {
    pub reference_id: String,
    pub literal: String,
    pub identity: String,
    pub page_mapping: String,
    pub fidelity: String,
    pub support: String,
    #[serde(default)]
    pub page_spaces: Option<serde_json::Value>,
}

/// One preserved source representation (an exhibit) as the desktop pane shows it.
#[derive(Debug, Clone, Deserialize)]
pub struct Source {
    pub version_id: String,
    pub reference_label: String,
    pub document_id: String,
    /// Digest of the original bytes the engine pinned (synthetic in the fixture).
    pub sha256: String,
    pub page_count: u32,
    pub pages: Vec<Page>,
    pub representation: Representation,
}

/// One page of derived text.
#[derive(Debug, Clone, Deserialize)]
pub struct Page {
    pub pdf_page: u32,
    pub label: String,
    pub text: String,
}

/// How the page text was derived, and the digest that pins it.
#[derive(Debug, Clone, Deserialize)]
pub struct Representation {
    /// Offset basis of every number this client reports.
    pub basis: String,
    pub text_sha256: String,
    pub page_separator: String,
}

/// A frozen engine finding, as the engine stored it before projection.
#[derive(Debug, Clone, Deserialize)]
pub struct FrozenFinding {
    pub reference_id: String,
    #[serde(default)]
    pub version_id: Option<String>,
    #[serde(default)]
    pub source_sha256: Option<String>,
    #[serde(default)]
    pub pdf_page: Option<u32>,
    #[serde(default)]
    pub quoted_text: Option<String>,
    #[serde(default)]
    pub source_text_context: Option<String>,
    #[serde(default)]
    pub source_text_context_partial: Option<bool>,
    #[serde(default)]
    pub literal_assessment: Option<Assessment>,
    #[serde(default)]
    pub fidelity: Option<String>,
    #[serde(default)]
    pub exhibit: Option<ExhibitVerdict>,
}

/// What the exhibit check found about the cited page, in the engine's own terms.
#[derive(Debug, Clone, Deserialize)]
pub struct ExhibitVerdict {
    /// "page_mismatch", "no_readable_text", "located_on_cited_page" or "unresolved".
    pub kind: String,
    #[serde(default)]
    pub cited_page: Option<u32>,
    #[serde(default)]
    pub found_page: Option<u32>,
    #[serde(default)]
    pub reason: String,
}

/// The engine's literal assessment for one finding.
#[derive(Debug, Clone, Deserialize)]
pub struct Assessment {
    pub state: String,
}

/// The engine's own source-binding projection for one finding.
#[derive(Debug, Clone, Deserialize)]
pub struct EngineBinding {
    pub reference_id: String,
    #[serde(default)]
    pub derived_quote_sha256: Option<String>,
    pub binding_state: String,
}
