import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, it, expect } from 'vitest';
import { HistoricalResearchPanel } from './HistoricalResearchPanel';
import { parseHistoricalResearch } from './legalDiscoveryHistoricalContract';
import { parseDiscoveryResult } from './legalDiscoveryContract';

const pin = '7023dea256288742b76655079a4c4722555975d4';
const day = '2000-02-29';
const ctx = {
  primaryStatus: 'CANDIDATE',
  language: 'fr' as const,
  article: '37',
  requestedDate: day,
};
const empty = {
  status: 'NOT_CONFIGURED',
  reason: 'not_configured',
  requested_date: day,
  mapping: null,
  source: null,
  pinned_commit: null,
  source_act: null,
  source_article: null,
  language: null,
  lead: null,
  timing: [],
  details: [],
  numac: null,
  edition: 'NOT_ESTABLISHED',
  research_only: true,
  verified: false,
};
const mapped = {
  ...empty,
  source: 'lexifina/belgium-law',
  pinned_commit: pin,
  mapping: { review_id: 'test-fixture:37', evidence_sha256: 'c'.repeat(64) },
  language: 'fr',
  source_act: 'fixture-act',
  source_article: 'art-037',
};
const version = {
  kind: 'text',
  commit: 'd'.repeat(40),
  path: 'fixtures/act/art-037.md',
  git_blob_sha: 'e'.repeat(40),
  raw_sha256: 'f'.repeat(64),
  mirror_in_force: '1999-01-02',
  reported_publication: null,
  amending_act_label: null,
  date_role: 'first_recorded_baseline_or_initial_act',
};
const item = {
  ...mapped,
  status: 'HISTORICAL_LEAD',
  reason: 'mirror_history_only',
  lead: version,
};
const noLead = {
  ...mapped,
  status: 'NO_LEAD',
  reason: 'before_first_recorded_version',
};
const retro = {
  effective: '2000-02-01',
  publication: '2000-03-01',
  amending_act_label: 'Fixture',
};
const parse = (r: unknown) => parseHistoricalResearch(r, ctx);
const notice = (r: ReturnType<typeof parse> | undefined, language: 0 | 1 | 2) =>
  renderToStaticMarkup(
    createElement(HistoricalResearchPanel, {
      research: r,
      msg: (...texts) => texts[language],
    }),
  );

describe('historical discovery has a closed metadata-only contract', () => {
  it('keeps archive origin, reviewed mapping, and frozen version separate from official evidence', () => {
    expect(parse(item)).toMatchObject({
      status: 'HISTORICAL_LEAD',
      mapping: {
        source: 'lexifina/belgium-law',
        pin,
        reviewId: 'test-fixture:37',
      },
      lead: {
        dateRole: 'first_recorded_baseline_or_initial_act',
        mirrorDate: '1999-01-02',
      },
    });
    expect(
      parse({
        ...item,
        lead: {
          ...version,
          date_role: 'recorded_later_change',
          amending_act_label: 'Test art. 37',
        },
      }),
    ).toMatchObject({
      lead: { dateRole: 'recorded_later_change', label: 'Test art. 37' },
    });
  });
  it.each([
    { source: 'another-mirror' },
    { pinned_commit: 'd'.repeat(40) },
    { verified: true },
    { edition: 'CONFIRMED' },
    { research_only: false },
    { numac: '2000F00000' },
    { article_text: 'never emit' },
    { status: 'VERIFIED' },
    { language: 'nl' },
    { requested_date: '2000-02-01' },
    { source_article: 'art-0038' },
    { source_article: 'art-37.1' },
    { source_act: 'bad/path' },
    { mapping: null },
    { mapping: { review_id: 'bad token', evidence_sha256: 'c'.repeat(64) } },
    { mapping: { ...mapped.mapping, evidence_sha256: 'x'.repeat(64) } },
    { lead: null },
    { timing: [retro] },
    { details: ['unreviewed free text'] },
    { lead: { ...version, path: '../../art-037.md' } },
    { lead: { ...version, path: 'https://example.test/art-037.md' } },
    { lead: { ...version, path: 'act/art-038.md' } },
    { lead: { ...version, path: '/root/art-037.md' } },
    { lead: { ...version, commit: 'not a commit' } },
    { lead: { ...version, git_blob_sha: 42 } },
    { lead: { ...version, raw_sha256: 'a'.repeat(63) } },
    { lead: { ...version, raw_sha256: 'a'.repeat(64) + '\n' } },
    { lead: { ...version, date_role: 'confirmed_edition' } },
    { lead: { ...version, kind: 'placeholder' } },
    { lead: { ...version, mirror_in_force: '1900-02-29' } },
    { lead: { ...version, mirror_in_force: '2000-03-01' } },
    { lead: { ...version, reported_publication: '2000-02-30' } },
    { lead: { ...version, amending_act_label: '<h1>approved</h1>' } },
    { lead: { ...version, text: 'unexpected body' } },
  ])('refuses mismatched, unbound or authoritative lead (%j)', (patch) =>
    expect(() => parse({ ...item, ...patch })).toThrow(),
  );
  it('binds original candidate state, language, date and numeric article to the historical projection', () => {
    for (const patch of [
      { primaryStatus: 'AMBIGUOUS' },
      { primaryStatus: 'NOT_FOUND' },
      { article: '8.5' },
      { article: '370' },
      { requestedDate: null },
      { language: 'nl' as const },
    ]) {
      expect(() =>
        parseHistoricalResearch(item, { ...ctx, ...patch }),
      ).toThrow();
    }
    const nl = parseHistoricalResearch(
      { ...item, language: 'nl' },
      { ...ctx, language: 'nl' },
    );
    expect(nl).toMatchObject({ mapping: { language: 'nl' } });
  });
  it('preserves explicit unmapped and unavailable states without cross-filling an identity', () => {
    expect(parse(empty)).toEqual({
      status: 'NOT_CONFIGURED',
      reason: 'not_configured',
    });
    expect(
      parse({
        ...empty,
        status: 'UNAVAILABLE',
        reason: 'history_artifact_unavailable',
      }).status,
    ).toBe('UNAVAILABLE');
    for (const reason of [
      'historical_binding_missing',
      'historical_binding_stale',
    ])
      expect(parse({ ...empty, status: 'NO_LEAD', reason })).toMatchObject({
        status: 'NO_LEAD',
        reason,
      });
    expect(
      parseHistoricalResearch(
        { ...empty, status: 'NO_LEAD', reason: 'primary_unresolved' },
        { ...ctx, primaryStatus: 'AMBIGUOUS' },
      ).status,
    ).toBe('NO_LEAD');
    expect(
      parseHistoricalResearch(
        {
          ...empty,
          status: 'NO_LEAD',
          reason: 'historical_date_required',
          requested_date: null,
        },
        { ...ctx, requestedDate: null },
      ).status,
    ).toBe('NO_LEAD');
    for (const patch of [
      { status: 'NO_LEAD', reason: 'source_act_not_indexed' },
      { source: 'lexifina/belgium-law' },
      { lead: version },
      { timing: [retro] },
      { details: ['documented_history_gap'] },
      { status: 'NO_LEAD', reason: 'historical_date_required' },
    ])
      expect(() => parse({ ...empty, ...patch })).toThrow();
  });
  it('keeps retroactive and historical gaps as abstentions, not fallback editions', () => {
    expect(parse(noLead)).toEqual({
      status: 'NO_LEAD',
      reason: 'before_first_recorded_version',
      timing: [],
    });
    expect(
      parse({
        ...noLead,
        reason: 'documented_retroactive_window',
        timing: [retro],
      }),
    ).toMatchObject({
      status: 'NO_LEAD',
      timing: [{ effective: '2000-02-01', publication: '2000-03-01' }],
    });
    for (const patch of [
      { lead: version },
      { reason: 'history_unresolved' },
      { reason: 'mirror_history_only' },
      { timing: [retro] },
      {
        reason: 'documented_retroactive_window',
        timing: [{ ...retro, effective: '2000-03-02' }],
      },
      {
        reason: 'documented_retroactive_window',
        timing: [{ ...retro, publication: day }],
      },
      { reason: 'history_unresolved', details: ['mystery_reason'] },
    ])
      expect(() => parse({ ...noLead, ...patch })).toThrow();
    expect(
      parse({
        ...noLead,
        reason: 'history_unresolved',
        details: ['documented_history_gap'],
      }).status,
    ).toBe('NO_LEAD');
  });
  it.each([0, 1, 2] as const)(
    'renders truthful scope and separate origin in locale %s',
    (lang) => {
      const lead = notice(parse(item), lang),
        later = notice(
          parse({
            ...item,
            lead: { ...version, date_role: 'recorded_later_change' },
          }),
          lang,
        );
      expect(lead).toContain(
        ['Première version', 'Eerste versie', 'First version'][lang],
      );
      expect(later).toContain(
        ['Modification ultérieure', 'Latere wijziging', 'Later change'][lang],
      );
      expect(lead).toContain(
        [
          'L’édition applicable n’est pas établie',
          'De toepasselijke versie is niet vastgesteld',
          'The applicable edition is not established',
        ][lang],
      );
      expect(lead).toContain(pin);
      expect(lead).not.toContain('href=');
      expect(notice(undefined, lang)).toContain(
        [
          'aucun résultat',
          'geen historisch zoekresultaat',
          'no historical lookup result',
        ][lang],
      );
      expect(notice(parse(noLead), lang)).toContain(
        ['précède la première', 'vóór de eerste', 'precedes the first'][lang],
      );
    },
  );
});

describe('historical metadata can attach only to examined v2 results', () => {
  const scope = { caseId: 'case', briefId: 'brief', snapshot: 'a'.repeat(64) };
  const anchor = {
    region: 'word/document.xml',
    start: 0,
    end: 14,
    article: '37',
  };
  const loc = { ...anchor, language: 'fr' as const };
  const schema = 'caseproof-legal-discovery-v2';
  const base = {
    schema,
    case_id: scope.caseId,
    brief_id: scope.briefId,
    snapshot_hash: scope.snapshot,
    anchor,
    article: '37',
    language: 'fr',
    status: 'CANDIDATE',
    reason: null,
    edition: 'NOT_ESTABLISHED',
    verified: false,
    requested_date: day,
    date_capture: {
      state: 'ATTACHED',
      reason: null,
      rule: 'fixture_rule',
      requested_date: day,
      spans: [{ start: 20, end: 30, iso_date: day }],
    },
    candidates: [
      {
        source: 'LawCodex/be',
        commit: 'cbfb9da3336b0360cd663b8aadecefabd950ef4e',
        blob_sha256: 'a'.repeat(64),
        numac: '1999000001',
        language: 'fr',
        eli: null,
        title: 'Test',
        document_type: 'act',
        jurisdiction: 'be',
        region: null,
        signature_date: '1999-01-02',
        published_date: null,
        mirror_status: 'in_force',
        last_amended: null,
        snapshot_date: '2026-10-15',
      },
    ],
  };
  it('shows actual historical result independently of a missing official link; handles an absent legacy field', () => {
    expect(
      parseDiscoveryResult(
        { ...base, historical_research: item },
        scope,
        loc,
        schema,
      ),
    ).toMatchObject({
      status: 'CANDIDATE',
      candidate: { eli: null },
      historicalResearch: { status: 'HISTORICAL_LEAD' },
    });
    expect(parseDiscoveryResult(base, scope, loc, schema)).not.toHaveProperty(
      'historicalResearch',
    );
    expect(() =>
      parseDiscoveryResult(
        { ...base, date_capture: undefined, historical_research: item },
        scope,
        loc,
        schema,
      ),
    ).toThrow();
  });
  it('does not accept a lead on an abstention, coverage-only anchor, or pilot schema', () => {
    expect(() =>
      parseDiscoveryResult(
        {
          ...base,
          status: 'NOT_FOUND',
          reason: 'article_not_indexed',
          candidates: [],
          historical_research: item,
        },
        scope,
        loc,
        schema,
      ),
    ).toThrow();
    expect(() =>
      parseDiscoveryResult(
        {
          ...base,
          status: 'NOT_EXAMINED',
          reason: 'unsupported_citation_format',
          candidates: [],
          requested_date: null,
          date_capture: undefined,
          historical_research: empty,
        },
        scope,
        {
          ...loc,
          status: 'NOT_EXAMINED',
          reason: 'unsupported_citation_format',
        },
        schema,
      ),
    ).toThrow();
    expect(() =>
      parseDiscoveryResult(
        {
          ...base,
          schema: 'caseproof-legal-discovery-v1',
          historical_research: item,
        },
        scope,
        loc,
        'caseproof-legal-discovery-v1',
      ),
    ).toThrow();
  });
});
