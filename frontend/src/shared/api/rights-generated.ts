/* Generated from Python RightsView. Do not edit. */

export type CaseId = string;
export type MissingCount = number;
export type RecordedCount = number;
export type RightsReady = boolean;
export type Schema = "caseproof-workspace-source-rights-v1";

/**
 * Whether this matter's active sources may be processed at all.
 *
 * Counts only: no document, version, policy or authorization identifier
 * leaves the server on this route.
 */
export interface RightsView {
  case_id: CaseId;
  missing_count: MissingCount;
  recorded_count?: RecordedCount;
  rights_ready: RightsReady;
  schema: Schema;
}
