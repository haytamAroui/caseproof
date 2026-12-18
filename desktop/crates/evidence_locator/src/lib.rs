//! Deterministic evidence locator for the CaseProof desktop client.
//!
//! The crate is deliberately small and dependency-light: it reads a frozen
//! bundle, reports exact spans, and never decides a verdict. See
//! [`locate`] for the rules and [`model`] for the bundle shape.

#![forbid(unsafe_code)]

pub mod geometry;
pub mod locate;
pub mod model;

pub use geometry::{GeometryError, PageGeometry, PixelRect, PointRect};
pub use locate::{
    locate_all, locate_finding, sha256_hex, Location, LocationState, Note, TEXT_BASIS,
};
pub use model::{
    Assessment, Bundle, Dossier, EngineBinding, ExhibitVerdict, FindingView, FrozenFinding, LegalBox, LegalCheck,
    LegalCorpus, LegalPage, LegalRow, LegalSource, Page, Representation, Source, BUNDLE_SCHEMA,
    DOSSIER_SCHEMA,
};

/// Parse a bundle, rejecting an unknown schema tag instead of guessing.
pub fn parse_bundle(json: &str) -> Result<Bundle, String> {
    let bundle: Bundle = serde_json::from_str(json).map_err(|error| error.to_string())?;
    if bundle.schema != BUNDLE_SCHEMA {
        return Err(format!(
            "unsupported bundle schema {:?}, expected {:?}",
            bundle.schema, BUNDLE_SCHEMA
        ));
    }
    if bundle.dossier.schema_version != DOSSIER_SCHEMA {
        return Err(format!(
            "unsupported dossier schema {:?}, expected {:?}",
            bundle.dossier.schema_version, DOSSIER_SCHEMA
        ));
    }
    Ok(bundle)
}
