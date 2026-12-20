import sourceRightsValidator from './source-rights-generated-validator';
import sourceRightsCommandValidator from './source-rights-command-generated-validator';
import sourceRightsReceiptValidator from './source-rights-receipt-generated-validator';
import { ContractError } from './contracts';
import type { SourceRightsView } from './source-rights-generated';
import type { SourceRightsWriteCommand } from './source-rights-command-generated';
import type { SourceRightsWriteReceipt } from './source-rights-receipt-generated';

export type {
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
  if (value.policy_status === 'missing') {
    if (
      value.policy_version !== 0 ||
      value.process ||
      value.export ||
      value.indexForSearch ||
      value.useAcrossMatters ||
      value.authorization_reference_present ||
      value.effective_parent_policy_versions.length !== 0
    ) {
      throw new ContractError();
    }
  } else {
    if (
      value.policy_version < 1 ||
      value.origin !== 'CLIENT_UPLOAD' ||
      value.classification !== 'CLIENT_CONFIDENTIAL' ||
      value.effective_parent_policy_versions.some(
        (parent) => !uuid(parent.version_id) || parent.policy_version < 1,
      )
    ) {
      throw new ContractError();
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
    value.current.policy_status === 'present' &&
    value.current.policy_version < value.policy_version
  ) {
    throw new ContractError();
  }
  return value;
}
