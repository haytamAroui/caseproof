import sourceRightsValidator from './source-rights-generated-validator';
import sourceRightsCommandValidator from './source-rights-command-generated-validator';
import sourceRightsReceiptValidator from './source-rights-receipt-generated-validator';
import { ContractError } from './contracts';
import type {
  SourceRightsProjection,
  SourceRightsView,
} from './source-rights-generated';
import type { SourceRightsWriteCommand } from './source-rights-command-generated';
import type { SourceRightsWriteReceipt } from './source-rights-receipt-generated';

export type {
  SourceRightsProjection,
  SourceRightsView,
  ParentPolicyVersionView,
} from './source-rights-generated';
export type { SourceRightsWriteCommand } from './source-rights-command-generated';
export type { SourceRightsWriteReceipt } from './source-rights-receipt-generated';

export type SourceRightsScope = {
  caseId: string;
  documentId: string;
  versionId: string;
};

const uuid = (s: string) =>
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(s) &&
  !/^0{8}-0{4}-0{4}-0{4}-0{12}$/.test(s);

const uuid4 = (s: string) =>
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(
    s,
  );

export function sourceRightsPath(scope: SourceRightsScope): string {
  if (
    !uuid(scope.caseId) ||
    !uuid(scope.documentId) ||
    !uuid(scope.versionId)
  ) {
    throw new ContractError();
  }
  return `/v2/matters/${scope.caseId}/sources/${scope.documentId}/versions/${scope.versionId}/rights`;
}

function assertProjection(projection: SourceRightsProjection): void {
  if (projection.policy_status === 'missing') {
    if (
      projection.policy_version !== 0 ||
      projection.process ||
      projection.export ||
      projection.indexForSearch ||
      projection.useAcrossMatters ||
      projection.authorization_reference_present
    ) {
      throw new ContractError();
    }
  } else {
    if (
      projection.policy_version < 1 ||
      projection.origin !== 'CLIENT_UPLOAD' ||
      projection.classification !== 'CLIENT_CONFIDENTIAL'
    ) {
      throw new ContractError();
    }
  }
}

export function parseSourceRights(
  value: unknown,
  scope: SourceRightsScope,
): SourceRightsView {
  if (
    !sourceRightsValidator(value) ||
    value.schema !== 'caseproof-source-rights-v1' ||
    !uuid(scope.caseId) ||
    !uuid(scope.documentId) ||
    !uuid(scope.versionId) ||
    value.case_id !== scope.caseId ||
    value.document_id !== scope.documentId ||
    value.version_id !== scope.versionId
  ) {
    throw new ContractError();
  }
  assertProjection(value.recorded);
  assertProjection(value.effective);
  if (value.recorded.policy_status === 'missing') {
    if (
      (value.recorded_by_user_id !== undefined &&
        value.recorded_by_user_id !== null) ||
      (value.recorded_at !== undefined && value.recorded_at !== null)
    ) {
      throw new ContractError();
    }
  } else {
    if (
      typeof value.recorded_by_user_id !== 'string' ||
      !uuid(value.recorded_by_user_id) ||
      typeof value.recorded_at !== 'string' ||
      !/(Z|[+-]\d{2}:\d{2})$/.test(value.recorded_at) ||
      Number.isNaN(Date.parse(value.recorded_at))
    ) {
      throw new ContractError();
    }
  }
  if (
    value.effective_parent_policy_versions.some(
      (parent) => !uuid(parent.version_id) || parent.policy_version < 1,
    )
  ) {
    throw new ContractError();
  }
  if (value.effective.policy_status === 'present') {
    if (
      value.recorded.policy_status !== 'present' ||
      value.effective.policy_version !== value.recorded.policy_version ||
      (value.effective.process && !value.recorded.process) ||
      (value.effective.export && !value.recorded.export) ||
      (value.effective.indexForSearch && !value.recorded.indexForSearch) ||
      (value.effective.useAcrossMatters && !value.recorded.useAcrossMatters) ||
      (value.effective.authorization_reference_present &&
        !value.recorded.authorization_reference_present)
    ) {
      throw new ContractError();
    }
  } else if (value.effective_parent_policy_versions.length !== 0) {
    throw new ContractError();
  }
  return value;
}

export function assertSourceRightsCommand(
  value: unknown,
): SourceRightsWriteCommand {
  if (!sourceRightsCommandValidator(value) || !uuid4(value.request_id)) {
    throw new ContractError();
  }
  const ref = value.authorization_reference;
  if (ref !== undefined && ref !== null) {
    if ([...ref].some((ch) => ch.charCodeAt(0) < 32)) {
      throw new ContractError();
    }
    const trimmed = ref.trim();
    if (!trimmed || trimmed.length > 256) {
      throw new ContractError();
    }
  }
  if (value.process && (!ref || !ref.trim())) {
    throw new ContractError();
  }
  return value;
}

export function parseSourceRightsReceipt(
  value: unknown,
  scope: SourceRightsScope,
  requestId: string,
): SourceRightsWriteReceipt {
  if (
    !sourceRightsReceiptValidator(value) ||
    value.schema !== 'caseproof-source-rights-receipt-v1' ||
    value.case_id !== scope.caseId ||
    value.document_id !== scope.documentId ||
    value.version_id !== scope.versionId ||
    value.request_id !== requestId ||
    value.policy_version < 1
  ) {
    throw new ContractError();
  }
  parseSourceRights(value.current, scope);
  if (
    value.current.recorded.policy_status !== 'present' ||
    value.current.recorded.policy_version < value.policy_version
  ) {
    throw new ContractError();
  }
  return value;
}
