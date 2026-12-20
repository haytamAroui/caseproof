/* Generated from Python SourceRightsView. Do not edit. */

export type AuthorizationReferencePresent = boolean;
export type CaseId = string;
export type Classification = "CLIENT_CONFIDENTIAL" | null;
export type DocumentId = string;
export type PolicyVersion = number;
export type VersionId = string;
/**
 * @maxItems 32
 */
export type EffectiveParentPolicyVersions = ParentPolicyVersionView[];
export type Export = boolean;
export type Indexforsearch = boolean;
export type Origin = "CLIENT_UPLOAD" | null;
export type PolicyStatus = "missing" | "present";
export type PolicyVersion1 = number;
export type Process = boolean;
export type Schema = "caseproof-source-rights-v1";
export type Useacrossmatters = boolean;
export type VersionId1 = string;

export interface SourceRightsView {
  authorization_reference_present: AuthorizationReferencePresent;
  case_id: CaseId;
  classification?: Classification;
  document_id: DocumentId;
  effective_parent_policy_versions: EffectiveParentPolicyVersions;
  export: Export;
  indexForSearch: Indexforsearch;
  origin?: Origin;
  policy_status: PolicyStatus;
  policy_version: PolicyVersion1;
  process: Process;
  schema: Schema;
  useAcrossMatters: Useacrossmatters;
  version_id: VersionId1;
}
export interface ParentPolicyVersionView {
  policy_version: PolicyVersion;
  version_id: VersionId;
}
