import { describe, expect, it } from 'vitest';
import {
  parseModelAdvisory,
  parseModelCapability,
  type ModelAdvisoryScope,
  type ModelLegalRow,
} from './modelAdvisoryContract';

const scope: ModelAdvisoryScope = {
  caseId: 'case',
  briefId: 'brief',
  snapshot: 'a'.repeat(64),
  corpusHash: 'b'.repeat(64),
};
const row: ModelLegalRow = {
  reference_id: 'law-' + 'd'.repeat(64),
  article: '8.4',
  article_excerpt: 'Le juge peut décider.',
  article_excerpt_truncated: false,
  source_sha256: 'c'.repeat(64),
  source_uri: null,
  corpus_version: 'fixture',
  citation: 'Article 8.4',
  draft_context: '📄 Le juge doit décider.',
  draft_context_truncated: false,
  start: 0,
  end: 10,
  quote: null,
  reason: 'fixture',
  region: 'word/document.xml',
  status: 'UNDETERMINED',
};
const base = {
  snapshot_hash: scope.snapshot,
  reference_id: row.reference_id,
};
const capability = {
  ...base,
  schema: 'caseproof-dossier-model-capability-v1',
  available: true,
  destination: 'Approved EU provider',
};
const observed = {
  ...base,
  schema: 'caseproof-dossier-model-advisory-response-v1',
  state: 'advisory_only',
  advisory: {
    ...base,
    schema: 'caseproof-legal-model-advisory-v1',
    corpus_pack_sha256: scope.corpusHash,
    article_text_sha256: row.source_sha256,
    legal_support_verified: false,
    release_authorized: false,
    disposition: 'possible_overstatement',
    draft_span: {
      start: 0,
      end: Array.from(row.draft_context).length,
      quote: row.draft_context,
    },
    source_span: { start: 8, end: 12, quote: 'peut' },
  },
};

describe('frozen model advisory view', () => {
  it('only shows a destination authorized for this exact snapshot and reference', () => {
    expect(parseModelCapability(capability, scope, row)).toBe(
      capability.destination,
    );
    expect(
      parseModelCapability({ ...capability, available: false }, scope, row),
    ).toBeNull();
    expect(
      parseModelCapability(
        { ...capability, reference_id: 'law-other' },
        scope,
        row,
      ),
    ).toBeNull();
  });
  it('checks evidence offsets even with supplementary Unicode characters', () => {
    expect(parseModelAdvisory(observed, scope, row)).toEqual({
      state: 'advisory_only',
      disposition: 'possible_overstatement',
      draftQuote: row.draft_context,
      sourceQuote: 'peut',
    });
  });
  it('rejects stale, altered, truncated, or falsely authoritative advice', () => {
    expect(
      parseModelAdvisory(observed, { ...scope, snapshot: 'f'.repeat(64) }, row),
    ).toBeNull();
    expect(
      parseModelAdvisory(observed, scope, {
        ...row,
        article_excerpt_truncated: true,
      }),
    ).toBeNull();
    const noSourceCompleteness = { ...row };
    Reflect.deleteProperty(noSourceCompleteness, 'article_excerpt_truncated');
    expect(
      parseModelAdvisory(observed, scope, noSourceCompleteness),
    ).toBeNull();
    const legacy = { ...row };
    delete legacy.draft_context_truncated;
    for (const clipped of [legacy, { ...row, draft_context_truncated: true }]) {
      expect(parseModelCapability(capability, scope, clipped)).toBeNull();
      expect(parseModelAdvisory(observed, scope, clipped)).toBeNull();
    }
    for (const change of [
      { corpus_pack_sha256: 'bad' },
      { release_authorized: true },
      { legal_support_verified: true },
      { disposition: 'insufficient_context' },
      { draft_span: { start: 11, end: 15, quote: 'doit' } },
      { draft_span: { start: 10, end: 14, quote: 'doit' } },
      { source_span: { start: 8, end: 12, quote: 'doit' } },
    ]) {
      expect(
        parseModelAdvisory(
          { ...observed, advisory: { ...observed.advisory, ...change } },
          scope,
          row,
        ),
      ).toBeNull();
    }
  });
});

it('shows only evidence gaps grounded in the pinned source', () => {
  const marker = {
    ...base,
    schema: 'caseproof-dossier-model-advisory-response-v1',
    state: 'not_evaluated',
    reason: 'missing_source_context',
    source_gap: {
      kind: 'annex',
      source_span: { start: 8, end: 12, quote: 'peut' },
    },
  };
  expect(parseModelAdvisory(marker, scope, row)).toEqual({
    state: 'missing_context',
    kind: 'annex',
    sourceQuote: 'peut',
  });
  expect(
    parseModelAdvisory(
      {
        ...marker,
        source_gap: {
          ...marker.source_gap,
          source_span: { start: 8, end: 12, quote: 'doit' },
        },
      },
      scope,
      row,
    ),
  ).toBeNull();
});

it('does not show an advisory when source relevance is uncertain', () => {
  const marker = {
    ...base,
    schema: 'caseproof-dossier-model-advisory-response-v1',
    state: 'not_evaluated',
    reason: 'uncertain_source_relevance',
  };
  expect(parseModelAdvisory(marker, scope, row)).toEqual({
    state: 'uncertain_relevance',
  });
  expect(
    parseModelAdvisory({ ...marker, reference_id: 'other' }, scope, row),
  ).toBeNull();
});
