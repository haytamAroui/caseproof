import capacity from './capacity-policy.json';
import organizationsValidator from './organizations-generated-validator';
import createdValidator from './created-generated-validator';
import intakeValidator from './intake-generated-validator';
import sourceUploadValidator from './source-upload-generated-validator';
import confirmationValidator from './confirmation-generated-validator';
import { ContractError } from './contracts';
import type { IntakeView } from './intake-generated';
import type { SourceUploadReceipt } from './source-upload-generated';
export type {
  IntakeView,
  IdentityConfirmation,
  PageConfirmation,
  InventoryReviewException,
} from './intake-generated';
export type { SourceUploadReceipt } from './source-upload-generated';
export type { InventoryConfirmation } from './confirmation-generated';
const uuid = (s: string) =>
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(s) &&
  !/^0{8}-0{4}-0{4}-0{4}-0{12}$/.test(s);
export function parseOrganizations(value: unknown) {
  if (
    !organizationsValidator(value) ||
    value.schema !== 'caseproof-workspace-create-orgs-v1' ||
    value.organizations.some((o) => !uuid(o.org_id)) ||
    new Set(value.organizations.map((o) => o.org_id)).size !==
      value.organizations.length
  )
    throw new ContractError();
  return value;
}
export function parseCreated(value: unknown, request: string) {
  if (
    !createdValidator(value) ||
    value.schema !== 'caseproof-workspace-created-v1' ||
    value.request_id !== request ||
    !uuid(value.case_id)
  )
    throw new ContractError();
  return value;
}
type Source = IntakeView['sources'][number];
const sameBinding = (actual: Source, expected: Source) =>
  actual.document_id === expected.document_id &&
  actual.version_id === expected.version_id &&
  actual.sha256 === expected.sha256 &&
  actual.byte_length === expected.byte_length &&
  actual.media_type === expected.media_type &&
  actual.filename === expected.filename &&
  actual.role === expected.role;

export function parseIntake(
  value: unknown,
  caseId: string,
  expected?: readonly Source[],
): IntakeView {
  if (
    !intakeValidator(value) ||
    value.schema !== 'caseproof-workspace-intake-v1' ||
    value.case_id !== caseId ||
    !uuid(caseId)
  )
    throw new ContractError();
  const sources = value.sources;
  if (
    sources.some((s) => !uuid(s.version_id) || !uuid(s.document_id)) ||
    new Set(sources.map((s) => s.document_id)).size !== sources.length ||
    new Set(sources.map((s) => s.version_id)).size !== sources.length ||
    new Set(sources.map((s) => s.filename)).size !== sources.length
  )
    throw new ContractError();
  const exhibitCount = sources.filter((s) => s.role === 'exhibit').length;
  if (expected) {
    const byVersion = new Map(expected.map((s) => [s.version_id, s]));
    if (
      sources.length !== expected.length ||
      sources.some((s) => {
        const original = byVersion.get(s.version_id);
        return !original || !sameBinding(s, original);
      })
    )
      throw new ContractError();
  }
  if (
    value.readback_complete &&
    (sources.length < capacity.min_source_count ||
      sources.length > capacity.max_source_count ||
      !value.brief_id ||
      !value.bundle_signature ||
      sources.some((s) => s.readback !== 'verified') ||
      sources.filter(
        (s) => s.role === 'draft' && s.version_id === value.brief_id,
      ).length !== 1 ||
      sources.filter((s) => s.role === 'inventory').length !== 1 ||
      exhibitCount < capacity.min_exhibits ||
      exhibitCount > capacity.max_exhibits)
  )
    throw new ContractError();
  const isExhibit = (id: string) =>
    sources.some((s) => s.role === 'exhibit' && s.version_id === id);
  if (
    value.entries.some(
      (e) =>
        (e.source_version_id && !isExhibit(e.source_version_id)) ||
        (e.source_bindings ?? []).some(
          (b) => !uuid(b.source_version_id) || !isExhibit(b.source_version_id),
        ) ||
        (e.pages ?? []).some(
          (p) =>
            p.source_version_id != null &&
            (!uuid(p.source_version_id) || !isExhibit(p.source_version_id)),
        ),
    )
  )
    throw new ContractError();
  return value;
}

export function parseSourceUploadReceipt(
  value: unknown,
  caseId: string,
  expected: Source,
): SourceUploadReceipt {
  if (
    !sourceUploadValidator(value) ||
    value.schema !== 'caseproof-workspace-source-upload-v1' ||
    value.case_id !== caseId ||
    !uuid(caseId) ||
    !sameBinding(value.source, expected) ||
    value.source.readback !== 'verified' ||
    !uuid(value.source.document_id) ||
    !uuid(value.source.version_id)
  )
    throw new ContractError();
  return value;
}

/** Outbound confirmation: schema and semantic composite uniqueness must agree. */
export function assertConfirmationCommand(value: unknown) {
  if (!confirmationValidator(value)) throw new ContractError();
  const exceptions = value.exceptions ?? [];
  const keys = exceptions.map((entry) =>
    JSON.stringify([entry.kind, entry.citation]),
  );
  if (new Set(keys).size !== keys.length) throw new ContractError();
  return value;
}
