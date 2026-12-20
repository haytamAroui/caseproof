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

export function hasForbiddenReferenceChar(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (
      code < 0x20 ||
      (code >= 0x7f && code <= 0x9f) ||
      (code >= 0xd800 && code <= 0xdfff) ||
      (code >= 0x202a && code <= 0x202e) ||
      (code >= 0x2066 && code <= 0x2069)
    ) {
      return true;
    }
  }
  return false;
}

function isStrictIsoTimestamp(value: string): boolean {
  const match =
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,6})?(Z|([+-])(\d{2}):(\d{2}))$/.exec(
      value,
    );
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  if (hour > 23 || minute > 59 || second > 59) return false;
  const check = new Date(Date.UTC(year, month - 1, day));
  if (
    check.getUTCFullYear() !== year ||
    check.getUTCMonth() !== month - 1 ||
    check.getUTCDate() !== day
  ) {
    return false;
  }
  if (match[7] !== 'Z') {
    const offH = Number(match[9]);
    const offM = Number(match[10]);
    if (offH > 23 || offM > 59) return false;
  }
  return true;
}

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
      projection.origin !== null ||
      projection.classification !== null ||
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
  if (
    value.effective_parent_policy_versions.some(
      (parent) => !uuid(parent.version_id) || parent.policy_version < 1,
    )
  ) {
    throw new ContractError();
  }
  const blockReason = value.effective_block_reason ?? null;
  const inheritedFrom = value.inherited_from_version_id ?? null;
  if (value.recorded.policy_status === 'missing') {
    if (
      value.effective.policy_status !== 'missing' ||
      blockReason !== 'self_missing' ||
      value.effective_parent_policy_versions.length !== 0 ||
      (value.recorded_by_user_id !== undefined &&
        value.recorded_by_user_id !== null) ||
      (value.recorded_at !== undefined && value.recorded_at !== null) ||
      inheritedFrom !== null
    ) {
      throw new ContractError();
    }
  } else {
    if (
      typeof value.recorded_by_user_id !== 'string' ||
      !uuid(value.recorded_by_user_id) ||
      typeof value.recorded_at !== 'string' ||
      !isStrictIsoTimestamp(value.recorded_at)
    ) {
      throw new ContractError();
    }
    if (inheritedFrom !== null && !uuid(inheritedFrom)) {
      throw new ContractError();
    }
    if (value.effective.policy_status === 'missing') {
      if (
        (blockReason !== 'parent_missing' &&
          blockReason !== 'parent_classification_mismatch') ||
        value.effective_parent_policy_versions.length !== 0
      ) {
        throw new ContractError();
      }
    } else {
      if (
        blockReason !== null ||
        value.effective.policy_version !== value.recorded.policy_version ||
        (value.effective.process && !value.recorded.process) ||
        (value.effective.export && !value.recorded.export) ||
        (value.effective.indexForSearch && !value.recorded.indexForSearch) ||
        (value.effective.useAcrossMatters &&
          !value.recorded.useAcrossMatters) ||
        (value.effective.authorization_reference_present &&
          !value.recorded.authorization_reference_present)
      ) {
        throw new ContractError();
      }
    }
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
    if (hasForbiddenReferenceChar(ref)) {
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
