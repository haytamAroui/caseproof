/* Generated from Python SourceRightsWriteReceipt. Do not edit. */

export type CaseId = string;
export type CaseId1 = string;
export type DocumentId = string;
export type AuthorizationReferencePresent = boolean;
export type Classification = "CLIENT_CONFIDENTIAL" | null;
export type Export = boolean;
export type Indexforsearch = boolean;
export type Origin = "CLIENT_UPLOAD" | null;
export type PolicyStatus = "missing" | "present";
export type PolicyVersion = number;
export type Process = boolean;
export type Useacrossmatters = boolean;
export type PolicyVersion1 = number;
export type VersionId = string;
/**
 * @maxItems 32
 */
export type EffectiveParentPolicyVersions = ParentPolicyVersionView[];
export type RecordedAt = string | null;
export type RecordedByUserId = string | null;
export type Schema = "caseproof-source-rights-v1";
export type VersionId1 = string;
export type DocumentId1 = string;
export type PolicyVersion2 = number;
export type Replay = boolean;
export type RequestId = string;
export type Schema1 = "caseproof-source-rights-receipt-v1";
export type VersionId2 = string;

export interface SourceRightsWriteReceipt {
  case_id: CaseId;
  current: SourceRightsView;
  document_id: DocumentId1;
  policy_version: PolicyVersion2;
  replay: Replay;
  request_id: RequestId;
  schema: Schema1;
  version_id: VersionId2;
}
export interface SourceRightsView {
  case_id: CaseId1;
  document_id: DocumentId;
  effective: SourceRightsProjection;
  effective_parent_policy_versions: EffectiveParentPolicyVersions;
  recorded: SourceRightsProjection;
  recorded_at?: RecordedAt;
  recorded_by_user_id?: RecordedByUserId;
  schema: Schema;
  version_id: VersionId1;
}
export interface SourceRightsProjection {
  authorization_reference_present: AuthorizationReferencePresent;
  classification?: Classification;
  export: Export;
  indexForSearch: Indexforsearch;
  origin?: Origin;
  policy_status: PolicyStatus;
  policy_version: PolicyVersion;
  process: Process;
  useAcrossMatters: Useacrossmatters;
}
export interface ParentPolicyVersionView {
  policy_version: PolicyVersion1;
  version_id: VersionId;
}
