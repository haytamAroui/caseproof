import validate from './matters-generated-validator';
import type { MatterCatalogView } from './matters-generated';
import { ContractError } from './contracts';

// Mirrors application/litigation/matter_title.py and the SQL title constraint.
const titleEdgeSpaces =
  /^[ \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]|[ \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]$/u;
const titleEdgeSpacesGlobal =
  /^[ \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]+|[ \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]+$/gu;
const titleControls =
  // eslint-disable-next-line no-control-regex -- rejecting these exact codepoints is the input boundary
  /[\x00-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ud800-\udfff]/u;

export function normalizeMatterTitle(raw: string): string {
  if ([...raw].length < 1 || [...raw].length > 160 || titleControls.test(raw)) {
    throw new ContractError();
  }
  const normalized = raw.replace(titleEdgeSpacesGlobal, '');
  if (!normalized) throw new ContractError();
  return normalized;
}

export function parseMatters(value: unknown): MatterCatalogView {
  if (!validate(value)) throw new ContractError();
  if (
    value.matters.some(
      (m) =>
        m.title != null &&
        (titleEdgeSpaces.test(m.title) || titleControls.test(m.title)),
    )
  )
    throw new ContractError();
  if (
    value.matters.some(
      (m) => m.case_id === '00000000-0000-0000-0000-000000000000',
    )
  )
    throw new ContractError();
  if (
    new Set(value.matters.map((m) => m.case_id)).size !== value.matters.length
  )
    throw new ContractError();
  return value;
}
