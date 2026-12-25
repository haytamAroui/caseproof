import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  parseDiscoveryResult,
  type DiscoveryLocation,
} from './legalDiscoveryContract';
import { MissingSourceResearchNotice } from './MissingSourceResearchNotice';

const scope = {
  caseId: 'synthetic',
  briefId: 'draft',
  snapshot: 'a'.repeat(64),
};
const schema = 'caseproof-legal-discovery-v2';
const emptyScope = {
  archive_number: null,
  repeal_date: null,
  income_year: null,
  assessment_year: null,
  updated_through: null,
  amending_numac: null,
  amendment_article: null,
  application_article: null,
};
const nil = {
  status: 'RESEARCH_ONLY',
  edition: 'NOT_ESTABLISHED',
  verified: false,
  paragraph: null,
};
const archiveUrl =
  'https://www.ejustice.just.fgov.be/cgi_loi/article.pl?arch=047&caller=eli&cn_search=1804032133&language=fr&lg_txt=fr&numac_search=1804032153&sort=&type=&view_numac=1804032153frx1804032133frx';
const gazette =
  'https://www.ejustice.just.fgov.be/mopdf/2022/07/01_1.pdf#page=50';
const taxUrl =
  'https://finances.wallonie.be/files/NOSTRA/textes%20legaux/code%20des%20impots%20sur%20le%20revenu%20-%20exercice%202022.pdf#page=121';
const archive = {
  ...nil,
  kind: 'repeal_archive',
  target_numac: '1804032153',
  article: '1134',
  language: 'fr',
  links: [
    { role: 'archive', url: archiveUrl },
    { role: 'repeal_publication', url: gazette },
  ],
  scope: {
    ...emptyScope,
    archive_number: '047',
    repeal_date: '2023-01-01',
    amending_numac: '2022032058',
    amendment_article: '62',
    application_article: '64',
  },
};
const tax = {
  ...nil,
  kind: 'tax_year_publication',
  target_numac: '1992041050',
  article: '49',
  language: 'fr',
  links: [{ role: 'tax_year_publication', url: taxUrl }],
  scope: {
    ...emptyScope,
    income_year: 2025,
    assessment_year: 2026,
    updated_through: '2024-12-31',
  },
};
const amendment = {
  ...nil,
  kind: 'amending_publication',
  target_numac: '1992041050',
  article: '344',
  language: 'nl',
  paragraph: 1,
  links: [
    {
      role: 'amending_publication',
      url: 'https://www.ejustice.just.fgov.be/mopdf/2012/04/06_3.pdf#page=48',
    },
  ],
  scope: {
    ...emptyScope,
    amending_numac: '2012021063',
    amendment_article: '167',
    application_article: '169',
  },
};
function base(article: string, lang: 'fr' | 'nl' = 'fr') {
  const anchor = { region: 'word/document.xml', start: 0, end: 70, article };
  return {
    scope,
    location: { ...anchor, language: lang },
    value: {
      schema,
      case_id: scope.caseId,
      brief_id: scope.briefId,
      snapshot_hash: scope.snapshot,
      anchor,
      article,
      language: lang,
      edition: 'NOT_ESTABLISHED',
      verified: false,
      status: 'NOT_FOUND',
      reason: 'article_not_indexed',
      requested_date: null,
      candidates: [],
    },
  };
}
const qualifier = {
  start: 19,
  end: 22,
  status: 'NOT_EXAMINED',
  scope: 'article_identity_only',
};
function parse(raw: unknown, loc: DiscoveryLocation) {
  return parseDiscoveryResult(raw, scope, loc, schema);
}
function shown(tested: typeof archive | typeof tax | typeof amendment) {
  const pair = base(tested.article, tested.language === 'fr' ? 'fr' : 'nl');
  const result = parse(
    {
      ...pair.value,
      reason:
        tested.kind === 'repeal_archive'
          ? 'article_not_indexed'
          : 'document_not_indexed',
      research_handoff: tested,
      ...(tested.kind === 'amending_publication'
        ? { locator_qualifier: qualifier }
        : {}),
    },
    pair.location,
  );
  if (result.status !== 'NOT_FOUND' || !result.researchHandoff)
    throw Error('primary should stay NOT_FOUND');
  return result.researchHandoff;
}
describe('separate research handoff', () => {
  it.each([archive, tax, amendment])(
    'returns a bounded research notice for $kind without a candidate',
    (rec) => {
      const lead = shown(rec);
      expect(lead.kind).toBe(rec.kind);
      expect(lead).not.toHaveProperty('text');
      const html = renderToStaticMarkup(
        createElement(MissingSourceResearchNotice, {
          research: lead,
          msg: (_f, _n, e) => e,
        }),
      );
      expect(html).toContain('applicable edition has not been established');
      expect(html).toContain('referrerPolicy="no-referrer"');
      expect(html).toContain('rel="noopener noreferrer"');
      expect(html).toContain('target="_blank"');
      expect(html).toContain(rec.target_numac);
      if (rec.kind === 'amending_publication')
        expect(html).toContain('not a consolidation');
      if (rec.kind === 'tax_year_publication')
        expect(html).toContain('2024-12-31');
      if (rec.kind === 'repeal_archive')
        expect(html).toContain('transitional provisions');
    },
  );
  it.each([
    [
      0,
      'Piste officielle à consulter',
      'l’édition applicable n’est pas établie',
    ],
    [
      1,
      'Officiële bron om te raadplegen',
      'de toepasselijke versie is niet vastgesteld',
    ],
    [
      2,
      'Official source to investigate',
      'applicable edition has not been established',
    ],
  ] as const)(
    'labels the research-only output in locale %s',
    (idx, title, limit) => {
      const html = renderToStaticMarkup(
        createElement(MissingSourceResearchNotice, {
          research: shown(archive),
          msg: (f, n, e) => [f, n, e][idx]!,
        }),
      );
      expect(html).toContain(title);
      expect(html).toContain(limit);
    },
  );
  it('omits the handoff on denied, legacy or unconfigured responses', () => {
    const { value, location } = base('1134');
    expect(parse(value, location)).toEqual({
      status: 'NOT_FOUND',
      reason: 'article_not_indexed',
    });
    expect(
      parseDiscoveryResult(
        { ...value, schema: 'caseproof-legal-discovery-v1' },
        scope,
        location,
      ),
    ).not.toHaveProperty('researchHandoff');
    expect(() =>
      parseDiscoveryResult(
        {
          ...value,
          research_handoff: archive,
          schema: 'caseproof-legal-discovery-v1',
        },
        scope,
        location,
      ),
    ).toThrow();
  });
  it.each([
    { status: 'VERIFIED' },
    { verified: true },
    { edition: 'CURRENT' },
    { legal_support_verified: true },
    { body: 'ignored?' },
    { target_numac: '1992041050' },
    { article: '1135' },
    { language: 'nl' },
    { paragraph: 1 },
    { kind: 'CANDIDATE' },
    { scope: { ...archive.scope, unreviewed: true } },
    { scope: { ...archive.scope, repeal_date: '2023-02-31' } },
    { scope: { ...archive.scope, archive_number: '046' } },
    { links: [archive.links[0]] },
    { links: [archive.links[0], archive.links[0]] },
    {
      links: [
        {
          role: 'archive',
          url: archiveUrl.replace('language=fr', 'language=nl'),
        },
        archive.links[1],
      ],
    },
    {
      links: [
        { role: 'archive', url: archiveUrl + '&redirect=https://example.com' },
        archive.links[1],
      ],
    },
    {
      links: [
        archive.links[0],
        { role: 'repeal_publication', url: gazette + '?case=unapproved' },
      ],
    },
  ])(
    'rejects extra authority, mismatched archive identity, incomplete links and scope',
    (bad) => {
      const { value, location } = base('1134');
      expect(
        parse({ ...value, research_handoff: { ...archive, ...bad } }, location),
      ).toEqual({
        status: 'NOT_FOUND',
        reason: 'article_not_indexed',
        researchHandoffUnavailable: true,
      });
    },
  );
  it.each([
    'javascript:alert(1)',
    'https://finances.wallonie.be.evil.example/files/NOSTRA/textes%20legaux/test.pdf#page=1',
    taxUrl.replace('https://', 'http://'),
    taxUrl.replace('https://', 'https://host@'),
    taxUrl.replace('code%20des', '%2fother%2fcode%20des'),
    taxUrl.replace('/files/', '/else/../files/'),
    taxUrl.replace('#page=121', '?draft=private#page=121'),
  ])('rejects unsafe tax link', (url) => {
    const { value, location } = base('49');
    expect(
      parse(
        {
          ...value,
          reason: 'document_not_indexed',
          research_handoff: {
            ...tax,
            links: [{ role: 'tax_year_publication', url }],
          },
        },
        location,
      ),
    ).toEqual({
      status: 'NOT_FOUND',
      reason: 'document_not_indexed',
      researchHandoffUnavailable: true,
    });
  });
  it.each([
    { schema: 'caseproof-legal-discovery-v1' },
    { case_id: 'elsewhere' },
    { brief_id: 'other' },
    { snapshot_hash: 'b'.repeat(64) },
    { status: 'NOT_EXAMINED', reason: 'identity_unbound' },
    { status: 'AMBIGUOUS', reason: 'ambiguous_identity' },
    { status: 'CANDIDATE' },
    { reason: 'index_unavailable' },
    { article: null },
    { verified: true },
  ])('cannot attach on unapproved result, scope or locator', (bad) => {
    const { value, location } = base('1134');
    expect(() =>
      parse({ ...value, research_handoff: archive, ...bad }, location),
    ).toThrow();
  });
  it('requires a checked qualifier span before rendering an amendment to a paragraph', () => {
    const { value, location } = base('344', 'nl');
    const raw = {
      ...value,
      reason: 'document_not_indexed',
      research_handoff: amendment,
    };
    expect(parse(raw, location)).toEqual({
      status: 'NOT_FOUND',
      reason: 'document_not_indexed',
      researchHandoffUnavailable: true,
    });
    expect(() =>
      parse({ ...raw, locator_qualifier: { ...qualifier, end: 71 } }, location),
    ).toThrow();
  });
  it('does not apply a whole-article locator to a subdivision', () => {
    const { value, location } = base('1134');
    const result = parse(
      { ...value, locator_qualifier: qualifier, research_handoff: archive },
      location,
    );
    expect(result).not.toHaveProperty('researchHandoff');
    expect(result).toHaveProperty('researchHandoffUnavailable', true);
  });
  it('also accepts the long publisher archive address, bound to the same act and language', () => {
    const links = [
      { role: 'archive', url: archiveUrl + '1804032153fr' },
      archive.links[1]!,
    ];
    expect(shown({ ...archive, links }).kind).toBe('repeal_archive');
  });
});
