import { calendarDate } from './legalDiscoveryDates';

type LinkRole =
  | 'archive'
  | 'repeal_publication'
  | 'tax_year_publication'
  | 'amending_publication';
type Link = { role: LinkRole; url: string };
type Base = {
  numac: string;
  article: string;
  language: 'fr' | 'nl';
  links: Link[];
};
export type ResearchHandoff = Base &
  (
    | {
        kind: 'repeal_archive';
        archive: string;
        repeal: string;
        amendingAct: string;
        amendment: string;
        application: string;
      }
    | {
        kind: 'tax_year_publication';
        incomeYear: number;
        assessmentYear: number;
        updatedThrough: string;
      }
    | {
        kind: 'amending_publication';
        paragraph: number;
        amendingAct: string;
        amendment: string;
        application: string;
      }
  );
type Context = {
  reason: unknown;
  article: string;
  language: 'fr' | 'nl';
  qualified: boolean;
};

function invalid(): never {
  throw Error('invalid discovery research handoff');
}
function fields(
  value: unknown,
  keys: readonly string[],
): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    return invalid();
  const r = value as Record<string, unknown>;
  if (
    Object.keys(r).length !== keys.length ||
    keys.some((k) => !Object.hasOwn(r, k))
  )
    return invalid();
  return r;
}
function token(x: unknown, pattern: RegExp): x is string {
  return typeof x === 'string' && x.trim() === x && pattern.test(x);
}
function numac(x: unknown): x is string {
  return token(x, /^[0-9]{4}[0-9A-Z][0-9]{5}$/);
}
function article(x: unknown): x is string {
  // Official article references, not prose. The server validates canonical syntax.
  return (
    typeof x === 'string' &&
    x.length <= 96 &&
    token(x, /^(?:unique|[0-9A-Z][0-9A-Za-z.:/-]{0,95})$/)
  );
}
function year(x: unknown): x is number {
  return Number.isInteger(x) && typeof x === 'number' && x >= 1000 && x <= 9999;
}

// The server owns the reviewed source list and per-operation permissions. Here we
// check the *shape* of its links; we never construct a link, guess a target or
// turn metadata into an edition. The CGI archive binds its language and NUMAC.
function safeLink(
  raw: unknown,
  role: LinkRole,
  target: string,
  lang: string,
  archive: unknown,
): string {
  if (
    typeof raw !== 'string' ||
    raw.length > 1024 ||
    !/^[\x21-\x7e]+$/.test(raw)
  )
    return invalid();
  const u = new URL(raw);
  if (
    raw !== u.href ||
    u.protocol !== 'https:' ||
    u.username ||
    u.password ||
    u.port
  )
    return invalid();
  if (role === 'tax_year_publication') {
    if (
      u.origin !== 'https://finances.wallonie.be' ||
      u.search ||
      !/^\/files\/NOSTRA\/textes%20legaux\/(?:[A-Za-z0-9_-]|%20){1,240}\.pdf$/.test(
        u.pathname,
      ) ||
      !/^#page=[1-9][0-9]{0,4}$/.test(u.hash)
    )
      return invalid();
  } else {
    if (u.origin !== 'https://www.ejustice.just.fgov.be') return invalid();
    if (role === 'archive') {
      const p = u.searchParams;
      const keys = [
        'arch',
        'caller',
        'cn_search',
        'language',
        'lg_txt',
        'numac_search',
        'sort',
        'type',
        'view_numac',
      ];
      const cn = p.get('cn_search');
      if (
        u.pathname !== '/cgi_loi/article.pl' ||
        u.hash ||
        !/^\?[a-zA-Z0-9_=&]{1,420}$/.test(u.search) ||
        p.size !== keys.length ||
        keys.some((k) => p.getAll(k).length !== 1) ||
        p.get('arch') !== archive ||
        p.get('caller') !== 'eli' ||
        !numac(cn) ||
        p.get('language') !== lang ||
        p.get('lg_txt') !== lang ||
        p.get('numac_search') !== target ||
        p.get('sort') !== '' ||
        p.get('type') !== '' ||
        ![
          target + lang + 'x' + cn + lang + 'x',
          target + lang + 'x' + cn + lang + 'x' + target + lang,
        ].includes(p.get('view_numac') ?? '')
      )
        return invalid();
    } else {
      if (
        u.search ||
        !/^\/mopdf\/\d{4}\/\d{2}\/\d{2}_\d{1,2}\.pdf$/.test(u.pathname) ||
        !/^#page=[1-9][0-9]{0,4}$/.test(u.hash)
      )
        return invalid();
    }
  }
  return raw;
}
export function parseResearchHandoff(
  value: unknown,
  ctx: Context,
): ResearchHandoff {
  const x = fields(value, [
    'status',
    'kind',
    'target_numac',
    'article',
    'language',
    'paragraph',
    'edition',
    'verified',
    'links',
    'scope',
  ]);
  const s = fields(x.scope, [
    'archive_number',
    'repeal_date',
    'income_year',
    'assessment_year',
    'updated_through',
    'amending_numac',
    'amendment_article',
    'application_article',
  ]);
  if (
    (ctx.reason !== 'document_not_indexed' &&
      ctx.reason !== 'article_not_indexed') ||
    x.status !== 'RESEARCH_ONLY' ||
    x.edition !== 'NOT_ESTABLISHED' ||
    x.verified !== false ||
    !numac(x.target_numac) ||
    x.article !== ctx.article ||
    x.language !== ctx.language ||
    !Array.isArray(x.links)
  )
    return invalid();
  const target = x.target_numac;
  const roles: LinkRole[] =
    x.kind === 'repeal_archive'
      ? ['archive', 'repeal_publication']
      : x.kind === 'tax_year_publication'
        ? ['tax_year_publication']
        : x.kind === 'amending_publication'
          ? ['amending_publication']
          : invalid();
  if (x.links.length !== roles.length) return invalid();
  const links: Link[] = [];
  for (const raw of x.links) {
    const l = fields(raw, ['role', 'url']);
    const role = roles.find((r) => l.role === r);
    if (!role || links.some((item) => item.role === role)) return invalid();
    links.push({
      role,
      url: safeLink(l.url, role, target, ctx.language, s.archive_number),
    });
  }
  const base = {
    numac: target,
    article: ctx.article,
    language: ctx.language,
    links,
  };
  const nulls = (...vs: unknown[]) => vs.every((v) => v === null);
  const fiscalNull = nulls(s.income_year, s.assessment_year, s.updated_through);
  if (
    x.kind === 'tax_year_publication' &&
    ctx.reason === 'document_not_indexed' &&
    !ctx.qualified &&
    x.paragraph === null &&
    nulls(
      s.archive_number,
      s.repeal_date,
      s.amending_numac,
      s.amendment_article,
      s.application_article,
    ) &&
    year(s.income_year) &&
    year(s.assessment_year) &&
    calendarDate(s.updated_through)
  ) {
    return {
      ...base,
      kind: x.kind,
      incomeYear: s.income_year,
      assessmentYear: s.assessment_year,
      updatedThrough: s.updated_through,
    };
  }
  if (
    !numac(s.amending_numac) ||
    s.amending_numac === target ||
    !article(s.amendment_article) ||
    !article(s.application_article) ||
    !fiscalNull
  )
    return invalid();
  const act = {
    amendingAct: s.amending_numac,
    amendment: s.amendment_article,
    application: s.application_article,
  };
  if (
    x.kind === 'repeal_archive' &&
    ctx.reason === 'article_not_indexed' &&
    !ctx.qualified &&
    x.paragraph === null &&
    token(s.archive_number, /^[0-9]{3}$/) &&
    calendarDate(s.repeal_date)
  ) {
    return {
      ...base,
      ...act,
      kind: x.kind,
      archive: s.archive_number,
      repeal: s.repeal_date,
    };
  }
  if (
    x.kind === 'amending_publication' &&
    ctx.reason === 'document_not_indexed' &&
    ctx.qualified &&
    typeof x.paragraph === 'number' &&
    Number.isInteger(x.paragraph) &&
    x.paragraph >= 1 &&
    x.paragraph <= 999 &&
    nulls(s.archive_number, s.repeal_date)
  ) {
    return { ...base, ...act, kind: x.kind, paragraph: x.paragraph };
  }
  return invalid();
}
