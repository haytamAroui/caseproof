import {
  parseResearchHandoff,
  type ResearchHandoff,
} from './legalDiscoveryResearchHandoff';
import { calendarDate } from './legalDiscoveryDates';
import {
  parseHistoricalResearch,
  type HistoricalResearch,
} from './legalDiscoveryHistoricalContract';
import type { DossierView } from '../../shared/api';

type LegalCheck = NonNullable<DossierView['legal_check']>;
type Inventory = NonNullable<LegalCheck['unassessed_article_inventory']>;
export type DiscoveryLocation = Inventory['locations'][number];
export type DiscoveryScope = {
  caseId: string;
  briefId: string;
  snapshot: string;
};
const regions = [
  'flandre',
  'wallonie',
  'bruxelles',
  'communaute-francaise',
  'communaute-germanophone',
] as const;
type DiscoveryRegion = (typeof regions)[number];
type Candidate = {
  source: string;
  commit: string;
  numac: string;
  eli: string | null;
  title?: string;
  documentType?: string;
  region?: DiscoveryRegion | null;
  signatureDate?: string;
  publishedDate?: string | null;
  snapshot_date: string;
  last_amended: string | null;
};
const reasons = [
  'unsupported_act',
  'unsupported_subdivision',
  'ambiguous_act',
  'ambiguous_identity',
  'article_not_indexed',
  'language_not_indexed',
  'index_unavailable',
  'missing_identity',
  'unsupported_jurisdiction',
  'identity_conflict',
  'document_not_indexed',
] as const;
export type DiscoveryReason = (typeof reasons)[number];
const unexaminedReasons = [
  'unsupported_citation_format',
  'unrecognized_act_alias',
  'identity_unbound',
  'range_unresolved',
] as const;
export type UnexaminedDiscoveryReason = (typeof unexaminedReasons)[number];
export type UnexaminedDiscoveryLocation = Omit<
  DiscoveryLocation,
  'language'
> & {
  language: DiscoveryLocation['language'] | null;
  status: 'NOT_EXAMINED';
  reason: UnexaminedDiscoveryReason;
};
const unresolvedDateReasons = [
  'missing_explicit_date',
  'invalid_date',
  'ambiguous_date_association',
  'conflicting_dates',
  'date_language_not_established',
  'date_scope_outside_bound',
  'date_role_unclear',
] as const;
export type UnresolvedDateReason = (typeof unresolvedDateReasons)[number];
type DateSpan = {
  start: number;
  end: number;
  isoDate: string | null;
};
export type DiscoveryDateCapture =
  | {
      state: 'ATTACHED';
      requestedDate: string;
      reason: null;
      rule: string;
      spans: DateSpan[];
    }
  | {
      state: 'NO_DATE';
      requestedDate: null;
      reason: 'no_version_date_cue';
      rule: null;
      spans: [];
    }
  | {
      state: 'UNRESOLVED';
      requestedDate: null;
      reason: UnresolvedDateReason;
      rule: string | null;
      spans: DateSpan[];
    };
export type DiscoveryLocatorQualifier = {
  start: number;
  end: number;
  status: 'NOT_EXAMINED';
  scope: 'article_identity_only';
};
type DiscoveryProjection = {
  dateCapture?: DiscoveryDateCapture;
  historicalResearch?: HistoricalResearch;
  locatorQualifier?: DiscoveryLocatorQualifier;
};
export type DiscoveryResult =
  | ({
      status: 'CANDIDATE';
      candidate: Candidate;
      requestedDate: string | null;
    } & DiscoveryProjection)
  | ({
      status: 'NOT_FOUND';
      researchHandoff?: ResearchHandoff;
      researchHandoffUnavailable?: true;
      reason: DiscoveryReason;
    } & DiscoveryProjection)
  | ({
      status: 'AMBIGUOUS';
      reason: DiscoveryReason;
    } & DiscoveryProjection)
  | { status: 'NOT_EXAMINED'; reason: UnexaminedDiscoveryReason };

const obj = (x: unknown): Record<string, unknown> | null =>
  x !== null && typeof x === 'object' && !Array.isArray(x)
    ? (x as Record<string, unknown>)
    : null;
const date = (x: unknown): x is string =>
  typeof x === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(x);
const pilotSchema = 'caseproof-legal-discovery-v1';
const catalogSchema = 'caseproof-legal-discovery-v2';
type DiscoverySchema = typeof pilotSchema | typeof catalogSchema;

function matches(x: Record<string, unknown>, scope: DiscoveryScope): boolean {
  return (
    (x.schema === pilotSchema || x.schema === catalogSchema) &&
    x.case_id === scope.caseId &&
    x.brief_id === scope.briefId &&
    x.snapshot_hash === scope.snapshot
  );
}
export type DiscoveryCapability = {
  schema: DiscoverySchema;
  locations: DiscoveryLocation[];
  // Absent on older deployments. Absence does not establish zero
  // unexamined occurrences.
  unexaminedLocations?: UnexaminedDiscoveryLocation[];
  partial: boolean;
};

function validUnexaminedReason(x: unknown): x is UnexaminedDiscoveryReason {
  return unexaminedReasons.includes(x as UnexaminedDiscoveryReason);
}

function parseDateCapture(
  value: unknown,
  requestedDate: unknown,
): DiscoveryDateCapture {
  const x = obj(value);
  if (
    !x ||
    x.requested_date !== requestedDate ||
    (x.rule !== null &&
      (typeof x.rule !== 'string' || !/^[a-z_]{1,64}$/.test(x.rule))) ||
    !Array.isArray(x.spans) ||
    x.spans.length > 8
  )
    throw Error('discovery date evidence');
  const spans: DateSpan[] = [];
  for (const raw of x.spans) {
    const span = obj(raw);
    if (!span) throw Error('discovery date span');
    const { start, end, iso_date: isoDate } = span;
    if (
      typeof start !== 'number' ||
      typeof end !== 'number' ||
      !Number.isInteger(start) ||
      !Number.isInteger(end) ||
      start < 0 ||
      end <= start ||
      end > 300000 ||
      (isoDate !== null && !calendarDate(isoDate)) ||
      spans.some((old) => old.start < end && start < old.end)
    )
      throw Error('discovery date span');
    spans.push({ start, end, isoDate });
  }
  if (
    x.state === 'ATTACHED' &&
    calendarDate(x.requested_date) &&
    x.reason === null &&
    typeof x.rule === 'string' &&
    spans.length > 0 &&
    spans.every((span) => span.isoDate === x.requested_date)
  )
    return {
      state: x.state,
      requestedDate: x.requested_date,
      reason: null,
      rule: x.rule,
      spans,
    };
  if (
    x.state === 'NO_DATE' &&
    x.requested_date === null &&
    x.reason === 'no_version_date_cue' &&
    x.rule === null &&
    spans.length === 0
  )
    return {
      state: x.state,
      requestedDate: null,
      reason: x.reason,
      rule: null,
      spans: [],
    };
  if (
    x.state === 'UNRESOLVED' &&
    x.requested_date === null &&
    unresolvedDateReasons.includes(x.reason as UnresolvedDateReason)
  )
    return {
      state: x.state,
      requestedDate: null,
      reason: x.reason as UnresolvedDateReason,
      rule: x.rule,
      spans,
    };
  throw Error('discovery date state');
}

export function parseDiscoveryCapability(
  value: unknown,
  scope: DiscoveryScope,
): DiscoveryCapability | null {
  const x = obj(value);
  if (
    !x ||
    !matches(x, scope) ||
    (x.schema !== pilotSchema && x.schema !== catalogSchema) ||
    x.available !== true ||
    typeof x.partial !== 'boolean' ||
    !Array.isArray(x.locations) ||
    x.locations.length > 200 ||
    (x.unexamined_locations !== undefined &&
      (x.schema !== catalogSchema ||
        !Array.isArray(x.unexamined_locations) ||
        x.locations.length + x.unexamined_locations.length > 200))
  )
    return null;
  const locations: DiscoveryLocation[] = [];
  const keys = new Set<string>();
  for (const raw of x.locations) {
    const a = obj(raw);
    if (
      !a ||
      typeof a.region !== 'string' ||
      !a.region ||
      a.region.length > 512 ||
      !Number.isInteger(a.start) ||
      !Number.isInteger(a.end) ||
      typeof a.start !== 'number' ||
      typeof a.end !== 'number' ||
      a.start < 0 ||
      a.end <= a.start ||
      a.end > 300000 ||
      typeof a.article !== 'string' ||
      !(x.schema === catalogSchema
        ? /^(?:unique|[0-9A-Z][0-9A-Za-z.:/-]{0,95})$/.test(a.article)
        : /^[0-9IVX][0-9IVX./a-z]{0,63}$/.test(a.article)) ||
      (a.language !== 'fr' && a.language !== 'nl')
    )
      return null;
    const key = JSON.stringify([a.region, a.start, a.end]);
    if (keys.has(key)) return null;
    keys.add(key);
    locations.push({
      region: a.region,
      start: a.start,
      end: a.end,
      article: a.article,
      language: a.language,
    });
  }
  if (Array.isArray(x.unexamined_locations)) {
    const unexaminedLocations: UnexaminedDiscoveryLocation[] = [];
    for (const raw of x.unexamined_locations) {
      const a = obj(raw);
      if (
        !a ||
        typeof a.region !== 'string' ||
        !a.region ||
        a.region.length > 512 ||
        typeof a.start !== 'number' ||
        typeof a.end !== 'number' ||
        !Number.isInteger(a.start) ||
        !Number.isInteger(a.end) ||
        a.start < 0 ||
        a.end <= a.start ||
        a.end > 300000 ||
        typeof a.article !== 'string' ||
        !/^[\p{L}\p{N}][\p{L}\p{N}.:/-]{0,95}$/u.test(a.article) ||
        (a.language !== 'fr' && a.language !== 'nl' && a.language !== null) ||
        a.status !== 'NOT_EXAMINED' ||
        !validUnexaminedReason(a.reason)
      )
        return null;
      const key = JSON.stringify([a.region, a.start, a.end]);
      if (keys.has(key)) return null;
      keys.add(key);
      unexaminedLocations.push({
        region: a.region,
        start: a.start,
        end: a.end,
        article: a.article,
        language: a.language,
        status: a.status,
        reason: a.reason,
      });
    }
    return {
      schema: x.schema,
      locations,
      unexaminedLocations,
      partial: x.partial,
    };
  }
  return { schema: x.schema, locations, partial: x.partial };
}

export function parseDiscoveryResult(
  value: unknown,
  scope: DiscoveryScope,
  location: DiscoveryLocation | UnexaminedDiscoveryLocation,
  schema: DiscoverySchema = pilotSchema,
): DiscoveryResult {
  const x = obj(value);
  const a = obj(x?.anchor);
  if (
    !x ||
    !a ||
    !matches(x, scope) ||
    x.schema !== schema ||
    x.verified !== false ||
    x.edition !== 'NOT_ESTABLISHED' ||
    a.region !== location.region ||
    a.start !== location.start ||
    a.end !== location.end ||
    a.article !== location.article ||
    x.language !== location.language ||
    (x.requested_date !== null && !date(x.requested_date)) ||
    !Array.isArray(x.candidates)
  ) {
    throw Error('discovery scope');
  }

  if (
    x.research_handoff !== undefined &&
    (schema !== catalogSchema ||
      x.status !== 'NOT_FOUND' ||
      (x.reason !== 'article_not_indexed' &&
        x.reason !== 'document_not_indexed') ||
      x.article !== location.article)
  )
    throw Error('discovery research handoff scope');

  if (x.status === 'NOT_EXAMINED') {
    if (
      schema !== catalogSchema ||
      x.candidates.length !== 0 ||
      x.requested_date !== null ||
      x.date_capture !== undefined ||
      x.historical_research !== undefined ||
      x.locator_qualifier !== undefined ||
      (x.article !== null && x.article !== location.article) ||
      !validUnexaminedReason(x.reason) ||
      ('status' in location && x.reason !== location.reason)
    )
      throw Error('discovery unexamined');
    return { status: 'NOT_EXAMINED', reason: x.reason };
  }
  // A coverage-only anchor never becomes a source candidate or a lookup
  // result, even if a response unexpectedly includes one.
  if ('status' in location) throw Error('discovery coverage-only anchor');
  const projection: DiscoveryProjection = {};
  if (x.locator_qualifier !== undefined) {
    const qualifier = obj(x.locator_qualifier);
    if (
      schema !== catalogSchema ||
      !qualifier ||
      typeof qualifier.start !== 'number' ||
      typeof qualifier.end !== 'number' ||
      !Number.isInteger(qualifier.start) ||
      !Number.isInteger(qualifier.end) ||
      qualifier.start <= location.start ||
      qualifier.end <= qualifier.start ||
      qualifier.end > location.end ||
      qualifier.status !== 'NOT_EXAMINED' ||
      qualifier.scope !== 'article_identity_only' ||
      Object.keys(qualifier).some(
        (key) => !['start', 'end', 'status', 'scope'].includes(key),
      )
    )
      throw Error('discovery locator qualifier');
    projection.locatorQualifier = {
      start: qualifier.start,
      end: qualifier.end,
      status: qualifier.status,
      scope: qualifier.scope,
    };
  }
  if (x.date_capture !== undefined) {
    if (schema !== catalogSchema) throw Error('discovery date schema');
    projection.dateCapture = parseDateCapture(x.date_capture, x.requested_date);
  }

  if (x.historical_research !== undefined) {
    if (schema !== catalogSchema || !projection.dateCapture)
      throw Error('historical research requires dated catalog schema');
    projection.historicalResearch = parseHistoricalResearch(
      x.historical_research,
      {
        primaryStatus: x.status,
        article: location.article,
        language: location.language,
        requestedDate: projection.dateCapture.requestedDate,
      },
    );
  }

  if (x.status === 'AMBIGUOUS' || x.status === 'NOT_FOUND') {
    if (
      schema === catalogSchema &&
      x.article !== null &&
      x.article !== location.article
    )
      throw Error('catalog abstention anchor');
    if (
      x.candidates.length !== 0 ||
      !reasons.includes(x.reason as DiscoveryReason)
    ) {
      throw Error('discovery abstention');
    }
    const reason = x.reason as DiscoveryReason;
    if (
      (x.status === 'AMBIGUOUS') !==
      (reason === 'ambiguous_act' || reason === 'ambiguous_identity')
    ) {
      throw Error('discovery status');
    }
    if (x.status === 'NOT_FOUND' && x.research_handoff !== undefined) {
      try {
        const researchHandoff = parseResearchHandoff(x.research_handoff, {
          reason,
          article: location.article,
          language: location.language,
          qualified: !!projection.locatorQualifier,
        });
        return { status: x.status, reason, ...projection, researchHandoff };
      } catch {
        // Withhold all malformed secondary metadata. Never mask a valid primary
        // abstention and never fall back to a constructed or unapproved link.
        return {
          status: x.status,
          reason,
          ...projection,
          researchHandoffUnavailable: true,
        };
      }
    }
    return { status: x.status, reason, ...projection };
  }

  const c = obj(x.candidates[0]);
  if (
    x.status !== 'CANDIDATE' ||
    x.reason !== null ||
    x.candidates.length !== 1 ||
    !c ||
    c.source !== 'LawCodex/be' ||
    c.commit !== 'cbfb9da3336b0360cd663b8aadecefabd950ef4e' ||
    typeof c.blob_sha256 !== 'string' ||
    c.blob_sha256.length !== 64 ||
    !/^[0-9a-f]{64}$/.test(c.blob_sha256) ||
    c.language !== location.language ||
    typeof c.numac !== 'string' ||
    c.numac.length !== 10 ||
    !/^[0-9]{4}[0-9A-Z][0-9]{5}$/.test(c.numac) ||
    c.snapshot_date !== '2026-10-15' ||
    (c.last_amended !== null && !date(c.last_amended))
  ) {
    throw Error('discovery candidate');
  }

  let detail: Pick<
    Candidate,
    'title' | 'documentType' | 'region' | 'signatureDate' | 'publishedDate'
  > = {};
  if (schema === pilotSchema) {
    if (
      c.article !== location.article ||
      typeof c.eli !== 'string' ||
      !(
        (c.act === 'belgium:code-civil' &&
          ((c.subdivision === 'book-5' && location.article.startsWith('5.')) ||
            (c.subdivision === 'book-8' &&
              location.article.startsWith('8.')))) ||
        (c.act === 'belgium:old-code-civil' && c.subdivision === null) ||
        (c.act === 'belgium:code-judiciaire' &&
          typeof c.subdivision === 'string' &&
          /^part-[1-8]$/.test(c.subdivision))
      )
    )
      throw Error('pilot discovery scope');
  } else {
    if (
      x.article !== location.article ||
      typeof c.title !== 'string' ||
      c.title.length < 1 ||
      c.title.length > 4096 ||
      Array.from(c.title).some((char) => {
        const point = char.codePointAt(0) ?? 0;
        return point < 32 || point === 127;
      }) ||
      typeof c.document_type !== 'string' ||
      !/^[a-z][a-z0-9:-]{0,95}$/.test(c.document_type) ||
      typeof c.jurisdiction !== 'string' ||
      !/^be(?:-[a-z0-9]{1,16})*$/.test(c.jurisdiction) ||
      (c.region !== null &&
        (typeof c.region !== 'string' ||
          !regions.includes(c.region as DiscoveryRegion))) ||
      c.mirror_status !== 'in_force' ||
      !date(c.signature_date) ||
      (c.published_date !== null && !date(c.published_date)) ||
      (c.eli !== null && typeof c.eli !== 'string')
    )
      throw Error('catalog discovery scope');
    detail = {
      title: c.title,
      documentType: c.document_type,
      region: c.region as DiscoveryRegion | null,
      signatureDate: c.signature_date,
      publishedDate: c.published_date,
    };
  }

  // Accept only an exact language/NUMAC-bound official ELI link. A missing
  // link remains null in the broad catalog. Never invent a publisher URL.
  let eli: string | null = null;
  if (typeof c.eli === 'string') {
    const link = new RegExp(
      '^https://(?:www\\.)?ejustice\\.just\\.fgov\\.be/eli/' +
        '([a-z][a-z0-9_-]{0,63})/[0-9]{4}/[0-9]{2}/[0-9]{2}/' +
        c.numac +
        '/justel$',
    );
    const parts = link.exec(c.eli);
    const kind = parts?.[1];
    const opposite =
      location.language === 'fr'
        ? ['wet', 'besluit', 'decreet', 'ordonnantie', 'grondwet', 'akkoord']
        : ['loi', 'arrete', 'decret', 'ordonnance', 'constitution', 'accord'];
    if (
      c.eli.trim() !== c.eli ||
      !kind ||
      opposite.includes(kind) ||
      (schema === pilotSchema &&
        kind !== (location.language === 'fr' ? 'loi' : 'wet'))
    ) {
      throw Error('discovery ELI');
    }
    eli = c.eli;
  }
  return {
    status: 'CANDIDATE',
    requestedDate: x.requested_date,
    ...projection,
    candidate: {
      source: c.source,
      commit: c.commit,
      numac: c.numac,
      eli,
      snapshot_date: c.snapshot_date,
      last_amended: c.last_amended,
      ...detail,
    },
  };
}
