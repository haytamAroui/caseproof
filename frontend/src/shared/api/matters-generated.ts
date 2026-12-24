/* Generated from Python MatterCatalogView. Do not edit. */

export type CaseId = string;
export type CaseRevision = number;
export type CreatedAt = string | null;
export type State = string;
export type Title = string | null;
/**
 * @maxItems 100
 */
export type Matters = MatterView[];
export type Schema = "caseproof-workspace-matters-v1";

export interface MatterCatalogView {
  matters: Matters;
  schema: Schema;
}
export interface MatterView {
  case_id: CaseId;
  case_revision: CaseRevision;
  created_at?: CreatedAt;
  state: State;
  title?: Title;
}
