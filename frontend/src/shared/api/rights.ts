import rightsValidator from './rights-generated-validator';
import commandValidator from './rights-command-generated-validator';
import { ContractError } from './contracts';
import type { RightsView } from './rights-generated';
import type { RecordRightsCommand } from './rights-command-generated';
export type { RightsView, RecordRightsCommand };
export function parseSourceRights(value: unknown, caseId: string): RightsView {
  if (
    !rightsValidator(value) ||
    value.schema !== 'caseproof-workspace-source-rights-v1' ||
    value.case_id !== caseId ||
    value.rights_ready !== (value.missing_count === 0)
  )
    throw new ContractError();
  return value;
}
export function assertRecordRightsCommand(
  value: RecordRightsCommand,
): RecordRightsCommand {
  if (
    !commandValidator(value) ||
    value.authorization_reference.trim().length < 1
  )
    throw new ContractError();
  return value;
}
