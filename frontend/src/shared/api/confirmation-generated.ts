/* Generated from Python InventoryConfirmation. Do not edit. */

export type InventoryConfirmation = {
  bundle_signature: BundleSignature;
  entries: Entries;
  exceptions?: Exceptions;
  inventory_complete: InventoryComplete;
  request_id: RequestId;
};
export type BundleSignature = string;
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
export type RequestId = string;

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
