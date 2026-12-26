import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { LocatorQualifierNotice } from './LocatorQualifierNotice';
import { parseDiscoveryResult } from './legalDiscoveryContract';

const scope = { caseId: 'case', briefId: 'brief', snapshot: 'a'.repeat(64) };
const anchor = {
  region: 'word/document.xml',
  start: 5,
  end: 70,
  article: '37',
};
const location = { ...anchor, language: 'fr' as const };
const schema = 'caseproof-legal-discovery-v2';
const locatorQualifier = {
  start: 19,
  end: 27,
  status: 'NOT_EXAMINED',
  scope: 'article_identity_only',
} as const;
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
  requested_date: null,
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

describe('qualified article discovery', () => {
  it('keeps old results valid and never upgrades the subdivision', () => {
    expect(
      parseDiscoveryResult(base, scope, location, schema),
    ).not.toHaveProperty('locatorQualifier');
    expect(
      parseDiscoveryResult(
        { ...base, locator_qualifier: locatorQualifier },
        scope,
        location,
        schema,
      ),
    ).toMatchObject({ status: 'CANDIDATE', locatorQualifier });
  });

  it.each([
    ['NOT_FOUND', 'article_not_indexed'],
    ['AMBIGUOUS', 'ambiguous_identity'],
  ])(
    'retains the limited scope of an examined %s response',
    (status, reason) => {
      expect(
        parseDiscoveryResult(
          {
            ...base,
            status,
            reason,
            candidates: [],
            locator_qualifier: locatorQualifier,
          },
          scope,
          location,
          schema,
        ),
      ).toMatchObject({ status, reason, locatorQualifier });
    },
  );

  it.each([
    { ...locatorQualifier, start: 4 },
    { ...locatorQualifier, end: 71 },
    { ...locatorQualifier, start: 5, end: 70 },
    { ...locatorQualifier, start: 27 },
    { ...locatorQualifier, start: 19.5 },
    { ...locatorQualifier, status: 'VERIFIED' },
    { ...locatorQualifier, scope: 'subdivision_verified' },
    { ...locatorQualifier, text: 'unexpected source text' },
    null,
  ])('rejects invalid or authority-bearing qualifier metadata', (bad) => {
    expect(() =>
      parseDiscoveryResult(
        { ...base, locator_qualifier: bad },
        scope,
        location,
        schema,
      ),
    ).toThrow('discovery locator qualifier');
  });

  it('does not attach a qualifier to coverage-only or pilot results', () => {
    expect(() =>
      parseDiscoveryResult(
        {
          ...base,
          status: 'NOT_EXAMINED',
          reason: 'range_unresolved',
          candidates: [],
          locator_qualifier: locatorQualifier,
        },
        scope,
        { ...location, status: 'NOT_EXAMINED', reason: 'range_unresolved' },
        schema,
      ),
    ).toThrow();
    expect(() =>
      parseDiscoveryResult(
        {
          ...base,
          schema: 'caseproof-legal-discovery-v1',
          locator_qualifier: locatorQualifier,
        },
        scope,
        location,
        'caseproof-legal-discovery-v1',
      ),
    ).toThrow();
  });

  it.each([
    [0, 'Subdivision citée · non examinée'],
    [1, 'Geciteerd onderdeel · niet onderzocht'],
    [2, 'Cited subdivision · not examined'],
  ] as const)('shows the limited scope in locale %s', (index, label) => {
    const markup = renderToStaticMarkup(
      createElement(LocatorQualifierNotice, {
        msg: (fr, nl, en) => (index === 0 ? fr : index === 1 ? nl : en),
        qualifier: locatorQualifier,
      }),
    );
    expect(markup).toContain(label);
    expect(markup).toContain('data-qualifier-status="NOT_EXAMINED"');
  });
});
