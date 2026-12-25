import { describe, expect, it } from 'vitest';
import {
  type DiscoveryLocation,
  parseDiscoveryCapability,
  parseDiscoveryResult,
} from './legalDiscoveryContract';

const scope = { caseId: 'case', briefId: 'draft', snapshot: 'a'.repeat(64) };
const location: DiscoveryLocation = {
  region: 'word/document.xml',
  start: 5,
  end: 27,
  article: '8.5',
  language: 'fr',
};
const envelope = {
  schema: 'caseproof-legal-discovery-v1',
  case_id: scope.caseId,
  brief_id: scope.briefId,
  snapshot_hash: scope.snapshot,
};
const candidate = {
  source: 'LawCodex/be',
  commit: 'cbfb9da3336b0360cd663b8aadecefabd950ef4e',
  blob_sha256: 'b'.repeat(64),
  act: 'belgium:code-civil',
  subdivision: 'book-8',
  article: '8.5',
  language: 'fr',
  numac: '2019A12168',
  eli: 'https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel',
  snapshot_date: '2026-10-15',
  last_amended: null,
};
const result = {
  ...envelope,
  anchor: { region: location.region, start: 5, end: 27, article: '8.5' },
  language: 'fr',
  requested_date: null,
  status: 'CANDIDATE',
  reason: null,
  edition: 'NOT_ESTABLISHED',
  verified: false,
  candidates: [candidate],
};

describe('discovery is not legal verification', () => {
  it('accepts only a matching capability for the exact revision', () => {
    expect(
      parseDiscoveryCapability(
        { ...envelope, available: true, locations: [location], partial: false },
        scope,
      ),
    ).toEqual({
      schema: envelope.schema,
      locations: [location],
      partial: false,
    });
    expect(
      parseDiscoveryCapability(
        {
          ...envelope,
          case_id: 'foreign',
          available: true,
          locations: [location],
          partial: false,
        },
        scope,
      ),
    ).toBeNull();
  });
  it('reads candidate metadata, never a verdict or legal text', () => {
    const view = parseDiscoveryResult(result, scope, location);
    expect(view.status).toBe('CANDIDATE');
    expect(view).not.toHaveProperty('verified');
    expect(view).not.toHaveProperty('article_text');
  });
  it('accepts a Dutch candidate only on a Dutch anchor', () => {
    const view = parseDiscoveryResult(
      {
        ...result,
        language: 'nl',
        candidates: [
          {
            ...candidate,
            language: 'nl',
            eli: candidate.eli.replace('/loi/', '/wet/'),
          },
        ],
      },
      scope,
      { ...location, language: 'nl' },
    );
    expect(view.status).toBe('CANDIDATE');
  });
  it.each([
    { snapshot_hash: 'old' },
    { verified: true },
    { edition: '2020-11-01' },
    { status: 'PASS' },
    { anchor: { ...result.anchor, start: 4 } },
    { candidates: [{ ...candidate, language: 'nl' }] },
    { candidates: [{ ...candidate, eli: 'https://evil.example/justel' }] },
    {
      candidates: [
        { ...candidate, eli: candidate.eli.replace('/loi/', '/wet/') },
      ],
    },
    {
      candidates: [
        {
          ...candidate,
          eli: candidate.eli.replace('2019A12168', '2019012168'),
        },
      ],
    },
    { candidates: [candidate, candidate] },
    { status: 'NOT_FOUND', reason: 'article_not_indexed' },
    { candidates: [{ ...candidate, source: 'synthetic:test' }] },
    { candidates: [{ ...candidate, commit: 'a'.repeat(40) }] },
    { candidates: [{ ...candidate, snapshot_date: '2026-01-01' }] },
    { candidates: [{ ...candidate, act: 'belgium:other-code' }] },
  ])(
    'refuses mismatched, synthetic or authoritative response: %j',
    (altered) => {
      expect(() =>
        parseDiscoveryResult({ ...result, ...altered }, scope, location),
      ).toThrow();
    },
  );
  it('preserves explicit abstention, without a result or source', () => {
    expect(
      parseDiscoveryResult(
        {
          ...result,
          status: 'AMBIGUOUS',
          reason: 'ambiguous_act',
          candidates: [],
        },
        scope,
        location,
      ),
    ).toEqual({ status: 'AMBIGUOUS', reason: 'ambiguous_act' });
    expect(
      parseDiscoveryResult(
        {
          ...result,
          status: 'NOT_FOUND',
          reason: 'language_not_indexed',
          candidates: [],
        },
        scope,
        location,
      ),
    ).toEqual({ status: 'NOT_FOUND', reason: 'language_not_indexed' });
  });
});

describe('broad catalog metadata is independently schema-bound', () => {
  const schema = 'caseproof-legal-discovery-v2' as const;
  const regionalLocation: DiscoveryLocation = {
    ...location,
    article: '1',
    language: 'nl',
  };
  const doc = {
    ...candidate,
    numac: '1972050301',
    language: 'nl',
    eli: 'https://www.ejustice.just.fgov.be/eli/decreet/1972/05/03/1972050301/justel',
    title:
      'Decreet tot regeling van het gebruik van de Nederlandse taal bij de eedaflegging.',
    jurisdiction: 'be',
    region: 'flandre',
    document_type: 'decree',
    signature_date: '1972-05-03',
    published_date: '1972-05-27',
    mirror_status: 'in_force',
  };
  const view = {
    ...result,
    schema,
    anchor: { ...result.anchor, article: '1' },
    language: 'nl',
    article: '1',
    candidates: [doc],
  };
  it('accepts a pinned regional metadata candidate and does not invent an ELI if absent', () => {
    const found = parseDiscoveryResult(view, scope, regionalLocation, schema);
    expect(found).toMatchObject({
      status: 'CANDIDATE',
      candidate: {
        numac: '1972050301',
        title: doc.title,
        region: 'flandre',
        documentType: 'decree',
        signatureDate: '1972-05-03',
      },
    });
    expect(
      parseDiscoveryResult(
        { ...view, candidates: [{ ...doc, eli: null }] },
        scope,
        regionalLocation,
        schema,
      ),
    ).toMatchObject({
      status: 'CANDIDATE',
      candidate: { eli: null },
    });
    expect(() => parseDiscoveryResult(view, scope, regionalLocation)).toThrow();
  });
  it('accepts a broader structural article identifier in v2 capability only', () => {
    expect(
      parseDiscoveryCapability(
        {
          ...envelope,
          schema,
          available: true,
          partial: true,
          locations: [{ ...regionalLocation, article: '1:1' }],
        },
        scope,
      ),
    ).toMatchObject({ schema, partial: true });
    expect(
      parseDiscoveryCapability(
        {
          ...envelope,
          available: true,
          partial: true,
          locations: [{ ...regionalLocation, article: '1:1' }],
        },
        scope,
      ),
    ).toBeNull();
  });
  it.each([
    { article: '2' },
    { verified: true },
    { candidates: [{ ...doc, eli: doc.eli.replace('/decreet/', '/decret/') }] },
    { candidates: [{ ...doc, jurisdiction: 'fr' }] },
    { candidates: [{ ...doc, mirror_status: 'repealed' }] },
    { candidates: [{ ...doc, region: ['flandre'] }] },
    { candidates: [{ ...doc, snapshot_date: '2025-01-01' }] },
  ])('refuses unsafe broad metadata or mismatched article (%j)', (altered) => {
    expect(() =>
      parseDiscoveryResult(
        { ...view, ...altered },
        scope,
        regionalLocation,
        schema,
      ),
    ).toThrow();
  });
  it('ambiguity and incompatible explicit identities carry no promoted document', () => {
    expect(
      parseDiscoveryResult(
        {
          ...view,
          status: 'AMBIGUOUS',
          reason: 'ambiguous_identity',
          candidates: [],
        },
        scope,
        regionalLocation,
        schema,
      ),
    ).toEqual({
      status: 'AMBIGUOUS',
      reason: 'ambiguous_identity',
    });
    expect(
      parseDiscoveryResult(
        {
          ...view,
          status: 'NOT_FOUND',
          reason: 'identity_conflict',
          candidates: [],
        },
        scope,
        regionalLocation,
        schema,
      ),
    ).toEqual({
      status: 'NOT_FOUND',
      reason: 'identity_conflict',
    });
  });
});
