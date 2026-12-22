/* Generated from Python SourceUploadReceipt. Do not edit. */

export type CaseId = string;
export type ReadbackComplete = boolean;
export type Schema = "caseproof-workspace-source-upload-v1";
export type ByteLength = number;
export type DocumentId = string;
export type Filename = string;
export type MediaType = string;
export type PageCount = number | null;
export type Processing = "preserved" | "text_extracted" | "partial" | "unavailable";
export type Readback = "verified" | "unknown" | "integrity_mismatch";
export type Role = "draft" | "inventory" | "exhibit";
export type Sha256 = string;
export type VersionId = string;
export type TotalPdfPages = number;

export interface SourceUploadReceipt {
  case_id: CaseId;
  readback_complete: ReadbackComplete;
  schema: Schema;
  source: SourceView;
  total_pdf_pages: TotalPdfPages;
}
export interface SourceView {
  byte_length: ByteLength;
  document_id: DocumentId;
  filename: Filename;
  media_type: MediaType;
  page_count?: PageCount;
  processing: Processing;
  readback?: Readback;
  role: Role;
  sha256: Sha256;
  version_id: VersionId;
}
