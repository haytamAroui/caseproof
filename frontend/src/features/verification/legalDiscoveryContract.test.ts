import { describe, expect, it } from 'vitest';
import {
  type DiscoveryLocation,
  type UnexaminedDiscoveryLocation,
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

describe('coverage-only legal mentions cannot become source candidates', () => {
  const schema = 'caseproof-legal-discovery-v2' as const;
  const mention: UnexaminedDiscoveryLocation = {
    region: 'word/document.xml',
    start: 80,
    end: 100,
    article: '1:2',
    language: null,
    status: 'NOT_EXAMINED',
    reason: 'identity_unbound',
  };
  const capability = {
    ...envelope,
    schema,
    available: true,
    locations: [location],
    unexamined_locations: [mention],
    partial: false,
  };
  it('keeps actionable and unexamined anchors separate even without scan omissions', () => {
    expect(parseDiscoveryCapability(capability, scope)).toEqual({
      schema,
      locations: [location],
      unexaminedLocations: [mention],
      partial: false,
    });
    expect(
      parseDiscoveryCapability({ ...capability, locations: [] }, scope),
    ).toMatchObject({ locations: [], unexaminedLocations: [mention] });
  });
  it('distinguishes an omitted legacy list from an explicit empty one', () => {
    expect(
      parseDiscoveryCapability(
        { ...capability, unexamined_locations: undefined },
        scope,
      ),
    ).not.toHaveProperty('unexaminedLocations');
    expect(
      parseDiscoveryCapability(
        { ...capability, unexamined_locations: [] },
        scope,
      ),
    ).toHaveProperty('unexaminedLocations', []);
  });
  it('discloses a bounded malformed Unicode token without granting lookup', () => {
    const unicodeMention = { ...mention, article: '8.5É' };
    expect(
      parseDiscoveryCapability(
        { ...capability, unexamined_locations: [unicodeMention] },
        scope,
      ),
    ).toMatchObject({ unexaminedLocations: [unicodeMention] });
    expect(
      parseDiscoveryCapability(
        {
          ...capability,
          locations: [{ ...location, article: '8.5É' }],
          unexamined_locations: [],
        },
        scope,
      ),
    ).toBeNull();
  });
  it.each([
    { ...mention, reason: 'article_not_indexed' },
    { ...mention, status: 'CANDIDATE' },
    { ...mention, language: 'en' },
    { ...mention, end: 79 },
    { ...mention, article: 'private raw citation text' },
    { ...mention, start: 5, end: 27 },
  ])('refuses unsafe or duplicate unexamined anchors (%j)', (altered) => {
    expect(
      parseDiscoveryCapability(
        { ...capability, unexamined_locations: [altered] },
        scope,
      ),
    ).toBeNull();
  });
  it('refuses v1 additions, nonarrays and a combined inventory above the cap', () => {
    expect(
      parseDiscoveryCapability(
        { ...capability, schema: envelope.schema },
        scope,
      ),
    ).toBeNull();
    expect(
      parseDiscoveryCapability(
        { ...capability, unexamined_locations: null },
        scope,
      ),
    ).toBeNull();
    expect(
      parseDiscoveryCapability(
        {
          ...capability,
          unexamined_locations: Array.from({ length: 200 }, (_, i) => ({
            ...mention,
            start: 1000 + i,
            end: 1001 + i,
          })),
        },
        scope,
      ),
    ).toBeNull();
  });
  const unexaminedResult = {
    ...result,
    schema,
    anchor: {
      region: mention.region,
      start: mention.start,
      end: mention.end,
      article: mention.article,
    },
    language: null,
    article: mention.article,
    status: 'NOT_EXAMINED',
    reason: mention.reason,
    candidates: [],
  };
  it('parses a direct coverage-only response with no authority or candidate', () => {
    expect(
      parseDiscoveryResult(unexaminedResult, scope, mention, schema),
    ).toEqual({ status: 'NOT_EXAMINED', reason: 'identity_unbound' });
  });
  it.each([
    { snapshot_hash: 'old' },
    { verified: true },
    { edition: '2026-01-01' },
    { requested_date: '2026-01-01' },
    { language: 'fr' },
    { reason: 'range_unresolved' },
    { candidates: [candidate] },
    { status: 'NOT_FOUND', reason: 'article_not_indexed' },
    { status: 'CANDIDATE', reason: null, candidates: [candidate] },
  ])('refuses a changed reason, scope or authority upgrade (%j)', (altered) => {
    expect(() =>
      parseDiscoveryResult(
        { ...unexaminedResult, ...altered },
        scope,
        mention,
        schema,
      ),
    ).toThrow();
  });
});

describe('reference-date discovery stays distinct from a legal edition', () => {
  const schema = 'caseproof-legal-discovery-v2' as const;
  const datedResponse = {
    ...result,
    schema,
    article: location.article,
    status: 'NOT_FOUND',
    reason: 'article_not_indexed',
    candidates: [],
    requested_date: '2024-02-29',
    date_capture: {
      state: 'ATTACHED',
      requested_date: '2024-02-29',
      reason: null,
      rule: 'fr_pre_version_date',
      spans: [{ start: 0, end: 4, iso_date: '2024-02-29' }],
    },
  };
  it('displays attached reference-date evidence even when discovery abstains', () => {
    expect(
      parseDiscoveryResult(datedResponse, scope, location, schema),
    ).toEqual({
      status: 'NOT_FOUND',
      reason: 'article_not_indexed',
      dateCapture: {
        state: 'ATTACHED',
        requestedDate: '2024-02-29',
        reason: null,
        rule: 'fr_pre_version_date',
        spans: [{ start: 0, end: 4, isoDate: '2024-02-29' }],
      },
    });
  });
  it('keeps absent and unresolved states explicit without selecting a day', () => {
    expect(
      parseDiscoveryResult(
        {
          ...datedResponse,
          requested_date: null,
          date_capture: {
            state: 'NO_DATE',
            requested_date: null,
            reason: 'no_version_date_cue',
            rule: null,
            spans: [],
          },
        },
        scope,
        location,
        schema,
      ),
    ).toMatchObject({
      dateCapture: { state: 'NO_DATE', requestedDate: null },
    });
    expect(
      parseDiscoveryResult(
        {
          ...datedResponse,
          requested_date: null,
          date_capture: {
            state: 'UNRESOLVED',
            requested_date: null,
            reason: 'conflicting_dates',
            rule: 'fr_pre_and_post_version_date',
            spans: [
              { start: 0, end: 4, iso_date: '2024-02-29' },
              { start: 28, end: 40, iso_date: '2025-03-01' },
            ],
          },
        },
        scope,
        location,
        schema,
      ),
    ).toMatchObject({
      dateCapture: {
        state: 'UNRESOLVED',
        reason: 'conflicting_dates',
        requestedDate: null,
      },
    });
  });
  it.each([
    { requested_date: '2024-03-01' },
    { verified: true },
    { edition: '2024-02-29' },
    { date_capture: { ...datedResponse.date_capture, spans: [] } },
    {
      date_capture: {
        ...datedResponse.date_capture,
        spans: [{ start: 5, end: 4, iso_date: '2024-02-29' }],
      },
    },
    {
      requested_date: '2025-02-29',
      date_capture: {
        ...datedResponse.date_capture,
        requested_date: '2025-02-29',
        spans: [{ start: 0, end: 4, iso_date: '2025-02-29' }],
      },
    },
    {
      date_capture: {
        ...datedResponse.date_capture,
        spans: [
          { start: 0, end: 4, iso_date: '2024-02-29' },
          { start: 3, end: 6, iso_date: '2024-02-29' },
        ],
      },
    },
    {
      date_capture: {
        ...datedResponse.date_capture,
        state: 'UNRESOLVED',
        reason: 'conflicting_dates',
      },
    },
    {
      date_capture: {
        ...datedResponse.date_capture,
        rule: 'raw date phrase',
      },
    },
  ])('refuses inconsistent or authoritative date capture (%j)', (altered) => {
    expect(() =>
      parseDiscoveryResult(
        { ...datedResponse, ...altered },
        scope,
        location,
        schema,
      ),
    ).toThrow();
  });
  it('does not silently consume a v2 date diagnostic on v1 or invent missing old diagnostics', () => {
    expect(() =>
      parseDiscoveryResult(
        { ...datedResponse, schema: envelope.schema },
        scope,
        location,
      ),
    ).toThrow();
    expect(
      parseDiscoveryResult(
        { ...datedResponse, date_capture: undefined },
        scope,
        location,
        schema,
      ),
    ).not.toHaveProperty('dateCapture');
  });
});
