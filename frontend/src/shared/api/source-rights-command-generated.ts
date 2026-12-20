/* Generated from Python SourceRightsWriteCommand. Do not edit. */

export type AuthorizationReference = string | null;
export type Classification = "CLIENT_CONFIDENTIAL";
export type ExpectedVersion = number;
export type Export = boolean;
export type Indexforsearch = boolean;
export type Origin = "CLIENT_UPLOAD";
export type Process = boolean;
export type RequestId = string;
export type Useacrossmatters = boolean;

export interface SourceRightsWriteCommand {
  authorization_reference?: AuthorizationReference;
  classification?: Classification;
  expected_version: ExpectedVersion;
  export: Export;
  indexForSearch?: Indexforsearch;
  origin?: Origin;
  process: Process;
  request_id: RequestId;
  useAcrossMatters?: Useacrossmatters;
}
