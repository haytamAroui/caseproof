/* Generated from Python IntakeView. Do not edit. */

export type BriefId = string | null;
export type BundleSignature = string | null;
export type CapacityProof = string | null;
export type CaseId = string;
export type ConfirmationId = string | null;
export type Label = "stuk" | "piece";
export type Number = string;
export type Label1 = string;
export type PdfPage = number;
export type Rationale = string;
export type SourceVersionId = string | null;
export type Space = "printed" | "bundle";
/**
 * @maxItems 512
 */
export type Pages = PageConfirmation[];
export type PartOrder = number;
export type PdfPageEnd = number | null;
export type PdfPageStart = number | null;
export type SourceVersionId1 = string;
/**
 * @maxItems 50
 */
export type SourceBindings = ExhibitSourceBinding[];
export type SourceVersionId2 = string | null;
/**
 * @maxItems 512
 */
export type Entries = IdentityConfirmation[];
export type Citation = string;
export type Kind = "detector_miss" | "unsupported_notation";
export type Rationale1 = string;
export type ReviewState = "review_needed";
export type Version = 1;
/**
 * @maxItems 64
 */
export type Exceptions = InventoryReviewException[];
export type InventoryComplete = boolean;
export type AdvisoryNotice = string;
export type Basis = string;
export type Confidence = "high" | "medium" | "low";
export type Confirmed = false;
export type InventoryDescription = string;
export type Label2 = "stuk" | "piece";
export type MatchKind =
  "single_pdf" | "multi_exhibit_bundle_candidate" | "multi_pdf_exhibit_candidate" | "ambiguous" | "unmatched";
export type Number1 = string;
export type PartOrder1 = number;
export type PdfPageEnd1 = number | null;
export type PdfPageStart1 = number | null;
export type SourceVersionId3 = string;
/**
 * @maxItems 50
 */
export type SuggestedBindings = SuggestedBinding[];
/**
 * @maxItems 512
 */
export type Candidates = InventoryMatchCandidate[];
/**
 * @minItems 2
 * @maxItems 50
 */
export type Filenames = [string, string, ...string[]];
export type Sha256 = string;
/**
 * @minItems 2
 * @maxItems 50
 */
export type VersionIds = [string, string, ...string[]];
/**
 * @maxItems 50
 */
export type DuplicateContent = DuplicateContentGroup[];
/**
 * @maxItems 16
 */
export type Descriptions =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ];
export type Label3 = "stuk" | "piece";
export type Number2 = string;
export type Occurrences = number;
/**
 * @maxItems 64
 */
export type DuplicateInventoryEntries = DuplicateInventoryEntry[];
export type MaxTotalDossierPages = number;
export type InventoryDescription1 = string;
export type Label4 = "stuk" | "piece";
export type Number3 = string;
/**
 * @maxItems 512
 */
export type MissingExhibits = MissingExhibitAnomaly[];
export type Schema = "caseproof-intake-matching-v1";
export type TotalPdfPages = number;
export type Filename = string;
export type Sha2561 = string;
export type VersionId = string;
/**
 * @maxItems 50
 */
export type UnexpectedExhibits = UnexpectedExhibitAnomaly[];
export type MaxTotalDossierPages1 = number;
export type ReadbackComplete = boolean;
export type Schema1 = "caseproof-workspace-intake-v1";
export type ByteLength = number;
export type DocumentId = string;
export type Filename1 = string;
export type MediaType = string;
export type PageCount = number | null;
export type Processing = "preserved" | "text_extracted" | "partial" | "unavailable";
export type Readback = "verified" | "unknown" | "integrity_mismatch";
export type Role = "draft" | "inventory" | "exhibit";
export type Sha2562 = string;
export type VersionId1 = string;
/**
 * @maxItems 52
 */
export type Sources = SourceView[];
export type TotalPdfPages1 = number;

export interface IntakeView {
  brief_id?: BriefId;
  bundle_signature?: BundleSignature;
  capacity_proof?: CapacityProof;
  case_id: CaseId;
  confirmation_id?: ConfirmationId;
  entries: Entries;
  exceptions?: Exceptions;
  inventory_complete: InventoryComplete;
  matching?: IntakeMatchingSummary | null;
  max_total_dossier_pages?: MaxTotalDossierPages1;
  readback_complete: ReadbackComplete;
  schema: Schema1;
  sources: Sources;
  total_pdf_pages?: TotalPdfPages1;
}
export interface IdentityConfirmation {
  label: Label;
  number: Number;
  pages?: Pages;
  source_bindings?: SourceBindings;
  source_version_id?: SourceVersionId2;
}
export interface PageConfirmation {
  label: Label1;
  pdf_page: PdfPage;
  rationale: Rationale;
  source_version_id?: SourceVersionId;
  space: Space;
}
/**
 * Explicit ordered PDF part (and optional sub-PDF page span) for an exhibit.
 */
export interface ExhibitSourceBinding {
  part_order?: PartOrder;
  pdf_page_end?: PdfPageEnd;
  pdf_page_start?: PdfPageStart;
  source_version_id: SourceVersionId1;
}
/**
 * Versioned, source-anchored human observation, not a verified identity.
 */
export interface InventoryReviewException {
  citation: Citation;
  kind: Kind;
  rationale: Rationale1;
  review_state?: ReviewState;
  version?: Version;
}
export interface IntakeMatchingSummary {
  advisory_notice: AdvisoryNotice;
  candidates?: Candidates;
  duplicate_exhibits: DuplicateExhibitsSummary;
  max_total_dossier_pages: MaxTotalDossierPages;
  missing_exhibits?: MissingExhibits;
  schema: Schema;
  total_pdf_pages: TotalPdfPages;
  unexpected_exhibits?: UnexpectedExhibits;
}
export interface InventoryMatchCandidate {
  basis: Basis;
  confidence: Confidence;
  confirmed?: Confirmed;
  inventory_description: InventoryDescription;
  label: Label2;
  match_kind: MatchKind;
  number: Number1;
  suggested_bindings?: SuggestedBindings;
}
export interface SuggestedBinding {
  part_order?: PartOrder1;
  pdf_page_end?: PdfPageEnd1;
  pdf_page_start?: PdfPageStart1;
  source_version_id: SourceVersionId3;
}
export interface DuplicateExhibitsSummary {
  duplicate_content?: DuplicateContent;
  duplicate_inventory_entries?: DuplicateInventoryEntries;
}
export interface DuplicateContentGroup {
  filenames: Filenames;
  sha256: Sha256;
  version_ids: VersionIds;
}
export interface DuplicateInventoryEntry {
  descriptions: Descriptions;
  label: Label3;
  number: Number2;
  occurrences: Occurrences;
}
export interface MissingExhibitAnomaly {
  inventory_description: InventoryDescription1;
  label: Label4;
  number: Number3;
}
export interface UnexpectedExhibitAnomaly {
  filename: Filename;
  sha256: Sha2561;
  version_id: VersionId;
}
export interface SourceView {
  byte_length: ByteLength;
  document_id: DocumentId;
  filename: Filename1;
  media_type: MediaType;
  page_count?: PageCount;
  processing: Processing;
  readback?: Readback;
  role: Role;
  sha256: Sha2562;
  version_id: VersionId1;
}
