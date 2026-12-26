import { calendarDate } from './legalDiscoveryDates';

const SOURCE = 'lexifina/belgium-law';
const PIN = '7023dea256288742b76655079a4c4722555975d4';
const unmappedReasons = [
  'primary_unresolved',
  'historical_date_required',
  'historical_binding_missing',
  'historical_binding_stale',
] as const;
const nativeReasons = [
  'source_act_not_indexed',
  'historical_language_unavailable',
  'mirror_span_unknown',
  'outside_reported_mirror_span',
  'source_article_not_indexed',
  'history_unresolved',
  'documented_retroactive_window',
  'before_first_recorded_version',
  'mirror_placeholder',
  'mirror_repeal_marker',
  'mirror_deleted',
] as const;
export type HistoricalReason =
  | (typeof unmappedReasons)[number]
  | (typeof nativeReasons)[number]
  | 'not_configured'
  | 'history_artifact_unavailable'
  | 'mirror_history_only';

type Mapping = {
  sourceAct: string;
  sourceArticle: string;
  language: 'fr' | 'nl';
  reviewId: string;
  evidenceSha256: string;
  source: typeof SOURCE;
  pin: typeof PIN;
};
type Timing = { effective: string; publication: string; label: string };
type Lead = {
  commit: string;
  path: string;
  blob: string;
  digest: string;
  mirrorDate: string;
  publication: string | null;
  label: string | null;
  dateRole: 'first_recorded_baseline_or_initial_act' | 'recorded_later_change';
};
export type HistoricalResearch =
  | { status: 'NOT_CONFIGURED'; reason: 'not_configured' }
  | { status: 'UNAVAILABLE'; reason: 'history_artifact_unavailable' }
  | {
      status: 'NO_LEAD';
      reason: (typeof unmappedReasons)[number] | (typeof nativeReasons)[number];
      timing: Timing[];
    }
  | {
      status: 'HISTORICAL_LEAD';
      reason: 'mirror_history_only';
      lead: Lead;
      mapping: Mapping;
      timing: Timing[];
    };

function invalid(): never {
  throw Error('invalid historical research metadata');
}
function record(x: unknown, keys: readonly string[]): Record<string, unknown> {
  if (!x || typeof x !== 'object' || Array.isArray(x)) return invalid();
  const r = x as Record<string, unknown>;
  if (
    Object.keys(r).length !== keys.length ||
    keys.some((k) => !Object.prototype.hasOwnProperty.call(r, k))
  )
    return invalid();
  return r;
}
function token(x: unknown, pattern: RegExp, max: number): x is string {
  return (
    typeof x === 'string' &&
    x.length > 0 &&
    x.length <= max &&
    x.trim() === x &&
    pattern.test(x)
  );
}
function hex(x: unknown, size: number): x is string {
  return typeof x === 'string' && x.length === size && /^[0-9a-f]+$/.test(x);
}
const issues = [
  'documented_history_gap',
  'invalid_retroactive_note',
  'raw_history_gap',
  'ambiguous_source_paths',
  'missing_in_force_trailer',
  'non_unique_mirror_dates',
  'history_identity_gap',
  'pinned_tree_mismatch',
  'retroactive_note_without_recorded_event',
] as const;
function label(x: unknown): x is string {
  return (
    typeof x === 'string' &&
    x.length > 0 &&
    x.length <= 120 &&
    /^[\p{L}\p{N}_ .,/()'’°§-]+$/u.test(x) &&
    !/[\r\n]/.test(x)
  );
}
function among<T extends string>(x: unknown, options: readonly T[]): x is T {
  return options.some((v) => v === x);
}
type Context = {
  primaryStatus: unknown;
  article: string;
  language: 'fr' | 'nl';
  requestedDate: string | null;
};
/** A mapped row is provenance for a research lead; never a source edition or legal verdict. */
export function parseHistoricalResearch(
  raw: unknown,
  context: Context,
): HistoricalResearch {
  const x = record(raw, [
    'status',
    'reason',
    'requested_date',
    'mapping',
    'source',
    'pinned_commit',
    'source_act',
    'source_article',
    'language',
    'lead',
    'timing',
    'details',
    'numac',
    'edition',
    'research_only',
    'verified',
  ]);
  if (
    x.numac !== null ||
    x.verified !== false ||
    x.research_only !== true ||
    x.edition !== 'NOT_ESTABLISHED' ||
    x.requested_date !== context.requestedDate ||
    (x.requested_date !== null && !calendarDate(x.requested_date)) ||
    !Array.isArray(x.timing) ||
    x.timing.length > 64 ||
    !Array.isArray(x.details) ||
    x.details.length > 64 ||
    !x.details.every((v) => among(v, issues)) ||
    new Set(x.details).size !== x.details.length
  )
    return invalid();
  if (x.mapping === null) {
    if (
      [
        x.source,
        x.pinned_commit,
        x.source_act,
        x.source_article,
        x.language,
        x.lead,
      ].some((v) => v !== null) ||
      x.timing.length ||
      x.details.length
    )
      return invalid();
    if (x.status === 'NOT_CONFIGURED' && x.reason === 'not_configured')
      return { status: x.status, reason: x.reason };
    if (
      x.status === 'UNAVAILABLE' &&
      x.reason === 'history_artifact_unavailable'
    )
      return { status: x.status, reason: x.reason };
    if (x.status !== 'NO_LEAD' || !among(x.reason, unmappedReasons))
      return invalid();
    if (
      x.reason === 'primary_unresolved'
        ? context.primaryStatus === 'CANDIDATE'
        : context.primaryStatus !== 'CANDIDATE'
    )
      return invalid();
    if (
      x.reason !== 'primary_unresolved' &&
      (x.reason === 'historical_date_required') !==
        (context.requestedDate === null)
    )
      return invalid();
    return { status: x.status, reason: x.reason, timing: [] };
  }
  const m = record(x.mapping, ['review_id', 'evidence_sha256']);
  if (
    context.primaryStatus !== 'CANDIDATE' ||
    !context.requestedDate ||
    x.source !== SOURCE ||
    x.pinned_commit !== PIN ||
    !token(x.source_act, /^[a-z0-9][a-z0-9-]*$/, 160) ||
    !token(x.source_article, /^art-[0-9]{1,10}$/, 14) ||
    !/^[1-9][0-9]{0,5}$/.test(context.article) ||
    x.source_article.slice(4).replace(/^0+(?=\d)/, '') !==
      context.article.replace(/^0+(?=\d)/, '') ||
    x.language !== context.language ||
    !token(m.review_id, /^[A-Za-z0-9][A-Za-z0-9._:-]*$/, 96) ||
    !hex(m.evidence_sha256, 64)
  )
    return invalid();
  const mapping: Mapping = {
    source: SOURCE,
    pin: PIN,
    sourceAct: x.source_act,
    sourceArticle: x.source_article,
    language: context.language,
    reviewId: m.review_id,
    evidenceSha256: m.evidence_sha256,
  };
  const requestedDate = context.requestedDate;
  const timing = x.timing.map((v) => {
    const row = record(v, ['effective', 'publication', 'amending_act_label']);
    if (
      !calendarDate(row.effective) ||
      !calendarDate(row.publication) ||
      row.effective >= row.publication ||
      !label(row.amending_act_label)
    )
      return invalid();
    return {
      effective: row.effective,
      publication: row.publication,
      label: row.amending_act_label,
    };
  });
  if (x.status === 'NO_LEAD' && among(x.reason, nativeReasons)) {
    if (
      x.lead !== null ||
      x.details.length > 0 !== (x.reason === 'history_unresolved') ||
      timing.length > 0 !== (x.reason === 'documented_retroactive_window') ||
      timing.some(
        (t) => t.effective > requestedDate || t.publication <= requestedDate,
      )
    )
      return invalid();
    return { status: x.status, reason: x.reason, timing };
  }
  if (
    x.status !== 'HISTORICAL_LEAD' ||
    x.reason !== 'mirror_history_only' ||
    x.details.length
  )
    return invalid();
  const l = record(x.lead, [
    'commit',
    'path',
    'git_blob_sha',
    'raw_sha256',
    'kind',
    'mirror_in_force',
    'reported_publication',
    'amending_act_label',
    'date_role',
  ]);
  if (
    l.kind !== 'text' ||
    !hex(l.commit, 40) ||
    !hex(l.git_blob_sha, 40) ||
    !hex(l.raw_sha256, 64) ||
    !token(l.path, /^(?:[a-z0-9][a-z0-9.-]{0,180}\/)+art-[0-9]+\.md$/, 1024) ||
    !l.path.endsWith('/' + mapping.sourceArticle + '.md') ||
    !calendarDate(l.mirror_in_force) ||
    l.mirror_in_force > context.requestedDate ||
    (l.reported_publication !== null &&
      !calendarDate(l.reported_publication)) ||
    (l.amending_act_label !== null && !label(l.amending_act_label)) ||
    (l.date_role !== 'first_recorded_baseline_or_initial_act' &&
      l.date_role !== 'recorded_later_change') ||
    timing.some((t) => t.publication !== l.mirror_in_force)
  )
    return invalid();
  return {
    status: x.status,
    reason: x.reason,
    mapping,
    timing,
    lead: {
      commit: l.commit,
      path: l.path,
      blob: l.git_blob_sha,
      digest: l.raw_sha256,
      mirrorDate: l.mirror_in_force,
      publication: l.reported_publication,
      label: l.amending_act_label,
      dateRole: l.date_role,
    },
  };
}
