import type { DossierView } from '../../shared/api';

type LegalCheck = NonNullable<DossierView['legal_check']>;
type Inventory = NonNullable<LegalCheck['unassessed_article_inventory']>;
export type DiscoveryLocation = Inventory['locations'][number];
export type DiscoveryScope = {
  caseId: string;
  briefId: string;
  snapshot: string;
};
type Candidate = {
  source: string;
  commit: string;
  numac: string;
  eli: string;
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
] as const;
export type DiscoveryReason = (typeof reasons)[number];
export type DiscoveryResult =
  | { status: 'CANDIDATE'; candidate: Candidate; requestedDate: string | null }
  | { status: 'AMBIGUOUS' | 'NOT_FOUND'; reason: DiscoveryReason };

const obj = (x: unknown): Record<string, unknown> | null =>
  x !== null && typeof x === 'object' && !Array.isArray(x)
    ? (x as Record<string, unknown>)
    : null;
const date = (x: unknown): x is string =>
  typeof x === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(x);
function matches(x: Record<string, unknown>, scope: DiscoveryScope): boolean {
  return (
    x.schema === 'caseproof-legal-discovery-v1' &&
    x.case_id === scope.caseId &&
    x.brief_id === scope.briefId &&
    x.snapshot_hash === scope.snapshot
  );
}
export type DiscoveryCapability = {
  locations: DiscoveryLocation[];
  partial: boolean;
};

export function parseDiscoveryCapability(
  value: unknown,
  scope: DiscoveryScope,
): DiscoveryCapability | null {
  const x = obj(value);
  if (
    !x ||
    !matches(x, scope) ||
    x.available !== true ||
    typeof x.partial !== 'boolean' ||
    !Array.isArray(x.locations) ||
    x.locations.length > 200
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
      !/^[0-9IVX][0-9IVX./a-z]{0,63}$/.test(a.article) ||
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
  return { locations, partial: x.partial };
}

export function parseDiscoveryResult(
  value: unknown,
  scope: DiscoveryScope,
  location: DiscoveryLocation,
): DiscoveryResult {
  const x = obj(value);
  const a = obj(x?.anchor);
  if (
    !x ||
    !a ||
    !matches(x, scope) ||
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

  if (x.status === 'AMBIGUOUS' || x.status === 'NOT_FOUND') {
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
    return { status: x.status, reason };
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
    c.article !== location.article ||
    c.language !== location.language ||
    typeof c.numac !== 'string' ||
    c.numac.length !== 10 ||
    !/^[0-9]{4}[0-9A-Z][0-9]{5}$/.test(c.numac) ||
    typeof c.eli !== 'string' ||
    c.snapshot_date !== '2026-10-15' ||
    !(
      (c.act === 'belgium:code-civil' &&
        ((c.subdivision === 'book-5' && location.article.startsWith('5.')) ||
          (c.subdivision === 'book-8' && location.article.startsWith('8.')))) ||
      (c.act === 'belgium:old-code-civil' && c.subdivision === null) ||
      (c.act === 'belgium:code-judiciaire' &&
        typeof c.subdivision === 'string' &&
        /^part-[1-8]$/.test(c.subdivision))
    ) ||
    (c.last_amended !== null && !date(c.last_amended))
  ) {
    throw Error('discovery candidate');
  }
  // Accept only an exact language/NUMAC-bound official ELI link. Never pass a
  // mirror-provided arbitrary URI or credentials into the browser.
  const link = new RegExp(
    '^https://(?:www\\.)?ejustice\\.just\\.fgov\\.be/eli/' +
      (location.language === 'fr' ? 'loi' : 'wet') +
      '/[0-9]{4}/[0-9]{2}/[0-9]{2}/' +
      c.numac +
      '/justel$',
  );
  if (c.eli.trim() !== c.eli || !link.test(c.eli)) throw Error('discovery ELI');
  return {
    status: 'CANDIDATE',
    requestedDate: x.requested_date,
    candidate: {
      source: c.source,
      commit: c.commit,
      numac: c.numac,
      eli: c.eli,
      snapshot_date: c.snapshot_date,
      last_amended: c.last_amended,
    },
  };
}
