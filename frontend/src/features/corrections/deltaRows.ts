import type { FindingView } from '../../shared/api';

export type DriftRow = {
  previous_reference_id: string | null;
  current_reference_id: string | null;
  status: 'unchanged' | 'changed' | 'uncertain' | 'added' | 'removed';
  reasons: string[];
  review_transfer: 'never';
};

export type FindingDeltaStatus =
  | 'resolved'
  | 'newly_broken'
  | 'changed'
  | 'added'
  | 'removed'
  | 'uncertain'
  | 'still_unresolved'
  | 'unchanged_clean';

export type FindingDeltaRow = {
  id: string;
  prev: FindingView | undefined;
  curr: FindingView | undefined;
  status: FindingDeltaStatus;
};

// Compare only real frozen-report fields. Missing fields are never positive
// identity evidence; changes to proof metadata must never hide from triage.
const evidenceFields = [
  'finding_kind',
  'literal',
  'region',
  'offsets',
  'version_id',
  'source_sha256',
  'pdf_page',
  'printed_page',
  'bundle_page',
  'page_spaces',
  'quoted_text',
  'identity_reason',
  'page_mapping_reason',
  'literal_assessment',
  'visual_assessment',
  'translation_review_required',
  'legal_status',
  'legal_reason',
  'legal_basis_sha256',
  'legal_corpus_pack_sha256',
  'legal_corpus_version',
  'legal_corpus_text_sha256',
] as const;

function sameValue(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (a == null || b == null) return false;
  if (Array.isArray(a) || Array.isArray(b))
    return (
      Array.isArray(a) &&
      Array.isArray(b) &&
      a.length === b.length &&
      a.every((value, i) => sameValue(value, b[i]))
    );
  if (typeof a !== 'object' || typeof b !== 'object') return false;
  const left = a as Record<string, unknown>,
    right = b as Record<string, unknown>;
  return (
    Object.keys(left).length === Object.keys(right).length &&
    Object.keys(left).every(
      (key) => Object.hasOwn(right, key) && sameValue(left[key], right[key]),
    )
  );
}

function isUnresolved(f: FindingView): boolean {
  if (f.finding_kind === 'legal') return f.legal_status !== 'PASS';
  return (
    f.identity !== 'resolved' ||
    f.page_mapping !== 'mapped' ||
    f.fidelity !== 'exact_match' ||
    f.support === 'contradicted' ||
    f.support === 'qualified'
  );
}

function classify(
  row: DriftRow,
  prev?: FindingView,
  curr?: FindingView,
): FindingDeltaStatus {
  // A server candidate is not proof of identity. Never let a reused ID,
  // renumbered literal or unpaired/ambiguous anchor imply resolution.
  if (row.status === 'uncertain') return 'uncertain';
  if (!prev && curr) return row.status === 'added' ? 'added' : 'uncertain';
  if (prev && !curr) return row.status === 'removed' ? 'removed' : 'uncertain';
  if (
    !prev ||
    !curr ||
    prev.literal !== curr.literal ||
    prev.finding_kind !== curr.finding_kind
  )
    return 'uncertain';
  const evidenceChanged = evidenceFields.some(
    (key) => !sameValue(prev[key], curr[key]),
  );
  const dimensionsChanged =
    prev.identity !== curr.identity ||
    prev.page_mapping !== curr.page_mapping ||
    prev.fidelity !== curr.fidelity ||
    prev.support !== curr.support;
  const prevBad = isUnresolved(prev),
    currBad = isUnresolved(curr);
  // Only disappearance of an objective defect in genuinely unchanged
  // source identity/coordinates can be highlighted as no longer observed.
  // Never carry a human decision or claim legal support.
  const sameTarget =
    typeof prev.version_id === 'string' &&
    prev.version_id === curr.version_id &&
    typeof prev.source_sha256 === 'string' &&
    prev.source_sha256 === curr.source_sha256 &&
    ['pdf_page', 'printed_page', 'bundle_page', 'region', 'offsets'].every(
      (key) => sameValue(prev[key], curr[key]),
    );
  if (
    prevBad &&
    !currBad &&
    sameTarget &&
    prev.finding_kind !== 'legal' &&
    (prev.identity !== 'resolved' ||
      prev.page_mapping !== 'mapped' ||
      prev.fidelity !== 'exact_match') &&
    sameValue(prev.quoted_text, curr.quoted_text)
  )
    return 'resolved';
  if (!prevBad && currBad) return 'newly_broken';
  if (row.status === 'changed' || evidenceChanged || dimensionsChanged)
    return 'changed';
  return currBad ? 'still_unresolved' : 'unchanged_clean';
}

/** No ID-based pairing. Without complete, authorized server drift, show two
 * independent sets, all uncertain, and require renewed inspection. */
export function buildRecheckRows(
  previous: readonly FindingView[],
  current: readonly FindingView[],
  drift: readonly DriftRow[] | null,
): FindingDeltaRow[] {
  const prevById = new Map(previous.map((f) => [f.reference_id, f]));
  const currById = new Map(current.map((f) => [f.reference_id, f]));
  const oldSeen = new Set<string>(),
    newSeen = new Set<string>();
  const paired: FindingDeltaRow[] = [];
  if (drift) {
    for (const [index, row] of drift.entries()) {
      const oldId = row.previous_reference_id,
        newId = row.current_reference_id;
      const prev = oldId === null ? undefined : prevById.get(oldId);
      const curr = newId === null ? undefined : currById.get(newId);
      if (
        (oldId !== null && (!prev || oldSeen.has(oldId))) ||
        (newId !== null && (!curr || newSeen.has(newId))) ||
        (!prev && !curr) ||
        row.review_transfer !== 'never' ||
        ((row.status === 'changed' || row.status === 'unchanged') &&
          (!prev || !curr)) ||
        (row.status === 'added' && (prev || !curr)) ||
        (row.status === 'removed' && (!prev || curr))
      )
        break;
      if (oldId !== null) oldSeen.add(oldId);
      if (newId !== null) newSeen.add(newId);
      paired.push({
        id: String(index),
        prev,
        curr,
        status: classify(row, prev, curr),
      });
    }
    if (
      paired.length === drift.length &&
      oldSeen.size === previous.length &&
      newSeen.size === current.length
    )
      return paired;
  }
  return [
    ...previous.map((prev, index): FindingDeltaRow => ({
      id: 'previous:' + index,
      prev,
      curr: undefined,
      status: 'uncertain',
    })),
    ...current.map((curr, index): FindingDeltaRow => ({
      id: 'current:' + index,
      prev: undefined,
      curr,
      status: 'uncertain',
    })),
  ];
}
