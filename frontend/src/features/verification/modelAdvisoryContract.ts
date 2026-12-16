import type { DossierView } from '../../shared/api';

type LegalCheck = NonNullable<DossierView['legal_check']>;
export type ModelLegalRow = LegalCheck['rows'][number];
export type ModelAdvisoryScope = {
  caseId: string;
  briefId: string;
  snapshot: string;
  corpusHash: string;
};
const dispositions = [
  'possible_overstatement',
  'possibly_unsupported',
  'no_issue_suggested',
] as const;
type Disposition = (typeof dispositions)[number];
const missingKinds = ['annex', 'receipt', 'definition'] as const;
type MissingKind = (typeof missingKinds)[number];

export type ModelAdvisory =
  | { state: 'not_evaluated' }
  | { state: 'uncertain_relevance' }
  | { state: 'insufficient_source' }
  | { state: 'missing_context'; kind: MissingKind; sourceQuote: string }
  | {
      state: 'advisory_only';
      disposition: Disposition;
      draftQuote: string;
      sourceQuote: string;
    };

const record = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;

const matchesScope = (
  value: Record<string, unknown>,
  scope: ModelAdvisoryScope,
  row: ModelLegalRow,
) =>
  value.snapshot_hash === scope.snapshot &&
  value.reference_id === row.reference_id;

export function parseModelCapability(
  value: unknown,
  scope: ModelAdvisoryScope,
  row: ModelLegalRow,
): string | null {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-dossier-model-capability-v1' ||
    !matchesScope(obj, scope, row) ||
    obj.available !== true ||
    row.draft_context_truncated !== false ||
    typeof obj.destination !== 'string' ||
    !obj.destination.trim() ||
    obj.destination.length > 128 ||
    Array.from(obj.destination).some((char) => {
      const code = char.charCodeAt(0);
      return code < 32 || code === 127;
    })
  )
    return null;
  return obj.destination;
}

function exactQuote(value: unknown, text: string): string | null {
  const span = record(value);
  if (!span) return null;
  const { start, end, quote } = span;
  // Server anchors are Python Unicode code-point offsets, not JS UTF-16 offsets.
  const chars = Array.from(text);
  if (
    typeof start !== 'number' ||
    typeof end !== 'number' ||
    !Number.isInteger(start) ||
    !Number.isInteger(end) ||
    start < 0 ||
    end <= start ||
    end > chars.length ||
    typeof quote !== 'string' ||
    !quote.trim() ||
    chars.slice(start, end).join('') !== quote
  )
    return null;
  return quote;
}

export function parseModelAdvisory(
  value: unknown,
  scope: ModelAdvisoryScope,
  row: ModelLegalRow,
): ModelAdvisory | null {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-dossier-model-advisory-response-v1' ||
    !matchesScope(obj, scope, row)
  )
    return null;
  if (obj.state === 'not_evaluated' && !('advisory' in obj)) {
    if (obj.reason === 'uncertain_source_relevance') {
      return { state: 'uncertain_relevance' };
    }
    if (obj.reason === 'insufficient_context')
      return { state: 'insufficient_source' };
    if (obj.reason !== 'missing_source_context')
      return { state: 'not_evaluated' };
    const gap = record(obj.source_gap);
    if (
      !gap ||
      !missingKinds.includes(gap.kind as MissingKind) ||
      !row.source_sha256 ||
      !row.article_excerpt ||
      row.article_excerpt_truncated !== false ||
      row.draft_context_truncated !== false
    )
      return null;
    const sourceQuote = exactQuote(gap.source_span, row.article_excerpt);
    if (!sourceQuote || Array.from(sourceQuote).length > 600) return null;
    return {
      state: 'missing_context',
      kind: gap.kind as MissingKind,
      sourceQuote,
    };
  }
  const advisory = record(obj.advisory);
  if (
    obj.state !== 'advisory_only' ||
    !advisory ||
    advisory.schema !== 'caseproof-legal-model-advisory-v1' ||
    !matchesScope(advisory, scope, row) ||
    advisory.corpus_pack_sha256 !== scope.corpusHash ||
    !row.source_sha256 ||
    advisory.article_text_sha256 !== row.source_sha256 ||
    advisory.legal_support_verified !== false ||
    advisory.release_authorized !== false ||
    row.draft_context_truncated !== false ||
    !row.article_excerpt ||
    row.article_excerpt_truncated !== false ||
    !dispositions.includes(advisory.disposition as Disposition)
  )
    return null;
  const draftQuote = exactQuote(advisory.draft_span, row.draft_context);
  const sourceQuote = exactQuote(advisory.source_span, row.article_excerpt);
  if (!draftQuote || draftQuote !== row.draft_context.trim() || !sourceQuote)
    return null;
  return {
    state: 'advisory_only',
    disposition: advisory.disposition as Disposition,
    draftQuote,
    sourceQuote,
  };
}

export type ModelClaimPreview = {
  selectionId: string;
  text: string;
  destination: string | null;
};

export function parseModelClaimPreview(
  value: unknown,
  scope: ModelAdvisoryScope,
  row: ModelLegalRow,
): ModelClaimPreview | null {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-dossier-model-claim-preview-v1' ||
    !matchesScope(obj, scope, row)
  )
    return null;
  const candidate = record(obj.candidate);
  if (
    !candidate ||
    typeof candidate.selection_id !== 'string' ||
    !/^law-[0-9a-f]{64}$/.test(candidate.selection_id) ||
    candidate.selection_id === row.reference_id ||
    typeof candidate.text !== 'string' ||
    !candidate.text.trim() ||
    /[\r\n]/.test(candidate.text) ||
    Array.from(candidate.text).length > 1000
  )
    return null;
  const destination = candidate.destination;
  if (
    destination !== null &&
    (typeof destination !== 'string' ||
      !destination.trim() ||
      destination.length > 128 ||
      Array.from(destination).some(
        (c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127,
      ))
  )
    return null;
  return {
    selectionId: candidate.selection_id,
    text: candidate.text,
    destination,
  };
}
