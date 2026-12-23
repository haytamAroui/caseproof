/* Generated from Python DossierView. Do not edit. */

export type BriefId = string;
export type CaseId = string;
export type Fidelity =
  | "not_assessed"
  | "ocr_unreliable"
  | "representation_conflict"
  | "translation_review_required"
  | "multiple_matches"
  | "exact_match"
  | "quote_not_found";
export type Identity = "not_assessed" | "not_in_inventory" | "source_missing" | "ambiguous" | "resolved";
export type Literal = string;
export type PageMapping = "mapped" | "unmapped" | "conflicting";
export type ReferenceId = string;
export type Support = "not_assessed" | "supported" | "qualified" | "contradicted";
/**
 * @maxItems 10000
 */
export type Findings = FindingView[];
export type ClaimSupport = "not_assessed";
export type CorpusPackSha256 = string | null;
export type DatasetScope = "synthetic_fixture_not_authority" | null;
export type Basis = "draft_names_document";
export type Check = "compare_with_named_document";
export type Article = string;
export type End = number;
export type Instrument = "contract" | "internal_rules";
export type Region = string;
export type Start = number;
/**
 * @maxItems 200
 */
export type Locations = DocumentArticleLocation[];
export type OmittedLocations = number;
export type EditionEvidenceSchema = 1 | null;
export type OmittedRows = number;
export type ReviewedManifestSha256 = string | null;
export type ReviewedReleaseSha256 = string | null;
export type Article1 = string | null;
export type ArticleExcerpt = string | null;
export type ArticleExcerptTruncated = boolean;
export type Citation = string;
export type CorpusVersion = string | null;
export type DraftContext = string;
export type DraftContextTruncated = boolean;
export type Act = string;
export type Applicability = "human_review_required";
export type Article2 = string;
/**
 * @maxItems 64
 */
export type CandidateIds = string[];
export type CatalogReviewedAsOf = string;
export type CatalogSha256 = string;
export type CoverageUntilExclusive = string | null;
export type DateBasis = "draft_stated_date" | "lawyer_selected_date" | "unspecified";
export type Language = string;
export type Reason =
  | "dated_text_pinned"
  | "date_required"
  | "invalid_requested_date"
  | "outside_reviewed_coverage"
  | "provision_or_language_not_reviewed"
  | "ambiguous_subdivision"
  | "edition_gap"
  | "edition_overlap"
  | "unknown_interval"
  | "transition_review_required"
  | "edition_choice_required"
  | "source_binding_mismatch";
export type RequestedDate = string | null;
export type SchemaVersion = 1;
export type SelectedEditionId = string | null;
export type SelectedVersion = string | null;
export type SourceEvidenceSha256 = string | null;
export type State = "pinned_text" | "unresolved";
export type Subdivision = string | null;
export type AcquiredAt = string;
export type Act1 = string;
export type Article3 = string;
export type Consolidated = boolean;
export type DerivedSha256 = string;
export type Edition = string;
export type Language1 = string;
export type OriginalSha256 = string;
export type SourceKind = string;
export type End1 = number;
export type Quote = string | null;
export type Reason1 = string;
export type ReferenceId1 = string;
export type Region1 = string;
export type Basis1 = "consolidation_only";
export type EditionId = string;
export type End2 = number;
export type ManifestSha256 = string;
export type ProvisionId = string;
/**
 * @maxItems 32
 */
export type PublicationDigests = string[];
export type ReleaseSha256 = string;
export type ResourceId = string;
export type ReviewReceiptSha256 = string;
export type RightsReceiptSha256 = string;
export type SpanBasis = "static_html_layer" | "pdf_layout_layer" | "utf8_capture";
export type SpanSha256 = string;
export type Start1 = number;
export type Subdivision1 = string;
export type Disposition = "possible_overstatement";
export type DraftEnd = number;
export type DraftPassage = string;
export type DraftStart = number;
export type RuleId =
  "burden_of_proof_automatic_vs_exceptional_v1" | "quoted_permission_as_obligation_v1" | "quoted_condition_omitted_v1";
export type SourceEnd = number;
export type SourcePassage = string;
export type SourceStart = number;
export type SourceSha256 = string | null;
export type SourceUri = string | null;
export type Start2 = number;
export type Status = "PASS" | "FAIL" | "UNVERIFIED" | "UNDETERMINED";
/**
 * @maxItems 200
 */
export type Rows = DossierLegalRowView[];
export type ScannedRegions = string[];
export type SkippedRegions = string[];
export type Status1 = "not_configured" | "corpus_unavailable" | "checked_scope" | "partial_scope";
export type Basis2 = "draft_syntax_only";
export type Article4 = string;
export type End3 = number;
export type Language2 = "fr" | "nl";
export type Region2 = string;
export type Start3 = number;
/**
 * @maxItems 200
 */
export type Locations1 = UnassessedArticleLocation[];
export type OmittedLocations1 = number;
export type ScannedRegions1 = string[];
export type SkippedRegions1 = string[];
export type SourceCheck = "not_performed";
export type Schema = "caseproof-dossier-v1";
export type SnapshotHash = string;

export interface DossierView {
  brief_id: BriefId;
  case_id: CaseId;
  coverage: Coverage;
  findings: Findings;
  legal_check?: DossierLegalCheckView | null;
  schema: Schema;
  snapshot_hash: SnapshotHash;
  [k: string]: unknown;
}
export interface Coverage {
  [k: string]: unknown;
}
export interface FindingView {
  fidelity: Fidelity;
  identity: Identity;
  literal: Literal;
  page_mapping: PageMapping;
  reference_id: ReferenceId;
  support: Support;
  [k: string]: unknown;
}
export interface DossierLegalCheckView {
  claim_support: ClaimSupport;
  corpus_pack_sha256: CorpusPackSha256;
  dataset_scope?: DatasetScope;
  document_article_routes?: DocumentArticleRoutes | null;
  edition_evidence_schema?: EditionEvidenceSchema;
  omitted_rows: OmittedRows;
  reviewed_manifest_sha256?: ReviewedManifestSha256;
  reviewed_release_sha256?: ReviewedReleaseSha256;
  rows: Rows;
  scanned_regions: ScannedRegions;
  skipped_regions: SkippedRegions;
  status: Status1;
  unassessed_article_inventory?: UnassessedArticleInventory | null;
}
export interface DocumentArticleRoutes {
  basis: Basis;
  check: Check;
  locations: Locations;
  omitted_locations: OmittedLocations;
}
export interface DocumentArticleLocation {
  article: Article;
  end: End;
  instrument: Instrument;
  region: Region;
  start: Start;
}
export interface DossierLegalRowView {
  article: Article1;
  article_excerpt: ArticleExcerpt;
  article_excerpt_truncated: ArticleExcerptTruncated;
  citation: Citation;
  corpus_version: CorpusVersion;
  draft_context: DraftContext;
  draft_context_truncated?: DraftContextTruncated;
  edition_resolution?: EditionResolutionView | null;
  edition_source?: StatutoryEditionSourceView | null;
  end: End1;
  quote: Quote;
  reason: Reason1;
  reference_id: ReferenceId1;
  region: Region1;
  reviewed_provenance?: StatutoryProvenance | null;
  semantic_advisory?: LegalSemanticAdvisoryView | null;
  source_sha256: SourceSha256;
  source_uri: SourceUri;
  start: Start2;
  status: Status;
}
export interface EditionResolutionView {
  act: Act;
  applicability?: Applicability;
  article: Article2;
  candidate_ids: CandidateIds;
  catalog_reviewed_as_of: CatalogReviewedAsOf;
  catalog_sha256: CatalogSha256;
  coverage_until_exclusive?: CoverageUntilExclusive;
  date_basis: DateBasis;
  language: Language;
  reason: Reason;
  requested_date: RequestedDate;
  schema_version?: SchemaVersion;
  selected_edition_id?: SelectedEditionId;
  selected_version?: SelectedVersion;
  source_evidence_sha256?: SourceEvidenceSha256;
  state: State;
  subdivision: Subdivision;
}
/**
 * Identity of the local capture, never proof of authority or rights.
 */
export interface StatutoryEditionSourceView {
  acquired_at: AcquiredAt;
  act: Act1;
  article: Article3;
  consolidated: Consolidated;
  derived_sha256: DerivedSha256;
  edition: Edition;
  language: Language1;
  original_sha256: OriginalSha256;
  source_kind: SourceKind;
}
export interface StatutoryProvenance {
  basis: Basis1;
  edition_id: EditionId;
  end: End2;
  manifest_sha256: ManifestSha256;
  provision_id: ProvisionId;
  publication_digests: PublicationDigests;
  release_sha256: ReleaseSha256;
  resource_id: ResourceId;
  review_receipt_sha256: ReviewReceiptSha256;
  rights_receipt_sha256: RightsReceiptSha256;
  span_basis: SpanBasis;
  span_sha256: SpanSha256;
  start: Start1;
  subdivision: Subdivision1;
}
export interface LegalSemanticAdvisoryView {
  disposition: Disposition;
  draft_end: DraftEnd;
  draft_passage: DraftPassage;
  draft_start: DraftStart;
  rule_id: RuleId;
  source_end: SourceEnd;
  source_passage: SourcePassage;
  source_start: SourceStart;
}
/**
 * No law text, finding, verdict, URI, source identity, or provider data in this projection.
 */
export interface UnassessedArticleInventory {
  basis: Basis2;
  locations: Locations1;
  omitted_locations: OmittedLocations1;
  scanned_regions: ScannedRegions1;
  skipped_regions: SkippedRegions1;
  source_check: SourceCheck;
}
export interface UnassessedArticleLocation {
  article: Article4;
  end: End3;
  language: Language2;
  region: Region2;
  start: Start3;
}
